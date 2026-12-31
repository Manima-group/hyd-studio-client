"""People & roles, organization identity, configuration catalogs, audit and notifications."""

import uuid
from datetime import date, timedelta
from decimal import Decimal

from fastapi import APIRouter, Depends, File, Query, UploadFile
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from hyd.core.bulk import names_of
from hyd.core.common import DEFAULT_SETTINGS, PageParams, like, page_params, paginate
from hyd.core.deps import Principal, audit, effective_permissions, get_or_404, permissions_of, principal
from hyd.core.errors import Conflict, Forbidden, Validation
from hyd.core.permissions import MODULES, PERMISSIONS
from hyd.core.security import new_token, token_hash
from hyd.core.serialize import dump
from hyd.core.units import BASES
from hyd.db import get_db, utcnow
from hyd.models import (
    AuditEvent,
    DocumentSequence,
    Notification,
    Organization,
    PermissionOverride,
    ProjectTemplate,
    RateItem,
    Role,
    RolePermission,
    Setting,
    ShareLog,
    StaffSession,
    SupportAccess,
    TaxRate,
    TermsTemplate,
    User,
    UserRole,
)
from hyd.services.media import store_upload
from hyd.services.office_team import join_running
from hyd.services.people import OWNER, may_change, may_give, owner_remains, owners, role_permissions

router = APIRouter(tags=["administration"])


def _bump(user: User) -> None:
    """Invalidate cached permission views; active sessions re-evaluate on every request anyway."""
    user.permission_version += 1


def _users_out(db: Session, users: list[User]) -> list[dict]:
    held = permissions_of(db, users)
    return [dump(u, exclude={"failed_logins"}, roles=held[u.id][1], permissions=sorted(held[u.id][0]),
                 has_password=bool(u.password_hash), invite_pending=bool(u.invite_token_hash)) for u in users]


def _user_out(db: Session, u: User) -> dict:
    return _users_out(db, [u])[0]


# ---------------------------------------------------------------- users
@router.get("/users")
def list_users(q: str | None = None, active: bool | None = None, params: PageParams = Depends(page_params),
               p: Principal = Depends(principal), db: Session = Depends(get_db)):
    if not (p.has("admin.users") or p.has("tasks.manage") or p.has("projects.manage")):
        raise Forbidden()
    stmt = select(User).order_by(User.display_name)
    if q:
        stmt = stmt.where(or_(User.display_name.ilike(like(q)), User.email.ilike(like(q))))
    if active is not None:
        stmt = stmt.where(User.is_active.is_(active))
    if not p.has("admin.users"):  # planners see a minimal directory for assignment
        return paginate(db, stmt.where(User.is_active.is_(True)), params,
                        lambda u: {"id": str(u.id), "display_name": u.display_name, "trade": u.trade})
    return paginate(db, stmt, params, bulk=lambda rows: _users_out(db, rows))


class UserIn(BaseModel):
    email: EmailStr
    display_name: str = Field(min_length=1, max_length=120)
    phone: str | None = Field(default=None, max_length=30)
    trade: str | None = Field(default=None, max_length=80)
    locale: str = Field(default="en", pattern="^(en|te|hi)$")
    role_keys: list[str] = []


