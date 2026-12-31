"""Media, client access, communication, quality, handover and warranty."""

from datetime import date

from sqlalchemy import BigInteger, Boolean, CheckConstraint, Date, Index, Integer, UniqueConstraint

from hyd.db import Base, Entity
from hyd.models._types import (
    MONEY,
    Decimal,
    JSONType,
    Mapped,
    datetime,
    fk,
    mapped_column,
    project_fk,
    req_text,
    status_col,
    string,
    text,
    ts,
    user_fk,
    uuid,
)

# ---------------------------------------------------------------- media


class MediaAsset(Entity, Base):
    __tablename__ = "media_assets"
    project_id: Mapped[uuid.UUID | None] = fk("projects.id")
    kind: Mapped[str] = string(20, nullable=False)  # photo|video|document|drawing|bill|generated|reference|logo
    storage_key: Mapped[str] = string(300, nullable=False, unique=True)
    original_name: Mapped[str | None] = string(255)
    mime: Mapped[str] = string(100, nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    sha256: Mapped[str] = string(64, nullable=False, index=True)
    width: Mapped[int | None] = mapped_column(Integer)
    height: Mapped[int | None] = mapped_column(Integer)
    pages: Mapped[int | None] = mapped_column(Integer)
    scan_status: Mapped[str] = string(15, nullable=False, default="pending")  # pending|clean|infected|error
    status: Mapped[str] = status_col("active")  # active|quarantined|superseded|withdrawn
    caption: Mapped[str | None] = text()
    room_id: Mapped[uuid.UUID | None] = fk("rooms.id", index=False)
    stage_id: Mapped[uuid.UUID | None] = fk("stages.id", index=False)
    task_id: Mapped[uuid.UUID | None] = fk("tasks.id", index=False)
    site_visit_id: Mapped[uuid.UUID | None] = fk("site_visits.id")  # taken on an enquiry visit, before a project exists
    visit_room_id: Mapped[uuid.UUID | None] = fk("site_visit_measurements.id", ondelete="SET NULL")  # the room it shows
    tags: Mapped[list] = mapped_column(JSONType, default=list, nullable=False)
    taken_at: Mapped[datetime | None] = ts()
    uploaded_by: Mapped[uuid.UUID | None] = user_fk()
    uploaded_by_grant: Mapped[uuid.UUID | None] = fk("access_grants.id", index=False)
    superseded_by: Mapped[uuid.UUID | None] = fk("media_assets.id", index=False)
    __table_args__ = (
        Index("ix_media_assets_project_created", "project_id", "created_at"),
    )


class MediaDerivative(Entity, Base):
    __tablename__ = "media_derivatives"
    media_id: Mapped[uuid.UUID] = fk("media_assets.id", nullable=False, ondelete="CASCADE")
    variant: Mapped[str] = string(15, nullable=False)  # thumb|web
    storage_key: Mapped[str] = string(300, nullable=False, unique=True)
    mime: Mapped[str] = string(100, nullable=False)
    width: Mapped[int | None] = mapped_column(Integer)
    height: Mapped[int | None] = mapped_column(Integer)
    __table_args__ = (UniqueConstraint("media_id", "variant"),)


class Publication(Entity, Base):
    """Approval gate: nothing is client-visible until a publication is ``published``."""

    __tablename__ = "publications"
    project_id: Mapped[uuid.UUID] = project_fk()
    kind: Mapped[str] = string(20, nullable=False)  # photo|update|progress|document
    media_id: Mapped[uuid.UUID | None] = fk("media_assets.id")
    daily_report_id: Mapped[uuid.UUID | None] = fk("daily_reports.id", index=False)
    title: Mapped[str | None] = string(200)
    body: Mapped[str | None] = text()
    status: Mapped[str] = status_col("pending")
    requested_by: Mapped[uuid.UUID | None] = user_fk()
    published_by: Mapped[uuid.UUID | None] = user_fk()
    published_at: Mapped[datetime | None] = ts()
    withdrawn_reason: Mapped[str | None] = text()


class DocumentRecord(Entity, Base):
    """Versioned project document library (drawings, contracts, warranty documents, as-built...)."""

    __tablename__ = "documents"
    project_id: Mapped[uuid.UUID] = project_fk()
    title: Mapped[str] = string(200, nullable=False)
    category: Mapped[str] = string(40, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    media_id: Mapped[uuid.UUID] = fk("media_assets.id", nullable=False)
    room_id: Mapped[uuid.UUID | None] = fk("rooms.id", index=False)
    stage_id: Mapped[uuid.UUID | None] = fk("stages.id", index=False)
    client_visible: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    previous_id: Mapped[uuid.UUID | None] = fk("documents.id", index=False)
    uploaded_by: Mapped[uuid.UUID | None] = user_fk()


# ---------------------------------------------------------------- client access


class AccessGrant(Entity, Base):
    __tablename__ = "access_grants"
    project_id: Mapped[uuid.UUID] = project_fk()
    label: Mapped[str] = string(120, nullable=False)  # whom the access was issued to (free text)
    token_hash: Mapped[str] = string(64, nullable=False, unique=True)
    code_hash: Mapped[str] = string(64, nullable=False)
    status: Mapped[str] = status_col("active")  # active|revoked
    expires_at: Mapped[datetime] = ts(nullable=False)
    session_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    failed_attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    locked_until: Mapped[datetime | None] = ts()
    last_used_at: Mapped[datetime | None] = ts()
    rotated_at: Mapped[datetime | None] = ts()
    created_by: Mapped[uuid.UUID] = fk("users.id", nullable=False)
    revoked_by: Mapped[uuid.UUID | None] = user_fk()
    revoked_reason: Mapped[str | None] = text()


class ClientSession(Entity, Base):
    __tablename__ = "client_sessions"
    grant_id: Mapped[uuid.UUID] = fk("access_grants.id", nullable=False)
    project_id: Mapped[uuid.UUID] = project_fk()
    token_hash: Mapped[str] = string(64, nullable=False, unique=True)
    csrf_token: Mapped[str] = string(64, nullable=False)
    expires_at: Mapped[datetime] = ts(nullable=False)
    revoked_at: Mapped[datetime | None] = ts()
    grant_rotation_marker: Mapped[datetime | None] = ts()  # grant.rotated_at at creation


class AccessAttempt(Entity, Base):
    __tablename__ = "access_attempts"
    grant_id: Mapped[uuid.UUID | None] = fk("access_grants.id")
    source_hash: Mapped[str] = string(64, nullable=False, index=True)
    success: Mapped[bool] = mapped_column(Boolean, nullable=False)


class ClientFeedback(Entity, Base):
    __tablename__ = "client_feedback"
    project_id: Mapped[uuid.UUID] = project_fk()
    grant_id: Mapped[uuid.UUID | None] = fk("access_grants.id", index=False)
    message: Mapped[str] = req_text()
    media_ids: Mapped[list] = mapped_column(JSONType, default=list, nullable=False)
    status: Mapped[str] = status_col("new")  # new|acknowledged|closed
    response: Mapped[str | None] = text()
    handled_by: Mapped[uuid.UUID | None] = user_fk()


class DecisionRequest(Entity, Base):
    __tablename__ = "decision_requests"
    project_id: Mapped[uuid.UUID] = project_fk()
    kind: Mapped[str] = string(20, nullable=False)  # design|change_order|selection|general
    title: Mapped[str] = string(200, nullable=False)
    description: Mapped[str | None] = text()
    due_date: Mapped[date | None] = mapped_column(Date)
    design_version_id: Mapped[uuid.UUID | None] = fk("design_versions.id", index=False)
    change_order_id: Mapped[uuid.UUID | None] = fk("change_orders.id", index=False)
    status: Mapped[str] = status_col("pending")  # pending|approved|changes_requested|declined|withdrawn
    response_note: Mapped[str | None] = text()
    responded_at: Mapped[datetime | None] = ts()
    grant_id: Mapped[uuid.UUID | None] = fk("access_grants.id", index=False)
    created_by: Mapped[uuid.UUID | None] = user_fk()


class ShareLog(Entity, Base):
    """Manual share actions. Records intent only; delivery is never claimed."""

    __tablename__ = "share_logs"
    project_id: Mapped[uuid.UUID | None] = fk("projects.id")
    user_id: Mapped[uuid.UUID] = fk("users.id", nullable=False)
    channel: Mapped[str] = string(20, nullable=False)  # whatsapp_manual|copy_text|dial
    purpose: Mapped[str] = string(60, nullable=False)
    text_preview: Mapped[str | None] = text()


# ---------------------------------------------------------------- quality, handover, warranty


class Inspection(Entity, Base):
    __tablename__ = "inspections"
    project_id: Mapped[uuid.UUID] = project_fk()
    title: Mapped[str] = string(200, nullable=False)
    kind: Mapped[str] = string(30, nullable=False, default="quality")
    status: Mapped[str] = status_col("open")  # open|completed
    inspector_id: Mapped[uuid.UUID | None] = user_fk()
    inspected_on: Mapped[date | None] = mapped_column(Date)
    notes: Mapped[str | None] = text()


class InspectionItem(Entity, Base):
    __tablename__ = "inspection_items"
    inspection_id: Mapped[uuid.UUID] = fk("inspections.id", nullable=False, ondelete="CASCADE")
    label: Mapped[str] = string(200, nullable=False)
    result: Mapped[str] = string(10, nullable=False, default="pending")  # pending|pass|fail|na
    note: Mapped[str | None] = text()


class Snag(Entity, Base):
    __tablename__ = "snags"
    project_id: Mapped[uuid.UUID] = project_fk()
    inspection_id: Mapped[uuid.UUID | None] = fk("inspections.id")
    room_id: Mapped[uuid.UUID | None] = fk("rooms.id", index=False)
    trade: Mapped[str | None] = string(60)
    defect_type: Mapped[str] = string(80, nullable=False)
    description: Mapped[str] = req_text()
    priority: Mapped[str] = string(10, nullable=False, default="normal")
    mandatory: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    status: Mapped[str] = status_col("open")
    assignee_id: Mapped[uuid.UUID | None] = user_fk()
    due_date: Mapped[date | None] = mapped_column(Date)
    evidence_media_ids: Mapped[list] = mapped_column(JSONType, default=list, nullable=False)
    correction_note: Mapped[str | None] = text()
    corrected_by: Mapped[uuid.UUID | None] = user_fk()
    verified_by: Mapped[uuid.UUID | None] = user_fk()
    created_by: Mapped[uuid.UUID | None] = user_fk()
    __table_args__ = (
        Index("ix_snags_assignee_id", "assignee_id"),
    )


class HandoverChecklist(Entity, Base):
    __tablename__ = "handover_checklists"
    project_id: Mapped[uuid.UUID] = fk("projects.id", nullable=False, index=True)
    status: Mapped[str] = status_col("open")  # open|finalized
    finalized_by: Mapped[uuid.UUID | None] = user_fk()
    finalized_at: Mapped[datetime | None] = ts()
    package_media_id: Mapped[uuid.UUID | None] = fk("media_assets.id", index=False)
    __table_args__ = (UniqueConstraint("project_id"),)


class HandoverItem(Entity, Base):
    __tablename__ = "handover_items"
    checklist_id: Mapped[uuid.UUID] = fk("handover_checklists.id", nullable=False, ondelete="CASCADE")
    key: Mapped[str] = string(60, nullable=False)
    label: Mapped[str] = string(200, nullable=False)
    mandatory: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    done: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    done_by: Mapped[uuid.UUID | None] = user_fk()
    done_at: Mapped[datetime | None] = ts()
    note: Mapped[str | None] = text()
    waived: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    waiver_reason: Mapped[str | None] = text()
    waived_by: Mapped[uuid.UUID | None] = user_fk()
    sort: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    __table_args__ = (
        UniqueConstraint("checklist_id", "key"),
        CheckConstraint("NOT waived OR waiver_reason IS NOT NULL", name="waiver_reason"),
    )


class AcceptanceRecord(Entity, Base):
    __tablename__ = "acceptance_records"
    project_id: Mapped[uuid.UUID] = project_fk()
    kind: Mapped[str] = string(20, nullable=False)  # handover|design|change_order
    reference_id: Mapped[uuid.UUID | None] = mapped_column(nullable=True)
    grant_id: Mapped[uuid.UUID | None] = fk("access_grants.id", index=False)
    recorded_by: Mapped[uuid.UUID | None] = user_fk()
    evidence_media_id: Mapped[uuid.UUID | None] = fk("media_assets.id", index=False)
    note: Mapped[str | None] = text()
    confirmation_text: Mapped[str | None] = text()


class WarrantyItem(Entity, Base):
    __tablename__ = "warranty_items"
    project_id: Mapped[uuid.UUID] = project_fk()
    title: Mapped[str] = string(200, nullable=False)
    coverage: Mapped[str | None] = text()
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date] = mapped_column(Date, nullable=False)
    care_instructions: Mapped[str | None] = text()
    created_by: Mapped[uuid.UUID | None] = user_fk()
    __table_args__ = (CheckConstraint("end_date >= start_date", name="dates"),)


class ServiceTicket(Entity, Base):
    __tablename__ = "service_tickets"
    project_id: Mapped[uuid.UUID] = project_fk()
    warranty_item_id: Mapped[uuid.UUID | None] = fk("warranty_items.id")
    number: Mapped[str] = string(40, nullable=False, unique=True)
    title: Mapped[str] = string(200, nullable=False)
    description: Mapped[str | None] = text()
    status: Mapped[str] = status_col("open")
    assignee_id: Mapped[uuid.UUID | None] = user_fk()
    scheduled_for: Mapped[datetime | None] = ts()
    resolution: Mapped[str | None] = text()
    chargeable: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    charge_amount: Mapped[Decimal | None] = mapped_column(MONEY)
    charge_approved_by: Mapped[uuid.UUID | None] = user_fk()
    raised_by_user: Mapped[uuid.UUID | None] = user_fk()
    raised_by_grant: Mapped[uuid.UUID | None] = fk("access_grants.id", index=False)
    verified_by: Mapped[uuid.UUID | None] = user_fk()
    __table_args__ = (
        Index("ix_service_tickets_assignee_id", "assignee_id"),
    )
