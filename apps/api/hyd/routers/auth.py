from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from hyd.config import get_settings
from hyd.core.common import setting
from hyd.core.deps import (
    STAFF_COOKIE,
    Principal,
    audit,
    current_session_user,
    effective_permissions,
    principal,
    support_window_ok,
)
from hyd.core.errors import AppError, Forbidden, Validation
from hyd.core.permissions import MODULES
from hyd.core.security import (
    hash_password,
    new_token,
    new_totp_secret,
    password_problems,
    token_hash,
    totp_uri,
    verify_password,
    verify_totp,
)
from hyd.db import get_db, utcnow
from hyd.models import Organization, StaffSession, User

router = APIRouter(prefix="/auth", tags=["auth"])
me_router = APIRouter(tags=["auth"])

MAX_FAILED = 5
LOCK_MINUTES = 15


class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=256)


def _set_cookie(response: Response, raw: str, max_age: int) -> None:
    s = get_settings()
    response.set_cookie(STAFF_COOKIE, raw, max_age=max_age, httponly=True, secure=s.cookie_secure, samesite="lax",
                        path="/")


def _start_session(db: Session, user: User, request: Request, response: Response, mfa_passed: bool) -> StaffSession:
    s = get_settings()
    raw = new_token()
    now = utcnow()
    sess = StaffSession(user_id=user.id, token_hash=token_hash(raw), csrf_token=new_token(24),
                        expires_at=now + timedelta(minutes=s.staff_session_minutes), last_seen_at=now,
                        mfa_passed=mfa_passed, user_agent=(request.headers.get("user-agent") or "")[:200])
    db.add(sess)
    _set_cookie(response, raw, s.staff_session_minutes * 60)
    return sess


def _count_failure(user: User, now: datetime) -> None:
    user.failed_logins += 1
    if user.failed_logins >= MAX_FAILED:
        user.locked_until, user.failed_logins = now + timedelta(minutes=LOCK_MINUTES), 0


def _mfa_required(db: Session, permissions: set[str]) -> bool:
    return bool(setting(db, "security.require_mfa_for_admins")) and "admin.users" in permissions


@router.post("/login")
def login(body: LoginIn, request: Request, response: Response, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(func.lower(User.email) == body.email.lower()))
    now = utcnow()
    generic = AppError("invalid_credentials", "Email or password is incorrect", status=401)
    if user is not None and user.locked_until and user.locked_until > now:
        raise AppError("account_locked", "Too many attempts. Try again later.", status=429)
    ok = user is not None and verify_password(user.password_hash, body.password) and user.is_active
    if user is None:
        verify_password(None, body.password)  # takes as long as for a known person
    else:  # one at a time from here: two devices may sign in at once, and every wrong attempt has to count
        db.refresh(user, with_for_update=True)
        if user.locked_until and user.locked_until > now:
            raise AppError("account_locked", "Too many attempts. Try again later.", status=429)
    if not ok:
        if user is not None:
            _count_failure(user, now)
            audit(db, "auth.login_failed", "user", user.id)
            db.commit()
        raise generic
    if not support_window_ok(db, user):
        raise generic
    user.failed_logins, user.locked_until, user.last_login_at = 0, None, now
    sess = _start_session(db, user, request, response, mfa_passed=not user.mfa_enabled)
    audit(db, "auth.login", "user", user.id)
    db.commit()
    return {"mfa_required": user.mfa_enabled, "csrf_token": sess.csrf_token,
            "must_change_password": user.must_change_password}


@router.post("/logout")
def logout(response: Response, ctx=Depends(current_session_user), db: Session = Depends(get_db)):
    sess, user = ctx
    sess = db.merge(sess)
    sess.revoked_at = utcnow()
    audit(db, "auth.logout", "user", user.id)
    db.commit()
    response.delete_cookie(STAFF_COOKIE, path="/")
    return {"ok": True}