@router.post("/users", status_code=201)
def invite_user(body: UserIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    authority = p.require("admin.users")
    if db.scalar(select(User).where(func.lower(User.email) == body.email.lower())):
        raise Conflict("email_exists", "A user with this email already exists")
    raw = new_token()
    u = User(email=body.email.lower(), display_name=body.display_name, phone=body.phone, trade=body.trade,
             locale=body.locale, is_active=True, invite_token_hash=token_hash(raw),
             invite_expires_at=utcnow() + timedelta(days=7))
    db.add(u)
    db.flush()
    for key in body.role_keys:
        _assign_role(db, p, u, key)
    audit(db, "user.invited", "user", u.id, actor=p, authority=authority, roles=body.role_keys)
    db.commit()
    # The one-time onboarding token is returned once so the admin can share it manually.
    return {"user": _user_out(db, u), "invite_token": raw}


class UserPatch(BaseModel):
    display_name: str | None = Field(default=None, min_length=1, max_length=120)
    phone: str | None = Field(default=None, max_length=30)
    trade: str | None = Field(default=None, max_length=80)
    locale: str | None = Field(default=None, pattern="^(en|te|hi)$")
    is_active: bool | None = None


@router.patch("/users/{user_id}")
def update_user(user_id: uuid.UUID, body: UserPatch, p: Principal = Depends(principal),
                db: Session = Depends(get_db)):
    authority = p.require("admin.users")
    u = get_or_404(db, User, user_id)
    may_change(db, p, u)
    data = body.model_dump(exclude_unset=True)
    if data.get("is_active") is False:
        u.deactivated_at = utcnow()
        # Links sent earlier stop working too.
        u.invite_token_hash = u.invite_expires_at = u.reset_token_hash = u.reset_expires_at = None
        for s in db.scalars(select(StaffSession).where(StaffSession.user_id == u.id, StaffSession.revoked_at.is_(None))):
            s.revoked_at = utcnow()
    for k, v in data.items():
        setattr(u, k, v)
    owner_remains(db)
    _bump(u)
    audit(db, "user.updated", "user", u.id, actor=p, authority=authority, changes=data)
    db.commit()
    return _user_out(db, u)


@router.post("/users/{user_id}/reset-token")
def issue_reset_token(user_id: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    authority = p.require("admin.users")
    u = get_or_404(db, User, user_id)
    may_change(db, p, u)
    raw = new_token()
    u.reset_token_hash, u.reset_expires_at = token_hash(raw), utcnow() + timedelta(hours=24)
    audit(db, "user.reset_token_issued", "user", u.id, actor=p, authority=authority)
    db.commit()
    return {"reset_token": raw, "expires_at": u.reset_expires_at.isoformat()}


@router.post("/users/{user_id}/revoke-sessions")
def revoke_sessions(user_id: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    authority = p.require("admin.users")
    may_change(db, p, get_or_404(db, User, user_id))
    now = utcnow()
    n = 0
    for s in db.scalars(select(StaffSession).where(StaffSession.user_id == user_id, StaffSession.revoked_at.is_(None))):
        s.revoked_at, n = now, n + 1
    audit(db, "user.sessions_revoked", "user", user_id, actor=p, authority=authority, count=n)
    db.commit()
    return {"revoked": n}


@router.post("/users/{user_id}/reset-mfa")
def reset_mfa(user_id: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    """For somebody who lost their phone: turns two-step sign-in off, and signs them out everywhere, the lost phone too."""
    authority = p.require("admin.users")
    u = get_or_404(db, User, user_id)
    may_change(db, p, u)
    if u.id == p.id:  # their own asks for the password and a code
        raise Forbidden("Turn off your own two-step sign-in in My account", code="mfa_reset_self")
    if not u.mfa_enabled:
        raise Validation("Two-step sign-in is already off", code="mfa_already_off")
    u.mfa_enabled, u.mfa_secret = False, None
    now = utcnow()
    for s in db.scalars(select(StaffSession).where(StaffSession.user_id == u.id, StaffSession.revoked_at.is_(None))):
        s.revoked_at = now
    audit(db, "user.mfa_reset", "user", u.id, actor=p, authority=authority)
    db.commit()
    return _user_out(db, u)


def _assign_role(db: Session, p: Principal, u: User, key: str) -> None:
    role = db.scalar(select(Role).where(Role.key == key))
    if role is None:
        raise Validation(f"Unknown role {key}", {"role_keys": key}, code="unknown_choice")
    may_give(p, role_permissions(db, role.id), owner=key == OWNER)
    exists = db.scalar(select(UserRole).where(UserRole.user_id == u.id, UserRole.role_id == role.id,
                                              UserRole.revoked_at.is_(None)))
    if not exists:
        db.add(UserRole(user_id=u.id, role_id=role.id, granted_by=p.id))
        join_running(db, u, role, p)
    _bump(u)


class RoleAssign(BaseModel):
    role_keys: list[str]


@router.put("/users/{user_id}/roles")
def set_user_roles(user_id: uuid.UUID, body: RoleAssign, p: Principal = Depends(principal),
                   db: Session = Depends(get_db)):
    """Replace the user's role set (multi-role). Revocations keep history; last admin is protected."""
    authority = p.require("admin.users")
    u = get_or_404(db, User, user_id)
    may_change(db, p, u)
    target = set(body.role_keys)
    current = db.execute(select(UserRole, Role.key).join(Role, Role.id == UserRole.role_id)
                         .where(UserRole.user_id == u.id, UserRole.revoked_at.is_(None))).all()
    for ur, key in current:
        if key not in target:
            ur.revoked_at, ur.revoked_by = utcnow(), p.id
    db.flush()
    for key in target - {k for _, k in current}:
        _assign_role(db, p, u, key)
    db.flush()
    owner_remains(db)
    _bump(u)
    audit(db, "user.roles_set", "user", u.id, actor=p, authority=authority, roles=sorted(target))
    db.commit()
    return _user_out(db, u)


class OverrideIn(BaseModel):
    permission: str
    effect: str = Field(pattern="^(grant|deny)$")
    project_id: uuid.UUID | None = None
    reason: str | None = Field(default=None, max_length=500)


@router.post("/users/{user_id}/overrides", status_code=201)
def add_override(user_id: uuid.UUID, body: OverrideIn, p: Principal = Depends(principal),
                 db: Session = Depends(get_db)):
    authority = p.require("admin.users")
    if body.permission not in PERMISSIONS:
        raise Validation("Unknown permission", {"permission": body.permission}, code="unknown_choice")
    u = get_or_404(db, User, user_id)
    may_change(db, p, u)
    if body.effect == "grant":
        may_give(p, {body.permission})
    o = PermissionOverride(user_id=u.id, permission=body.permission, effect=body.effect, project_id=body.project_id,
                           reason=body.reason, granted_by=p.id)
    db.add(o)
    db.flush()
    owner_remains(db)
    _bump(u)
    audit(db, "user.override_added", "user", u.id, actor=p, authority=authority, **body.model_dump())
    db.commit()
    return dump(o)


@router.get("/users/{user_id}/overrides")
def list_overrides(user_id: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    p.require("admin.users")
    return [dump(o) for o in db.scalars(select(PermissionOverride).where(PermissionOverride.user_id == user_id)
                                         .order_by(PermissionOverride.created_at.desc()))]


@router.post("/users/{user_id}/overrides/{override_id}/revoke")
def revoke_override(user_id: uuid.UUID, override_id: uuid.UUID, p: Principal = Depends(principal),
                    db: Session = Depends(get_db)):
    authority = p.require("admin.users")
    o = get_or_404(db, PermissionOverride, override_id)
    if o.user_id != user_id:
        raise Forbidden()
    may_change(db, p, db.get(User, user_id))
    if o.effect == "deny":
        may_give(p, {o.permission})
    o.revoked_at = utcnow()
    db.flush()
    owner_remains(db)
    _bump(db.get(User, user_id))
    audit(db, "user.override_revoked", "user", user_id, actor=p, authority=authority, override=str(o.id))
    db.commit()
    return {"ok": True}


@router.get("/users/{user_id}/effective-permissions")
def user_effective(user_id: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    if user_id != p.id:
        p.require("admin.users")
    u = get_or_404(db, User, user_id)
    perms, grants, denies, roles = effective_permissions(db, u)
    modules = sorted(m for m, need in MODULES.items() if any(x in perms for x in need))
    return {"roles": roles, "permissions": sorted(perms), "modules": modules,
            "project_grants": {str(k): sorted(v) for k, v in grants.items()},
            "project_denies": {str(k): sorted(v) for k, v in denies.items()}, "permission_version": u.permission_version}


@router.get("/users/{user_id}/history")
def user_history(user_id: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    p.require("admin.users")
    rows = db.scalars(select(AuditEvent).where(AuditEvent.resource_type == "user",
                                               AuditEvent.resource_id == str(user_id))
                      .order_by(AuditEvent.id.desc()).limit(200))
    return [dump(r) for r in rows]


# ---------------------------------------------------------------- roles
@router.get("/permissions")
def list_permissions(p: Principal = Depends(principal)):
    return [{"key": k, "description": v} for k, v in sorted(PERMISSIONS.items())]


@router.get("/roles")
def list_roles(p: Principal = Depends(principal), db: Session = Depends(get_db)):
    out = []
    for r in db.scalars(select(Role).order_by(Role.label)):
        perms = sorted(db.scalars(select(RolePermission.permission).where(RolePermission.role_id == r.id)))
        out.append(dump(r, permissions=perms))
    return out


class RoleIn(BaseModel):
    key: str = Field(pattern="^[a-z][a-z0-9_]{1,38}$")
    label: str = Field(min_length=1, max_length=80)
    description: str | None = None
    permissions: list[str]


@router.post("/roles", status_code=201)
def create_role(body: RoleIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    authority = p.require("admin.users")
    bad = [x for x in body.permissions if x not in PERMISSIONS]
    if bad:
        raise Validation("Unknown permissions", {"permissions": ",".join(bad)}, code="unknown_choice")
    may_give(p, set(body.permissions))
    r = Role(key=body.key, label=body.label, description=body.description)
    db.add(r)
    db.flush()
    for perm in set(body.permissions):
        db.add(RolePermission(role_id=r.id, permission=perm))
    audit(db, "role.created", "role", r.id, actor=p, authority=authority, permissions=sorted(body.permissions))
    db.commit()
    return dump(r, permissions=sorted(set(body.permissions)))


class RolePatch(BaseModel):
    label: str | None = Field(default=None, min_length=1, max_length=80)
    description: str | None = None
    permissions: list[str] | None = None


@router.patch("/roles/{role_id}")
def update_role(role_id: uuid.UUID, body: RolePatch, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    authority = p.require("admin.users")
    r = get_or_404(db, Role, role_id)
    if body.label is not None:
        r.label = body.label
    if body.description is not None:
        r.description = body.description
    if body.permissions is not None:
        bad = [x for x in body.permissions if x not in PERMISSIONS]
        if bad:
            raise Validation("Unknown permissions", {"permissions": ",".join(bad)}, code="unknown_choice")
        if r.key == OWNER:
            raise Validation("Owners always have every permission", code="owner_role_fixed")
        may_give(p, set(body.permissions) - role_permissions(db, r.id))
        for rp in db.scalars(select(RolePermission).where(RolePermission.role_id == r.id)):
            db.delete(rp)
        db.flush()
        for perm in set(body.permissions):
            db.add(RolePermission(role_id=r.id, permission=perm))
        db.flush()
        for u in db.scalars(select(User).join(UserRole, UserRole.user_id == User.id)
                            .where(UserRole.role_id == r.id, UserRole.revoked_at.is_(None))):
            _bump(u)
    audit(db, "role.updated", "role", r.id, actor=p, authority=authority, **body.model_dump(exclude_unset=True))
    db.commit()
    return dump(r, permissions=sorted(db.scalars(select(RolePermission.permission)
                                                 .where(RolePermission.role_id == r.id))))


# ---------------------------------------------------------------- support access (time-boxed)
class SupportIn(BaseModel):
    user_id: uuid.UUID
    reason: str = Field(min_length=5)
    starts_on: date
    ends_on: date


@router.post("/support-access", status_code=201)
def grant_support(body: SupportIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    authority = p.require("admin.users")
    if body.ends_on < body.starts_on or (body.ends_on - body.starts_on).days > 14:
        raise Validation("Support access must be 14 days or less", {"ends_on": "invalid"}, code="support_too_long")
    if body.user_id in owners(db):  # the dates would shut the owner out afterwards
        raise Validation("Support access is not for owners", {"user_id": "owner"}, code="support_not_for_owners")
    s = SupportAccess(**body.model_dump(), approved_by=p.id)
    db.add(s)
    audit(db, "support.granted", "user", body.user_id, actor=p, authority=authority, **body.model_dump())
    db.commit()
    return dump(s)


@router.post("/support-access/{sid}/revoke")
def revoke_support(sid: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    authority = p.require("admin.users")
    s = get_or_404(db, SupportAccess, sid)
    s.revoked_at = utcnow()
    audit(db, "support.revoked", "user", s.user_id, actor=p, authority=authority)
    db.commit()
    return {"ok": True}


@router.get("/support-access")
def list_support(p: Principal = Depends(principal), db: Session = Depends(get_db)):
    p.require("admin.users")
    return [dump(s) for s in db.scalars(select(SupportAccess).order_by(SupportAccess.created_at.desc()))]


# ---------------------------------------------------------------- organization & settings
class OrgIn(BaseModel):
    legal_name: str = Field(min_length=1, max_length=200)
    display_name: str = Field(min_length=1, max_length=200)
    address: str | None = None
    gstin: str | None = Field(default=None, pattern=r"^[0-9]{2}[A-Z0-9]{13}$")
    phone: str | None = Field(default=None, max_length=30)
    email: EmailStr | None = None
    website: str | None = Field(default=None, max_length=200)
    default_locale: str = Field(default="en", pattern="^(en|te|hi)$")
    brand: dict = {}


def org_dict(org: Organization | None) -> dict:
    if org is None:
        return {"configured": False, "display_name": "", "legal_name": ""}
    return dump(org, configured=True)


@router.get("/organization")
def get_org(p: Principal = Depends(principal), db: Session = Depends(get_db)):
    return org_dict(db.scalar(select(Organization)))


@router.put("/organization")
def put_org(body: OrgIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    authority = p.require("admin.settings")
    org = db.scalar(select(Organization))
    if org is None:
        org = Organization(**body.model_dump())
        db.add(org)
    else:
        for k, v in body.model_dump().items():
            setattr(org, k, v)
    audit(db, "organization.updated", "organization", None, actor=p, authority=authority, **body.model_dump())
    db.commit()
    return org_dict(org)


@router.post("/organization/logo")
async def upload_logo(file: UploadFile = File(...), p: Principal = Depends(principal), db: Session = Depends(get_db)):
    authority = p.require("admin.settings")
    org = db.scalar(select(Organization))
    if org is None:
        raise Validation("Save the organization details first", code="organization_missing")
    asset = store_upload(db, data=await file.read(), filename=file.filename, kind="logo", project_id=None,
                         uploaded_by=p.id)
    org.logo_media_id = asset.id
    audit(db, "organization.logo", "organization", org.id, actor=p, authority=authority)
    db.commit()
    return org_dict(org)


@router.get("/settings")
def get_settings_all(p: Principal = Depends(principal), db: Session = Depends(get_db)):
    rows = {s.key: s.value for s in db.scalars(select(Setting))}
    return {k: rows.get(k, v) for k, v in DEFAULT_SETTINGS.items()} | {
        k: v for k, v in rows.items() if k not in DEFAULT_SETTINGS and not k.startswith("document.")}  # has its own screen


class SettingIn(BaseModel):
    value: str | int | float | bool | dict | list | None


def _splits(value) -> str:
    """Payment splits offered on a quotation, such as "20/80, 50/50"."""
    try:
        out = [[Decimal(n) for n in one.split("/")] for one in str(value or "").split(",") if one.strip()]
        if not all(sum(one) == 100 and min(one) > 0 for one in out):
            raise ValueError
    except (ArithmeticError, ValueError) as e:
        raise Validation("Write each split as percentages that add up to 100, such as 20/80, 50/50", {"value": "invalid"},
                         code="splits_invalid") from e
    return ", ".join("/".join(f"{n.normalize():f}" for n in one) for one in out)


@router.put("/settings/{key}")
def put_setting(key: str, body: SettingIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    authority = p.require("admin.settings")
    if key not in DEFAULT_SETTINGS:
        raise Validation("Unknown setting", {"key": key}, code="unknown_choice")
    if key.startswith("approval.") and key.endswith("threshold"):
        try:
            if Decimal(str(body.value)) < 0:
                raise ValueError
        except Exception as e:
            raise Validation("Threshold must be a non-negative amount", {"value": "invalid"}, code="threshold_invalid") from e
    if key == "quote.payment_splits":
        body.value = _splits(body.value)
    if key == "invoice.default_due_days" and not (isinstance(body.value, int) and 0 <= body.value <= 365):
        raise Validation("Give a number of days from 0 to 365", {"value": "invalid"}, code="days_invalid")
    row = db.scalar(select(Setting).where(Setting.key == key))
    if row is None:
        db.add(Setting(key=key, value=body.value))
    else:
        row.value = body.value
    audit(db, "setting.updated", "setting", key, actor=p, authority=authority, value=body.value)
    db.commit()
    return {"key": key, "value": body.value}


@router.get("/sequences")
def list_sequences(p: Principal = Depends(principal), db: Session = Depends(get_db)):
    p.require("admin.settings")
    return [dump(s) for s in db.scalars(select(DocumentSequence).order_by(DocumentSequence.key))]


class SequenceIn(BaseModel):
    prefix: str = Field(min_length=1, max_length=20, pattern=r"^[A-Za-z0-9/\-_]+$")
    padding: int = Field(ge=1, le=8)
    reset_yearly: bool = False
    next_value: int | None = Field(default=None, ge=1)


@router.put("/sequences/{key}")
def put_sequence(key: str, body: SequenceIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    authority = p.require("admin.settings")
    seq = db.scalar(select(DocumentSequence).where(DocumentSequence.key == key).with_for_update())
    if seq is None:
        seq = DocumentSequence(key=key, prefix=body.prefix, padding=body.padding, reset_yearly=body.reset_yearly,
                               next_value=body.next_value or 1)
        db.add(seq)
    else:
        if body.next_value is not None and body.next_value < seq.next_value:
            raise Validation("Numbering cannot move backwards (would duplicate numbers)", {"next_value": "too_low"},
                             code="numbering_backwards")
        seq.prefix, seq.padding, seq.reset_yearly = body.prefix, body.padding, body.reset_yearly
        if body.next_value:
            seq.next_value = body.next_value
    audit(db, "sequence.updated", "sequence", key, actor=p, authority=authority, **body.model_dump())
    db.commit()
    return dump(seq)


@router.get("/units")
def units(p: Principal = Depends(principal)):
    return [{"key": k, **v} for k, v in BASES.items()]


# ---------------------------------------------------------------- tax configuration
class TaxIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    tax_type: str = Field(min_length=1, max_length=30)
    rate: Decimal = Field(ge=0, le=100)
    components: list[dict] = []
    hsn_sac: str | None = Field(default=None, max_length=20)
    note: str | None = None


@router.get("/tax-rates")
def list_tax(p: Principal = Depends(principal), db: Session = Depends(get_db)):
    return [dump(t) for t in db.scalars(select(TaxRate).order_by(TaxRate.name))]


@router.post("/tax-rates", status_code=201)
def create_tax(body: TaxIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    authority = p.require("tax.configure")
    if body.components:
        total = sum(Decimal(str(c.get("rate", 0))) for c in body.components)
        if total != body.rate:
            raise Validation("Component rates must add up to the total rate", {"components": "mismatch"},
                             code="tax_parts_mismatch")
    t = TaxRate(**body.model_dump(), status="draft")
    db.add(t)
    audit(db, "tax.created", "tax_rate", t.id, actor=p, authority=authority, **body.model_dump())
    db.commit()
    return dump(t)


@router.post("/tax-rates/{tax_id}/approve")
def approve_tax(tax_id: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    """Accounts confirms applicability before a rate may be used on quotations or invoices."""
    authority = p.require("tax.configure")
    t = get_or_404(db, TaxRate, tax_id)
    if t.status != "draft":
        raise Validation("Only draft rates can be approved", code="invalid_state")
    t.status, t.approved_by, t.approved_at = "approved", p.id, utcnow()
    audit(db, "tax.approved", "tax_rate", t.id, actor=p, authority=authority)
    db.commit()
    return dump(t)


@router.post("/tax-rates/{tax_id}/retire")
def retire_tax(tax_id: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    authority = p.require("tax.configure")
    t = get_or_404(db, TaxRate, tax_id)
    t.status = "retired"
    audit(db, "tax.retired", "tax_rate", t.id, actor=p, authority=authority)
    db.commit()
    return dump(t)


# ---------------------------------------------------------------- terms templates
class TermsIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    locale: str = Field(default="en", pattern="^(en|te|hi)$")
    kind: str = Field(default="quotation", pattern="^(quotation|invoice|handover)$")
    body: str = Field(min_length=1)


@router.get("/terms-templates")
def list_terms(kind: str | None = None, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    stmt = select(TermsTemplate).order_by(TermsTemplate.name)
    if kind:
        stmt = stmt.where(TermsTemplate.kind == kind)
    return [dump(t) for t in db.scalars(stmt)]


@router.post("/terms-templates", status_code=201)
def create_terms(body: TermsIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    authority = p.require("admin.settings", "quote.manage")
    t = TermsTemplate(**body.model_dump(), status="draft")
    db.add(t)
    audit(db, "terms.created", "terms_template", t.id, actor=p, authority=authority)
    db.commit()
    return dump(t)


@router.patch("/terms-templates/{tid}")
def update_terms(tid: uuid.UUID, body: TermsIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    authority = p.require("admin.settings", "quote.manage")
    t = get_or_404(db, TermsTemplate, tid)
    for k, v in body.model_dump().items():
        setattr(t, k, v)
    t.status, t.approved_by = "draft", None  # edits require fresh approval
    audit(db, "terms.updated", "terms_template", t.id, actor=p, authority=authority)
    db.commit()
    return dump(t)


@router.post("/terms-templates/{tid}/approve")
def approve_terms(tid: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    authority = p.require("admin.settings")
    t = get_or_404(db, TermsTemplate, tid)
    t.status, t.approved_by = "approved", p.id
    audit(db, "terms.approved", "terms_template", t.id, actor=p, authority=authority)
    db.commit()
    return dump(t)


# ---------------------------------------------------------------- rate library & templates
class RateIn(BaseModel):
    code: str = Field(min_length=1, max_length=40)
    name: str = Field(min_length=1, max_length=200)
    work_type: str = Field(min_length=1, max_length=40)
    basis: str
    selling_rate: Decimal = Field(ge=0)
    cost_rate: Decimal | None = Field(default=None, ge=0)
    labour_rate: Decimal | None = Field(default=None, ge=0)
    specification: str | None = None
    active: bool = True


@router.get("/rate-items")
def list_rates(q: str | None = None, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    if not (p.has("estimate.manage") or p.has("quote.manage") or p.has("survey.edit") or p.has("admin.settings")):
        raise Forbidden()
    stmt = select(RateItem).order_by(RateItem.work_type, RateItem.name)
    if q:
        stmt = stmt.where(or_(RateItem.name.ilike(f"%{q}%"), RateItem.code.ilike(f"%{q}%")))
    return [dump(r, include_costs=p.has("costing.view")) for r in db.scalars(stmt)]


@router.post("/rate-items", status_code=201)
def create_rate(body: RateIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    authority = p.require("admin.settings", "estimate.manage")
    if body.basis not in BASES:
        raise Validation("Unknown unit basis", {"basis": body.basis}, code="unknown_choice")
    r = RateItem(**body.model_dump())
    db.add(r)
    audit(db, "rate.created", "rate_item", r.id, actor=p, authority=authority)
    db.commit()
    return dump(r)


@router.patch("/rate-items/{rid}")
def update_rate(rid: uuid.UUID, body: RateIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    authority = p.require("admin.settings", "estimate.manage")
    r = get_or_404(db, RateItem, rid)
    for k, v in body.model_dump().items():
        setattr(r, k, v)
    audit(db, "rate.updated", "rate_item", r.id, actor=p, authority=authority)
    db.commit()
    return dump(r)


class TemplateIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    stages: list[dict]
    active: bool = True


@router.get("/project-templates")
def list_templates(p: Principal = Depends(principal), db: Session = Depends(get_db)):
    return [dump(t) for t in db.scalars(select(ProjectTemplate).order_by(ProjectTemplate.name))]


@router.post("/project-templates", status_code=201)
def create_template(body: TemplateIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    authority = p.require("admin.settings", "tasks.manage")
    for s in body.stages:
        if not s.get("name") or Decimal(str(s.get("weight", 1))) < 0:
            raise Validation("Each stage needs a name and a non-negative weight", code="stage_name_needed")
    t = ProjectTemplate(**body.model_dump())
    db.add(t)
    audit(db, "template.created", "project_template", t.id, actor=p, authority=authority)
    db.commit()
    return dump(t)


@router.put("/project-templates/{tid}")
def update_template(tid: uuid.UUID, body: TemplateIn, p: Principal = Depends(principal),
                    db: Session = Depends(get_db)):
    authority = p.require("admin.settings", "tasks.manage")
    t = get_or_404(db, ProjectTemplate, tid)
    t.name, t.stages, t.active = body.name, body.stages, body.active
    audit(db, "template.updated", "project_template", t.id, actor=p, authority=authority)
    db.commit()
    return dump(t)


# ---------------------------------------------------------------- audit & notifications
@router.get("/audit")
def audit_log(resource_type: str | None = None, project_id: uuid.UUID | None = None, action: str | None = None,
              params: PageParams = Depends(page_params), p: Principal = Depends(principal),
              db: Session = Depends(get_db)):
    p.require("admin.audit")
    stmt = select(AuditEvent).order_by(AuditEvent.id.desc())
    if resource_type:
        stmt = stmt.where(AuditEvent.resource_type == resource_type)
    if project_id:
        stmt = stmt.where(AuditEvent.project_id == project_id)
    if action:
        stmt = stmt.where(AuditEvent.action.ilike(f"{action}%"))

    def out(rows):
        names = names_of(db, (e.actor_user_id for e in rows))
        return [dump(e, actor_name=names.get(e.actor_user_id)) for e in rows]

    return paginate(db, stmt, params, bulk=out)


@router.get("/notifications")
def notifications(unread: bool = False, params: PageParams = Depends(page_params), p: Principal = Depends(principal),
                  db: Session = Depends(get_db)):
    stmt = select(Notification).where(Notification.user_id == p.id).order_by(Notification.created_at.desc())
    if unread:
        stmt = stmt.where(Notification.read_at.is_(None))
    out = paginate(db, stmt, params, dump)
    out["unread"] = db.scalar(select(func.count()).where(Notification.user_id == p.id, Notification.read_at.is_(None)))
    return out


@router.post("/notifications/{nid}/read")
def read_notification(nid: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    n = get_or_404(db, Notification, nid)
    if n.user_id != p.id:
        raise Forbidden()
    n.read_at = n.read_at or utcnow()
    db.commit()
    return {"ok": True}


@router.post("/notifications/read-all")
def read_all(p: Principal = Depends(principal), db: Session = Depends(get_db)):
    now = utcnow()
    for n in db.scalars(select(Notification).where(Notification.user_id == p.id, Notification.read_at.is_(None))):
        n.read_at = now
    db.commit()
    return {"ok": True}


@router.get("/share-log")
def share_log(project_id: uuid.UUID | None = Query(None), p: Principal = Depends(principal),
              db: Session = Depends(get_db)):
    p.require("client_access.manage")
    stmt = select(ShareLog).order_by(ShareLog.created_at.desc()).limit(200)
    if project_id:
        stmt = stmt.where(ShareLog.project_id == project_id)
    return [dump(s) for s in db.scalars(stmt)]
