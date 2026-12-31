"""Authentication, effective permissions, project scope, segregation of duties and audit helpers."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import timedelta

from fastapi import Depends, Request
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from hyd.config import get_settings
from hyd.core.errors import Forbidden, NotFound, Unauthenticated
from hyd.core.observe import correlation_id, current
from hyd.core.security import constant_eq, token_hash
from hyd.db import get_db, utcnow
from hyd.models import (
    AuditEvent,
    PermissionOverride,
    ProjectMember,
    Role,
    RolePermission,
    StaffSession,
    SupportAccess,
    User,
    UserRole,
)

STAFF_COOKIE = "hyd_session"
CLIENT_COOKIE = "hyd_client"
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


@dataclass
class Principal:
    user: User
    session: StaffSession
    permissions: set[str]
    project_grants: dict[uuid.UUID, set[str]] = field(default_factory=dict)
    project_denies: dict[uuid.UUID, set[str]] = field(default_factory=dict)
    roles: list[str] = field(default_factory=list)
    _member_projects: set[uuid.UUID] | None = None

    @property
    def id(self) -> uuid.UUID:
        return self.user.id

    def has(self, perm: str, project_id: uuid.UUID | None = None) -> bool:
        if project_id is not None:
            if perm in self.project_denies.get(project_id, set()):
                return False
            if perm in self.project_grants.get(project_id, set()):
                return True
        return perm in self.permissions

    def require(self, *perms: str, project_id: uuid.UUID | None = None) -> str:
        """Require any of ``perms``; returns the permission relied upon (recorded in audit)."""
        for p in perms:
            if self.has(p, project_id):
                return p
        raise Forbidden()


def effective_permissions(db: Session, user: User) -> tuple[set[str], dict, dict, list[str]]:
    rows = db.execute(
        select(Role.key, RolePermission.permission)
        .join(UserRole, UserRole.role_id == Role.id)
        .join(RolePermission, RolePermission.role_id == Role.id, isouter=True)
        .where(UserRole.user_id == user.id, UserRole.revoked_at.is_(None))
    ).all()
    perms = {p for _, p in rows if p}
    roles = sorted({k for k, _ in rows})
    grants: dict[uuid.UUID, set[str]] = {}
    denies: dict[uuid.UUID, set[str]] = {}
    global_deny: set[str] = set()
    for o in db.scalars(
        select(PermissionOverride).where(PermissionOverride.user_id == user.id, PermissionOverride.revoked_at.is_(None))
    ):
        if o.project_id is None:
            if o.effect == "grant":
                perms.add(o.permission)
            else:
                global_deny.add(o.permission)
        else:
            (grants if o.effect == "grant" else denies).setdefault(o.project_id, set()).add(o.permission)
    perms -= global_deny
    return perms, grants, denies, roles


def permissions_of(db: Session, users: list[User]) -> dict[uuid.UUID, tuple[set[str], list[str]]]:
    """Permissions that hold everywhere, and roles, for a list of people: as ``effective_permissions``, in two queries."""
    ids = [u.id for u in users]
    perms: dict[uuid.UUID, set[str]] = {i: set() for i in ids}
    roles: dict[uuid.UUID, set[str]] = {i: set() for i in ids}
    for uid, key, perm in db.execute(
        select(UserRole.user_id, Role.key, RolePermission.permission).join(Role, Role.id == UserRole.role_id)
        .join(RolePermission, RolePermission.role_id == Role.id, isouter=True)
        .where(UserRole.user_id.in_(ids), UserRole.revoked_at.is_(None))
    ):
        roles[uid].add(key)
        if perm:
            perms[uid].add(perm)
    overrides = db.scalars(select(PermissionOverride).where(
        PermissionOverride.user_id.in_(ids), PermissionOverride.revoked_at.is_(None),
        PermissionOverride.project_id.is_(None)).order_by(PermissionOverride.effect.desc()))
    for o in overrides:  # grants before denies, because a deny wins
        (perms[o.user_id].add if o.effect == "grant" else perms[o.user_id].discard)(o.permission)
    return {i: (perms[i], sorted(roles[i])) for i in ids}


def support_window_ok(db: Session, user: User) -> bool:
    rows = db.scalars(select(SupportAccess).where(SupportAccess.user_id == user.id)).all()
    if not rows:
        return True  # ordinary staff account
    today = utcnow().date()
    return any(r.revoked_at is None and r.starts_on <= today <= r.ends_on for r in rows)


def _load_session(request: Request, db: Session) -> tuple[StaffSession, User]:
    raw = request.cookies.get(STAFF_COOKIE)
    if not raw:
        raise Unauthenticated()
    sess = db.scalar(select(StaffSession).where(StaffSession.token_hash == token_hash(raw)))
    now = utcnow()
    settings = get_settings()
    if (
        sess is None or sess.revoked_at is not None or sess.expires_at <= now
        or now - sess.last_seen_at > timedelta(minutes=settings.staff_session_idle_minutes)
    ):
        raise Unauthenticated("Your session has ended. Sign in again.")
    user = db.get(User, sess.user_id)
    if user is None or not user.is_active or not support_window_ok(db, user):
        raise Unauthenticated()
    if (trace := current.get()) is not None:
        trace.user_id = user.id
    if request.method not in SAFE_METHODS:
        header = request.headers.get("x-csrf-token", "")
        if not constant_eq(header, sess.csrf_token):
            raise Forbidden("Security check failed. Reload the page.", code="csrf_failed")
    if now - sess.last_seen_at > timedelta(minutes=1):
        # Written directly: a screen sends several requests at once, and they must not see each other's note as a conflict.
        db.execute(update(StaffSession).where(StaffSession.id == sess.id).values(last_seen_at=now)
                   .execution_options(synchronize_session=False))
        db.commit()
    return sess, user


def current_session_user(request: Request, db: Session = Depends(get_db)) -> tuple[StaffSession, User]:
    """Authenticated but possibly pending MFA (used by MFA verification and /me)."""
    return _load_session(request, db)


def principal(request: Request, db: Session = Depends(get_db)) -> Principal:
    sess, user = _load_session(request, db)
    if user.mfa_enabled and not sess.mfa_passed:
        raise Forbidden("Multi-factor verification required", code="mfa_required")
    perms, grants, denies, roles = effective_permissions(db, user)
    return Principal(user=user, session=sess, permissions=perms, project_grants=grants, project_denies=denies,
                     roles=roles)


def member_project_ids(db: Session, p: Principal) -> set[uuid.UUID]:
    if p._member_projects is None:
        p._member_projects = set(
            db.scalars(select(ProjectMember.project_id).where(
                ProjectMember.user_id == p.id, ProjectMember.removed_at.is_(None)))
        )
    return p._member_projects


def can_access_project(db: Session, p: Principal, project_id: uuid.UUID) -> bool:
    if "projects.view" in p.project_denies.get(project_id, set()):
        return False
    return p.has("projects.all") or project_id in member_project_ids(db, p)


def ensure_project(db: Session, p: Principal, project_id: uuid.UUID, *perms: str) -> str:
    """Project scope first (unassigned staff get 404, not a hint), then the action permission."""
    from hyd.models import Project

    if db.get(Project, project_id) is None or not can_access_project(db, p, project_id):
        raise NotFound("Project")
    return p.require(*perms, project_id=project_id) if perms else "projects.view"


def visible_project_filter(db: Session, p: Principal, column):
    """SQL filter restricting a project_id column to projects the principal may see."""
    if p.has("projects.all"):
        return True
    ids = member_project_ids(db, p)
    return column.in_(ids) if ids else False


def ensure_independent(p: Principal, *actor_ids: uuid.UUID | None, what: str = "this request") -> None:
    """Segregation of duties: the same identity cannot independently approve its own submission,
    regardless of how many roles it holds."""
    if any(a is not None and a == p.id for a in actor_ids):
        raise Forbidden(f"An independent person must approve {what}", code="self_approval_forbidden")


def audit(db: Session, action: str, resource_type: str, resource_id, *, actor: Principal | None = None,
          grant_id: uuid.UUID | None = None, project_id: uuid.UUID | None = None, authority: str | None = None,
          **summary) -> None:
    db.add(AuditEvent(
        at=utcnow(), actor_user_id=actor.id if actor else None, actor_grant_id=grant_id, authority=authority,
        action=action, resource_type=resource_type, resource_id=str(resource_id) if resource_id else None,
        project_id=project_id, summary=_jsonable(summary), correlation_id=correlation_id.get(),
    ))


def _jsonable(v):
    from datetime import date, datetime
    from decimal import Decimal

    if isinstance(v, dict):
        return {k: _jsonable(x) for k, x in v.items()}
    if isinstance(v, list | tuple | set):
        return [_jsonable(x) for x in v]
    if isinstance(v, Decimal | uuid.UUID):
        return str(v)
    if isinstance(v, datetime | date):
        return v.isoformat()
    return v


def get_or_404(db: Session, model, obj_id, what: str | None = None):
    obj = db.get(model, obj_id)
    if obj is None:
        raise NotFound(what or model.__name__)
    return obj


def load_scoped(db: Session, p: Principal, model, obj_id, *perms: str, what: str | None = None):
    """Load a project-bound record, enforcing project scope + permission. Returns (obj, authority)."""
    obj = get_or_404(db, model, obj_id, what)
    authority = ensure_project(db, p, obj.project_id, *perms)
    return obj, authority
