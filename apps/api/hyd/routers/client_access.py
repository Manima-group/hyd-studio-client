"""Staff management of private client access (link token + secret code) and manual share/dial helpers.

Secrets are returned exactly once (on creation or rotation) and stored only as keyed hashes.
WhatsApp sharing builds a ``wa.me`` link the user opens and sends themselves; nothing is sent by the server
and no delivery status is ever recorded.
"""

import re
import uuid
from datetime import timedelta
from urllib.parse import quote

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from hyd.config import get_settings
from hyd.core.deps import Principal, audit, ensure_project, load_scoped, principal
from hyd.core.errors import Validation
from hyd.core.security import new_code, new_token, token_hash
from hyd.core.serialize import dump
from hyd.db import get_db, utcnow
from hyd.models import AccessGrant, ClientFeedback, ClientSession, DecisionRequest, MediaAsset, ShareLog

router = APIRouter(tags=["client-access"])


def code_hash(grant_id: uuid.UUID, code: str) -> str:
    """Codes are bound to their grant so the same code can never unlock another project."""
    return token_hash(f"code:{grant_id}:{code.strip().upper()}")


def portal_url(token: str) -> str:
    return f"{get_settings().portal_base_url.rstrip('/')}/{token}"


def grant_out(g: AccessGrant) -> dict:
    now = utcnow()
    state = g.status
    if state == "active" and g.expires_at <= now:
        state = "expired"
    elif state == "active" and g.locked_until and g.locked_until > now:
        state = "locked"
    return dump(g, effective_status=state)


def revoke_sessions(db: Session, grant_id: uuid.UUID) -> None:
    db.execute(update(ClientSession).where(ClientSession.grant_id == grant_id, ClientSession.revoked_at.is_(None))
               .values(revoked_at=utcnow()))


class GrantIn(BaseModel):
    label: str = Field(min_length=1, max_length=120)
    valid_days: int = Field(default=180, ge=1, le=730)
    session_minutes: int | None = Field(default=None, ge=15, le=60 * 24 * 30)


