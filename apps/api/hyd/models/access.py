from sqlalchemy import CheckConstraint, Index, UniqueConstraint
from sqlalchemy import text as sql_text

from hyd.db import Base, Entity
from hyd.models._types import (
    Boolean,
    Date,
    Integer,
    JSONType,
    Mapped,
    String,
    Text,
    date,
    datetime,
    fk,
    mapped_column,
    string,
    text,
    trgm,
    ts,
    user_fk,
    uuid,
)


class Organization(Entity, Base):
    """The single business using this installation. All identity fields are entered by an admin."""

    __tablename__ = "organization"
    legal_name: Mapped[str] = string(200, nullable=False)
    display_name: Mapped[str] = string(200, nullable=False)
    address: Mapped[str | None] = text()
    gstin: Mapped[str | None] = string(20)
    phone: Mapped[str | None] = string(30)
    email: Mapped[str | None] = string(200)
    website: Mapped[str | None] = string(200)
    logo_media_id: Mapped[uuid.UUID | None] = fk("media_assets.id", index=False, ondelete="SET NULL")
    default_locale: Mapped[str] = mapped_column(String(5), default="en", nullable=False)
    brand: Mapped[dict] = mapped_column(JSONType, default=dict, nullable=False)


class Setting(Entity, Base):
    __tablename__ = "settings"
    key: Mapped[str] = string(100, nullable=False, unique=True)
    value: Mapped[dict | list | str | int | None] = mapped_column(JSONType, nullable=True)
    description: Mapped[str | None] = text()


class DocumentSequence(Entity, Base):
    __tablename__ = "document_sequences"
    key: Mapped[str] = string(40, nullable=False, unique=True)  # quotation, invoice, receipt, project, ...
    prefix: Mapped[str] = string(20, nullable=False)
    padding: Mapped[int] = mapped_column(Integer, default=4, nullable=False)
    next_value: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    reset_yearly: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    year: Mapped[int | None] = mapped_column(Integer)


class User(Entity, Base):
    __tablename__ = "users"
    email: Mapped[str] = string(254, nullable=False)
    display_name: Mapped[str] = string(120, nullable=False)
    phone: Mapped[str | None] = string(30)
    trade: Mapped[str | None] = string(80)
    password_hash: Mapped[str | None] = string(255)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    locale: Mapped[str] = mapped_column(String(5), default="en", nullable=False)
    mfa_secret: Mapped[str | None] = string(64)
    mfa_enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    permission_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    must_change_password: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    invite_token_hash: Mapped[str | None] = string(64, index=True)
    invite_expires_at: Mapped[datetime | None] = ts()
    reset_token_hash: Mapped[str | None] = string(64, index=True)
    reset_expires_at: Mapped[datetime | None] = ts()
    last_login_at: Mapped[datetime | None] = ts()
    failed_logins: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    locked_until: Mapped[datetime | None] = ts()
    deactivated_at: Mapped[datetime | None] = ts()

    __table_args__ = (Index("uq_users_email_lower", sql_text("lower(email)"), unique=True),)


class Role(Entity, Base):
    __tablename__ = "roles"
    key: Mapped[str] = string(40, nullable=False, unique=True)
    label: Mapped[str] = string(80, nullable=False)
    description: Mapped[str | None] = text()


class RolePermission(Entity, Base):
    __tablename__ = "role_permissions"
    role_id: Mapped[uuid.UUID] = fk("roles.id", nullable=False, ondelete="CASCADE")
    permission: Mapped[str] = string(60, nullable=False)
    __table_args__ = (UniqueConstraint("role_id", "permission"),)


class UserRole(Entity, Base):
    __tablename__ = "user_roles"
    user_id: Mapped[uuid.UUID] = fk("users.id", nullable=False)
    role_id: Mapped[uuid.UUID] = fk("roles.id", nullable=False)
    granted_by: Mapped[uuid.UUID | None] = user_fk()
    revoked_at: Mapped[datetime | None] = ts()
    revoked_by: Mapped[uuid.UUID | None] = user_fk()
    __table_args__ = (
        Index("uq_user_roles_active", "user_id", "role_id", unique=True, postgresql_where=sql_text("revoked_at IS NULL")),
    )


class PermissionOverride(Entity, Base):
    """Granular grant or restriction for one user, optionally limited to one project. Deny wins."""

    __tablename__ = "permission_overrides"
    user_id: Mapped[uuid.UUID] = fk("users.id", nullable=False)
    permission: Mapped[str] = string(60, nullable=False)
    effect: Mapped[str] = string(5, nullable=False)
    project_id: Mapped[uuid.UUID | None] = fk("projects.id")
    reason: Mapped[str | None] = text()
    granted_by: Mapped[uuid.UUID | None] = user_fk()
    revoked_at: Mapped[datetime | None] = ts()
    __table_args__ = (CheckConstraint("effect in ('grant','deny')", name="effect"),)