@router.post("/logout-all")
def logout_all(response: Response, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    now = utcnow()
    for s in db.scalars(select(StaffSession).where(StaffSession.user_id == p.id, StaffSession.revoked_at.is_(None))):
        s.revoked_at = now
    audit(db, "auth.logout_all", "user", p.id, actor=p)
    db.commit()
    response.delete_cookie(STAFF_COOKIE, path="/")
    return {"ok": True}


class MfaIn(BaseModel):
    code: str = Field(min_length=6, max_length=8)


@router.post("/mfa/verify")
def mfa_verify(body: MfaIn, ctx=Depends(current_session_user), db: Session = Depends(get_db)):
    sess, user = ctx
    if not user.mfa_enabled or not user.mfa_secret:
        raise Validation("Multi-factor authentication is not enabled", code="mfa_not_on")
    if not verify_totp(user.mfa_secret, body.code):
        audit(db, "auth.mfa_failed", "user", user.id)
        db.commit()
        raise AppError("invalid_mfa_code", "The verification code is incorrect", status=401)
    db.merge(sess).mfa_passed = True
    audit(db, "auth.mfa_passed", "user", user.id)
    db.commit()
    return {"ok": True}


@router.post("/mfa/setup")
def mfa_setup(p: Principal = Depends(principal), db: Session = Depends(get_db)):
    if p.user.mfa_enabled:
        raise Validation("Multi-factor authentication is already enabled", code="mfa_already_on")
    p.user.mfa_secret = new_totp_secret()
    org = db.scalar(select(Organization))
    db.commit()
    return {"secret": p.user.mfa_secret,
            "otpauth_uri": totp_uri(p.user.mfa_secret, p.user.email, org.display_name if org else "HYD Studio")}


@router.post("/mfa/enable")
def mfa_enable(body: MfaIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    if not p.user.mfa_secret or not verify_totp(p.user.mfa_secret, body.code):
        raise AppError("invalid_mfa_code", "The verification code is incorrect", status=422)
    p.user.mfa_enabled = True
    db.merge(p.session).mfa_passed = True
    audit(db, "auth.mfa_enabled", "user", p.id, actor=p)
    db.commit()
    return {"ok": True}


class MfaOff(BaseModel):
    current_password: str = Field(min_length=1, max_length=256)
    code: str = Field(min_length=6, max_length=8)


@router.post("/mfa/disable")
def mfa_disable(body: MfaOff, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    """Asks for both again, so that a device left signed in is not enough. Wrong attempts count like wrong sign-ins."""
    user, now = p.user, utcnow()
    db.refresh(user, with_for_update=True)
    if not user.mfa_enabled or not user.mfa_secret:
        raise Validation("Two-step sign-in is already off", code="mfa_already_off")
    if _mfa_required(db, p.permissions):
        raise Forbidden("Two-step sign-in is required for administrators", code="mfa_must_stay_on")
    if user.locked_until and user.locked_until > now:
        raise AppError("account_locked", "Too many attempts. Try again later.", status=429)
    password_ok = verify_password(user.password_hash, body.current_password)
    if not password_ok or not verify_totp(user.mfa_secret, body.code):
        _count_failure(user, now)
        audit(db, "auth.mfa_disable_failed", "user", p.id, actor=p)
        db.commit()
        if not password_ok:
            raise Validation("Current password is incorrect", {"current_password": "incorrect"},
                             code="current_password_wrong")
        raise AppError("invalid_mfa_code", "The verification code is incorrect", status=422)
    user.mfa_enabled, user.mfa_secret, user.failed_logins = False, None, 0
    audit(db, "auth.mfa_disabled", "user", p.id, actor=p)
    db.commit()
    return {"ok": True}


class PasswordChange(BaseModel):
    current_password: str
    new_password: str = Field(max_length=256)


def _check_new_password(raw: str) -> None:
    problems = password_problems(raw)
    if problems:
        raise Validation("Password is too weak: needs " + ", ".join(problems), {"new_password": "weak_password"},
                         code="weak_password")


@router.post("/password")
def change_password(body: PasswordChange, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    if not verify_password(p.user.password_hash, body.current_password):
        raise Validation("Current password is incorrect", {"current_password": "incorrect"}, code="current_password_wrong")
    _check_new_password(body.new_password)
    p.user.password_hash = hash_password(body.new_password)
    p.user.must_change_password = False
    now = utcnow()
    for s in db.scalars(select(StaffSession).where(StaffSession.user_id == p.id, StaffSession.id != p.session.id,
                                                   StaffSession.revoked_at.is_(None))):
        s.revoked_at = now
    audit(db, "auth.password_changed", "user", p.id, actor=p)
    db.commit()
    return {"ok": True}


class TokenPassword(BaseModel):
    token: str = Field(min_length=20, max_length=200)
    new_password: str = Field(max_length=256)


@router.post("/accept-invite")
def accept_invite(body: TokenPassword, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.invite_token_hash == token_hash(body.token)))
    if user is None or not user.is_active or not user.invite_expires_at or user.invite_expires_at < utcnow():
        raise AppError("invalid_token", "This link is invalid or has expired", status=400)
    _check_new_password(body.new_password)
    user.password_hash, user.invite_token_hash, user.invite_expires_at = hash_password(body.new_password), None, None
    audit(db, "auth.invite_accepted", "user", user.id)
    db.commit()
    return {"ok": True}


@router.post("/reset-password")
def reset_password(body: TokenPassword, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.reset_token_hash == token_hash(body.token)))
    if user is None or not user.is_active or not user.reset_expires_at or user.reset_expires_at < utcnow():
        raise AppError("invalid_token", "This link is invalid or has expired", status=400)
    _check_new_password(body.new_password)
    user.password_hash, user.reset_token_hash, user.reset_expires_at = hash_password(body.new_password), None, None
    user.invite_token_hash = user.invite_expires_at = None
    now = utcnow()
    for s in db.scalars(select(StaffSession).where(StaffSession.user_id == user.id, StaffSession.revoked_at.is_(None))):
        s.revoked_at = now
    audit(db, "auth.password_reset", "user", user.id)
    db.commit()
    return {"ok": True}


def me_payload(db: Session, user: User, sess: StaffSession) -> dict:
    perms, grants, denies, roles = effective_permissions(db, user)
    modules = sorted(m for m, need in MODULES.items()
                     if any(x in perms for x in need) or any(x in g for g in grants.values() for x in need))
    require_mfa = _mfa_required(db, perms)
    return {
        "id": str(user.id), "email": user.email, "display_name": user.display_name, "locale": user.locale,
        "roles": roles, "permissions": sorted(perms), "modules": modules,
        "project_permissions": {str(k): sorted(v) for k, v in grants.items()},
        "permission_version": user.permission_version, "mfa_enabled": user.mfa_enabled,
        "mfa_pending": user.mfa_enabled and not sess.mfa_passed, "mfa_required": require_mfa,
        "mfa_setup_required": require_mfa and not user.mfa_enabled,
        "must_change_password": user.must_change_password, "csrf_token": sess.csrf_token,
    }


@me_router.get("/me")
def me(ctx=Depends(current_session_user), db: Session = Depends(get_db)):
    sess, user = ctx
    return me_payload(db, user, sess)


class ProfileIn(BaseModel):
    display_name: str | None = Field(default=None, min_length=1, max_length=120)
    phone: str | None = Field(default=None, max_length=30)
    locale: str | None = Field(default=None, pattern="^(en|te|hi)$")


@me_router.patch("/me")
def update_me(body: ProfileIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(p.user, k, v)
    db.commit()
    return me_payload(db, p.user, p.session)


@me_router.get("/me/sessions")
def my_sessions(p: Principal = Depends(principal), db: Session = Depends(get_db)):
    rows = db.scalars(select(StaffSession).where(StaffSession.user_id == p.id, StaffSession.revoked_at.is_(None),
                                                 StaffSession.expires_at > utcnow())).all()
    return [{"id": str(s.id), "created_at": s.created_at.isoformat(), "last_seen_at": s.last_seen_at.isoformat(),
             "user_agent": s.user_agent, "current": s.id == p.session.id} for s in rows]


@me_router.post("/me/sessions/{session_id}/revoke")
def revoke_my_session(session_id: str, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    s = db.scalar(select(StaffSession).where(StaffSession.id == session_id, StaffSession.user_id == p.id))
    if s is None:
        raise Forbidden()
    s.revoked_at = utcnow()
    db.commit()
    return {"ok": True}