@router.get("/projects/{pid}/access-grants")
def list_grants(pid: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    ensure_project(db, p, pid, "client_access.manage")
    rows = db.scalars(select(AccessGrant).where(AccessGrant.project_id == pid).order_by(AccessGrant.created_at.desc()))
    return [grant_out(g) for g in rows]


@router.post("/projects/{pid}/access-grants", status_code=201)
def create_grant(pid: uuid.UUID, body: GrantIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    authority = ensure_project(db, p, pid, "client_access.manage")
    s = get_settings()
    token, code = new_token(), new_code(s.client_code_length)
    g = AccessGrant(id=uuid.uuid4(), project_id=pid, label=body.label.strip(), token_hash=token_hash(token),
                    code_hash="", expires_at=utcnow() + timedelta(days=body.valid_days),
                    session_minutes=body.session_minutes or s.client_session_minutes, created_by=p.id)
    g.code_hash = code_hash(g.id, code)
    db.add(g)
    db.flush()
    audit(db, "client_access.created", "access_grant", g.id, actor=p, authority=authority, project_id=pid,
          label=g.label, expires_at=g.expires_at)
    db.commit()
    # The only time the link and code are visible. They are not logged or stored in clear text.
    return {**grant_out(g), "access_url": portal_url(token), "code": code}


class RotateIn(BaseModel):
    rotate_link: bool = False


@router.post("/access-grants/{gid}/rotate")
def rotate_grant(gid: uuid.UUID, body: RotateIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    g, authority = load_scoped(db, p, AccessGrant, gid, "client_access.manage", what="Access")
    if g.status != "active":
        raise Validation("Revoked access cannot be rotated; create a new access instead", code="grant_revoked")
    code = new_code(get_settings().client_code_length)
    g.code_hash = code_hash(g.id, code)
    out: dict = {"code": code}
    if body.rotate_link:
        token = new_token()
        g.token_hash = token_hash(token)
        out["access_url"] = portal_url(token)
    g.rotated_at, g.failed_attempts, g.locked_until = utcnow(), 0, None
    revoke_sessions(db, g.id)
    audit(db, "client_access.rotated", "access_grant", g.id, actor=p, authority=authority, project_id=g.project_id,
          link_rotated=body.rotate_link)
    db.commit()
    return {**grant_out(g), **out}


class RevokeIn(BaseModel):
    reason: str = Field(min_length=1, max_length=1000)


@router.post("/access-grants/{gid}/revoke")
def revoke_grant(gid: uuid.UUID, body: RevokeIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    g, authority = load_scoped(db, p, AccessGrant, gid, "client_access.manage", what="Access")
    if g.status == "revoked":
        return grant_out(g)
    g.status, g.revoked_by, g.revoked_reason = "revoked", p.id, body.reason
    revoke_sessions(db, g.id)
    audit(db, "client_access.revoked", "access_grant", g.id, actor=p, authority=authority, project_id=g.project_id,
          reason=body.reason)
    db.commit()
    return grant_out(g)


@router.post("/access-grants/{gid}/unlock")
def unlock_grant(gid: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    g, authority = load_scoped(db, p, AccessGrant, gid, "client_access.manage", what="Access")
    g.failed_attempts, g.locked_until = 0, None
    audit(db, "client_access.unlocked", "access_grant", g.id, actor=p, authority=authority, project_id=g.project_id)
    db.commit()
    return grant_out(g)


class ExtendIn(BaseModel):
    valid_days: int = Field(ge=1, le=730)


@router.post("/access-grants/{gid}/extend")
def extend_grant(gid: uuid.UUID, body: ExtendIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    g, authority = load_scoped(db, p, AccessGrant, gid, "client_access.manage", what="Access")
    if g.status != "active":
        raise Validation("Revoked access cannot be extended", code="grant_revoked")
    g.expires_at = utcnow() + timedelta(days=body.valid_days)
    audit(db, "client_access.extended", "access_grant", g.id, actor=p, authority=authority, project_id=g.project_id,
          expires_at=g.expires_at)
    db.commit()
    return grant_out(g)


# ---------------------------------------------------------------- manual sharing and dial links
PURPOSES = {"client_access_link", "client_access_code", "quotation", "invoice", "receipt", "progress_update",
            "follow_up", "payment_reminder", "handover", "general"}


def normalize_phone(phone: str | None) -> str | None:
    """Digits only, country code included. Ten-digit numbers are assumed to be Indian mobiles (+91)."""
    if not phone:
        return None
    digits = re.sub(r"\D", "", phone)
    if len(digits) == 10:
        digits = "91" + digits
    if not 8 <= len(digits) <= 15:
        raise Validation("Enter a valid phone number with country code", {"phone": "invalid"}, code="phone_invalid")
    return digits


class ShareIn(BaseModel):
    project_id: uuid.UUID | None = None
    purpose: str
    text: str = Field(min_length=1, max_length=3000)
    phone: str | None = Field(default=None, max_length=30)
    channel: str = Field(default="whatsapp_manual", pattern="^(whatsapp_manual|copy_text)$")


@router.post("/share", status_code=201)
def share(body: ShareIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    """Builds a manual-share link and records the intent. The user picks the recipient and presses send."""
    if body.purpose not in PURPOSES:
        raise Validation("Unknown share purpose", {"purpose": "invalid"}, code="unknown_choice")
    if body.project_id:
        ensure_project(db, p, body.project_id)
    phone = normalize_phone(body.phone)
    url = None
    if body.channel == "whatsapp_manual":
        url = f"https://wa.me/{phone or ''}?text={quote(body.text)}"
    # Never keep a secret code in the log, even if the user typed it into the message.
    preview = re.sub(r"\b[A-Z0-9]{6,12}\b", "••••", body.text)[:200]
    db.add(ShareLog(project_id=body.project_id, user_id=p.id, channel=body.channel, purpose=body.purpose,
                    text_preview=preview))
    db.commit()
    return {"url": url, "channel": body.channel, "delivery": "not_tracked"}


class DialIn(BaseModel):
    project_id: uuid.UUID | None = None
    phone: str = Field(min_length=3, max_length=30)
    purpose: str = "follow_up"


@router.post("/dial", status_code=201)
def dial(body: DialIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    """Returns a ``tel:`` link; outcome notes are recorded separately as a communication log."""
    if body.project_id:
        ensure_project(db, p, body.project_id)
    phone = normalize_phone(body.phone)
    db.add(ShareLog(project_id=body.project_id, user_id=p.id, channel="dial", purpose=body.purpose[:60]))
    db.commit()
    return {"url": f"tel:+{phone}"}


# ---------------------------------------------------------------- client input inbox (staff side)
CLIENT_INBOX_PERMS = ("client_access.manage", "projects.manage", "updates.publish")


@router.get("/projects/{pid}/client-feedback")
def list_client_feedback(pid: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    ensure_project(db, p, pid, *CLIENT_INBOX_PERMS)
    rows = db.scalars(select(ClientFeedback).where(ClientFeedback.project_id == pid)
                      .order_by(ClientFeedback.created_at.desc()))
    return [dump(f) for f in rows]


class FeedbackReply(BaseModel):
    response: str = Field(min_length=1, max_length=4000)
    close: bool = False


@router.post("/client-feedback/{fid}/respond")
def respond_feedback(fid: uuid.UUID, body: FeedbackReply, p: Principal = Depends(principal),
                     db: Session = Depends(get_db)):
    """The reply is shown to the client in the portal; nothing is sent outside the app."""
    f, authority = load_scoped(db, p, ClientFeedback, fid, *CLIENT_INBOX_PERMS)
    if f.status == "closed":
        raise Validation("This feedback is closed", code="invalid_state")
    f.response, f.handled_by = body.response.strip(), p.id
    f.status = "closed" if body.close else "acknowledged"
    audit(db, "client_feedback.responded", "client_feedback", f.id, actor=p, authority=authority,
          project_id=f.project_id, closed=body.close)
    db.commit()
    return dump(f)


@router.get("/projects/{pid}/client-uploads")
def list_client_uploads(pid: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    from hyd.routers.media import medias_out

    ensure_project(db, p, pid, *CLIENT_INBOX_PERMS, "design.manage")
    rows = db.scalars(select(MediaAsset).where(MediaAsset.project_id == pid, MediaAsset.uploaded_by_grant.is_not(None))
                      .order_by(MediaAsset.created_at.desc()))
    return medias_out(db, rows.all())


@router.get("/projects/{pid}/decision-requests")
def list_decision_requests(pid: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    ensure_project(db, p, pid)
    rows = db.scalars(select(DecisionRequest).where(DecisionRequest.project_id == pid)
                      .order_by(DecisionRequest.created_at.desc()))
    return [dump(d) for d in rows]