class ProjectMember(Entity, Base):
    __tablename__ = "project_members"
    project_id: Mapped[uuid.UUID] = fk("projects.id", nullable=False)
    user_id: Mapped[uuid.UUID] = fk("users.id", nullable=False)
    responsibility: Mapped[str | None] = string(80)
    added_by: Mapped[uuid.UUID | None] = user_fk()
    removed_at: Mapped[datetime | None] = ts()
    removed_by: Mapped[uuid.UUID | None] = user_fk()
    __table_args__ = (
        Index("uq_project_members_active", "project_id", "user_id", unique=True,
              postgresql_where=sql_text("removed_at IS NULL")),
    )


class StaffSession(Entity, Base):
    __tablename__ = "staff_sessions"
    user_id: Mapped[uuid.UUID] = fk("users.id", nullable=False)
    token_hash: Mapped[str] = string(64, nullable=False, unique=True)
    csrf_token: Mapped[str] = string(64, nullable=False)
    expires_at: Mapped[datetime] = ts(nullable=False)
    last_seen_at: Mapped[datetime] = ts(nullable=False)
    revoked_at: Mapped[datetime | None] = ts()
    mfa_passed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    user_agent: Mapped[str | None] = string(200)


class AuditEvent(Base):
    """Append-only (a database trigger rejects UPDATE and DELETE)."""

    __tablename__ = "audit_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    at: Mapped[datetime] = ts(nullable=False)
    actor_user_id: Mapped[uuid.UUID | None] = fk("users.id")
    actor_grant_id: Mapped[uuid.UUID | None] = fk("access_grants.id")
    authority: Mapped[str | None] = string(120)  # permission or role relied on
    action: Mapped[str] = string(80, nullable=False, index=True)
    resource_type: Mapped[str] = string(60, nullable=False)
    resource_id: Mapped[str | None] = string(64, index=True)
    project_id: Mapped[uuid.UUID | None] = fk("projects.id")
    summary: Mapped[dict] = mapped_column(JSONType, default=dict, nullable=False)
    correlation_id: Mapped[str | None] = string(64)
    __table_args__ = (
        trgm("ix_audit_events_action_trgm", "action"),
    )


class Notification(Entity, Base):
    __tablename__ = "notifications"
    user_id: Mapped[uuid.UUID] = fk("users.id", nullable=False)
    project_id: Mapped[uuid.UUID | None] = fk("projects.id")
    kind: Mapped[str] = string(60, nullable=False)
    title: Mapped[str] = string(200, nullable=False)
    body: Mapped[str | None] = text()
    link: Mapped[str | None] = string(300)
    read_at: Mapped[datetime | None] = ts()
    __table_args__ = (
        Index("ix_notifications_user_created", "user_id", "created_at"),
        Index("ix_notifications_unread", "user_id", postgresql_where=sql_text("read_at IS NULL")),
    )


class IdempotencyRecord(Entity, Base):
    __tablename__ = "idempotency_records"
    scope: Mapped[str] = string(120, nullable=False)  # user/grant id + endpoint
    key: Mapped[str] = string(80, nullable=False)
    response: Mapped[dict] = mapped_column(JSONType, nullable=False)
    status_code: Mapped[int] = mapped_column(Integer, nullable=False, default=200)
    __table_args__ = (UniqueConstraint("scope", "key"),)


class SupportAccess(Entity, Base):
    """Time-boxed implementation-partner support access; none exists by default."""

    __tablename__ = "support_access"
    user_id: Mapped[uuid.UUID] = fk("users.id", nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    starts_on: Mapped[date] = mapped_column(Date, nullable=False)
    ends_on: Mapped[date] = mapped_column(Date, nullable=False)
    approved_by: Mapped[uuid.UUID] = fk("users.id", nullable=False)
    revoked_at: Mapped[datetime | None] = ts()


class ErrorEvent(Entity, Base):
    """An unexpected error, one row per cause. Written by ``core/observe.py``, read by developers at /errors."""

    __tablename__ = "error_events"
    fingerprint: Mapped[str] = string(64, nullable=False, unique=True)
    source: Mapped[str] = string(10, nullable=False)  # api|job|browser
    kind: Mapped[str] = string(120, nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    place: Mapped[str] = string(300, nullable=False)  # file, line and function
    trace: Mapped[str] = mapped_column(Text, nullable=False)
    path: Mapped[str | None] = string(300)
    count: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    last_seen_at: Mapped[datetime] = ts(nullable=False)
    last_reference: Mapped[str | None] = string(64)
    last_user_id: Mapped[uuid.UUID | None] = user_fk()
    release: Mapped[str | None] = string(64)
    resolved_at: Mapped[datetime | None] = ts()
    __table_args__ = (Index("ix_error_events_last_seen_at", "last_seen_at"),)
