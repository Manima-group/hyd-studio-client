"""Shared helpers: document numbering, idempotency, notifications, pagination, settings lookup."""

from __future__ import annotations

import uuid
from typing import Any
from zoneinfo import ZoneInfo

from fastapi import Query
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from hyd.config import get_settings
from hyd.core.bulk import memo_active, once
from hyd.db import utcnow
from hyd.models import DocumentSequence, IdempotencyRecord, Notification, Setting

DEFAULT_PREFIXES = {
    "project": "PRJ-", "quotation": "Q-", "invoice": "INV-", "receipt": "RCP-", "credit_note": "CN-", "change_order": "CO-",
    "material_request": "MR-", "purchase_order": "PO-", "service_ticket": "SR-",
}

DEFAULT_SETTINGS: dict[str, Any] = {
    "approval.material_request_threshold": "50000",  # purchase orders above this need owner approval; requests always do
    "approval.bill_threshold": "25000",
    "security.require_mfa_for_admins": False,
    "quote.default_validity_days": 30,
    "quote.payment_splits": "20/80, 50/50, 20/50/30",  # offered when a quotation is prepared
    "invoice.default_due_days": 7,
    "invoice.payment_instructions": "",  # bank or UPI details printed on every invoice, unless changed on it
    "units.metric_enabled": True,
    "attendance.default_radius_m": 150,
    "attendance.default_max_accuracy_m": 60,
    "attendance.default_max_age_seconds": 180,
    "uploads.client_reference_max_per_day": 20,
}


def setting(db: Session, key: str):
    row = db.scalar(select(Setting).where(Setting.key == key))
    return row.value if row is not None else DEFAULT_SETTINGS.get(key)


def next_number(db: Session, key: str) -> str:
    seq = db.scalar(select(DocumentSequence).where(DocumentSequence.key == key).with_for_update())
    if seq is None:
        seq = DocumentSequence(key=key, prefix=DEFAULT_PREFIXES.get(key, key.upper()[:3] + "-"), padding=4,
                               next_value=1)
        db.add(seq)
        db.flush()
        seq = db.scalar(select(DocumentSequence).where(DocumentSequence.key == key).with_for_update())
    year = utcnow().astimezone(ZoneInfo(get_settings().timezone)).year
    if seq.reset_yearly and seq.year != year:
        seq.year, seq.next_value = year, 1
    n = seq.next_value
    seq.next_value = n + 1
    db.flush()
    body = str(n).zfill(seq.padding)
    return f"{seq.prefix}{year}-{body}" if seq.reset_yearly else f"{seq.prefix}{body}"


def idem_lookup(db: Session, scope: str, key: str | None):
    if not key:
        return None
    rec = db.scalar(select(IdempotencyRecord).where(IdempotencyRecord.scope == scope, IdempotencyRecord.key == key))
    return rec.response if rec else None


def idem_store(db: Session, scope: str, key: str | None, response: dict) -> None:
    if key:
        db.add(IdempotencyRecord(scope=scope, key=key[:80], response=response))


def notify(db: Session, user_ids, kind: str, title: str, *, body: str | None = None, link: str | None = None,
           project_id: uuid.UUID | None = None, exclude: uuid.UUID | None = None) -> None:
    for uid in {u for u in user_ids if u and u != exclude}:
        db.add(Notification(user_id=uid, kind=kind, title=title, body=body, link=link, project_id=project_id))


def users_with_permission(db: Session, perm: str, project_id: uuid.UUID | None = None,
                          invited: bool = False) -> list[uuid.UUID]:
    """People who can act on ``perm`` now. Somebody who has not yet accepted the invitation can't, so nothing waits for
    them; ``invited`` counts them in."""
    from hyd.models import PermissionOverride, RolePermission, User, UserRole

    def by_role(key: str, *where) -> set[uuid.UUID]:
        return set(db.scalars(select(User.id).join(UserRole, UserRole.user_id == User.id)
                              .join(RolePermission, RolePermission.role_id == UserRole.role_id)
                              .where(UserRole.revoked_at.is_(None), RolePermission.permission == key, *where)))

    def overridden(effect: str) -> set[uuid.UUID]:
        return set(db.scalars(select(PermissionOverride.user_id).where(
            PermissionOverride.permission == perm, PermissionOverride.effect == effect,
            PermissionOverride.revoked_at.is_(None), *([PermissionOverride.project_id.is_(None)] if effect == "deny" else []))))

    def holders() -> set[uuid.UUID]:
        here = select(User.id).where(User.is_active.is_(True))
        if not invited:
            here = here.where(User.password_hash.is_not(None))
        return ((by_role(perm) | overridden("grant")) - overridden("deny")) & set(db.scalars(here))

    ids = once(db, ("holders", perm, invited), holders)
    if project_id is not None:
        ids = ids & (once(db, "sees_all", lambda: by_role("projects.all")) | _members(db, project_id))
    return sorted(ids)


def project_labels(db: Session, ids) -> dict[uuid.UUID, dict]:
    """The code and title shown beside records of several projects, read in one query."""
    from hyd.models import Project

    return {i: {"project_code": code, "project_title": title} for i, code, title in db.execute(
        select(Project.id, Project.code, Project.title).where(Project.id.in_(set(ids))))}


def _members(db: Session, project_id: uuid.UUID) -> set[uuid.UUID]:
    from hyd.models import ProjectMember

    stmt = select(ProjectMember.project_id, ProjectMember.user_id).where(ProjectMember.removed_at.is_(None))
    if not memo_active(db):
        return {u for _, u in db.execute(stmt.where(ProjectMember.project_id == project_id))}

    def everyone() -> dict[uuid.UUID, set[uuid.UUID]]:
        out: dict[uuid.UUID, set[uuid.UUID]] = {}
        for pid, uid in db.execute(stmt):
            out.setdefault(pid, set()).add(uid)
        return out

    return once(db, "members", everyone).get(project_id, set())


class PageParams(BaseModel):
    limit: int
    offset: int


def page_params(limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0)) -> PageParams:
    return PageParams(limit=limit, offset=offset)


def like(text: str) -> str:
    """A "contains" pattern for ILIKE in which the person's own % and _ are ordinary characters."""
    return "%" + text.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def paginate(db: Session, stmt, params: PageParams, serialize=None, *, bulk=None) -> dict:
    """One page of ``stmt`` and the total. ``bulk`` turns the list of rows into the list of items, so that it can read
    what belongs to them in one query; ``serialize`` is for rows that need nothing else."""
    total = db.scalar(stmt.with_only_columns(func.count(), maintain_column_froms=True).order_by(None))
    rows = db.scalars(stmt.limit(params.limit).offset(params.offset)).all()
    return {"items": bulk(rows) if bulk else [serialize(r) for r in rows], "total": total, "limit": params.limit,
            "offset": params.offset}
