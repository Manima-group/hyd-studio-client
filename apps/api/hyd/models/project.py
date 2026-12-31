from datetime import date

from sqlalchemy import Boolean, CheckConstraint, Date, Index, Integer, Numeric, UniqueConstraint

from hyd.db import Base, Entity
from hyd.models._types import (
    MONEY,
    Decimal,
    JSONType,
    Mapped,
    SiteLocated,
    datetime,
    fk,
    mapped_column,
    project_fk,
    req_text,
    status_col,
    string,
    text,
    trgm,
    ts,
    user_fk,
    uuid,
)


class Project(SiteLocated, Entity, Base):
    __tablename__ = "projects"
    code: Mapped[str] = string(30, nullable=False, unique=True)
    title: Mapped[str] = string(200, nullable=False)
    client_id: Mapped[uuid.UUID] = fk("clients.id", nullable=False)
    property_id: Mapped[uuid.UUID | None] = fk("properties.id")
    enquiry_id: Mapped[uuid.UUID | None] = fk("enquiries.id")
    status: Mapped[str] = status_col("planned")
    manager_user_id: Mapped[uuid.UUID | None] = user_fk(index=True)
    start_date: Mapped[date | None] = mapped_column(Date)
    target_handover: Mapped[date | None] = mapped_column(Date)
    revised_handover: Mapped[date | None] = mapped_column(Date)
    accepted_quotation_version_id: Mapped[uuid.UUID | None] = fk("quotation_versions.id", index=False)
    contract_value: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"), nullable=False)
    contract_net: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"), nullable=False)
    contract_tax: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"), nullable=False)
    published_progress: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=Decimal("0"), nullable=False)
    published_progress_at: Mapped[datetime | None] = ts()
    manager_contact_phone: Mapped[str | None] = string(30)
    notes: Mapped[str | None] = text()
    closed_reason: Mapped[str | None] = text()
    __table_args__ = (
        Index("ix_projects_created_at", "created_at"),
        trgm("ix_projects_title_trgm", "title"),
        trgm("ix_projects_code_trgm", "code"),
    )


class Room(Entity, Base):
    __tablename__ = "rooms"
    project_id: Mapped[uuid.UUID] = project_fk()
    floor: Mapped[str | None] = string(40)
    name: Mapped[str] = string(120, nullable=False)
    room_type: Mapped[str] = string(30, nullable=False, default="other")
    notes: Mapped[str | None] = text()
    sort: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class ProjectTemplate(Entity, Base):
    __tablename__ = "project_templates"
    name: Mapped[str] = string(120, nullable=False, unique=True)
    stages: Mapped[list] = mapped_column(JSONType, nullable=False)  # [{name, weight, tasks:[{title, weight}]}]
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class Stage(Entity, Base):
    __tablename__ = "stages"
    project_id: Mapped[uuid.UUID] = project_fk()
    name: Mapped[str] = string(120, nullable=False)
    weight: Mapped[Decimal] = mapped_column(Numeric(7, 2), nullable=False, default=Decimal("1"))
    sort: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    milestone_review: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    milestone_status: Mapped[str] = string(20, nullable=False, default="open")  # open|reviewed
    milestone_reviewed_by: Mapped[uuid.UUID | None] = user_fk()
    __table_args__ = (CheckConstraint("weight >= 0", name="weight_nonneg"),)


class Task(Entity, Base):
    __tablename__ = "tasks"
    project_id: Mapped[uuid.UUID] = project_fk()
    stage_id: Mapped[uuid.UUID] = fk("stages.id", nullable=False)
    room_id: Mapped[uuid.UUID | None] = fk("rooms.id")
    title: Mapped[str] = string(200, nullable=False)
    description: Mapped[str | None] = text()
    assignee_id: Mapped[uuid.UUID | None] = user_fk(index=True)
    priority: Mapped[str] = string(10, nullable=False, default="normal")
    weight: Mapped[Decimal] = mapped_column(Numeric(7, 2), nullable=False, default=Decimal("1"))
    status: Mapped[str] = status_col("assigned")
    planned_start: Mapped[date | None] = mapped_column(Date)
    planned_due: Mapped[date | None] = mapped_column(Date)
    revised_due: Mapped[date | None] = mapped_column(Date)
    revision_reason: Mapped[str | None] = text()
    actual_start: Mapped[datetime | None] = ts()
    actual_end: Mapped[datetime | None] = ts()
    evidence_required: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    blocker_note: Mapped[str | None] = text()
    planned_workers: Mapped[int | None] = mapped_column(Integer)
    trade: Mapped[str | None] = string(60)
    __table_args__ = (CheckConstraint("weight > 0", name="weight_pos"),)


class TaskDependency(Entity, Base):
    __tablename__ = "task_dependencies"
    task_id: Mapped[uuid.UUID] = fk("tasks.id", nullable=False, ondelete="CASCADE")
    predecessor_id: Mapped[uuid.UUID] = fk("tasks.id", nullable=False, ondelete="CASCADE")
    __table_args__ = (
        UniqueConstraint("task_id", "predecessor_id"),
        CheckConstraint("task_id <> predecessor_id", name="no_self"),
    )


class WorkUpdate(Entity, Base):
    __tablename__ = "work_updates"
    project_id: Mapped[uuid.UUID] = project_fk()
    task_id: Mapped[uuid.UUID] = fk("tasks.id", nullable=False)
    submitted_by: Mapped[uuid.UUID] = fk("users.id", nullable=False)
    on_behalf_of: Mapped[uuid.UUID | None] = user_fk()
    reported_status: Mapped[str] = string(20, nullable=False)
    note: Mapped[str | None] = text()
    media_ids: Mapped[list] = mapped_column(JSONType, default=list, nullable=False)
    decision: Mapped[str] = status_col("pending")  # pending|verified|returned|noted
    reviewed_by: Mapped[uuid.UUID | None] = user_fk()
    reviewed_at: Mapped[datetime | None] = ts()
    review_reason: Mapped[str | None] = text()


class TaskEvent(Entity, Base):
    """History of status/date changes (reopen, revised dates) for traceability."""

    __tablename__ = "task_events"
    task_id: Mapped[uuid.UUID] = fk("tasks.id", nullable=False)
    actor_id: Mapped[uuid.UUID | None] = user_fk()
    from_status: Mapped[str | None] = string(20)
    to_status: Mapped[str | None] = string(20)
    reason: Mapped[str | None] = text()


class DailyReport(Entity, Base):
    __tablename__ = "daily_reports"
    project_id: Mapped[uuid.UUID] = project_fk()
    report_date: Mapped[date] = mapped_column(Date, nullable=False)
    author_id: Mapped[uuid.UUID] = fk("users.id", nullable=False)
    summary: Mapped[str] = req_text()
    blockers: Mapped[str | None] = text()
    tomorrow_plan: Mapped[str | None] = text()
    auto_facts: Mapped[dict] = mapped_column(JSONType, default=dict, nullable=False)
    status: Mapped[str] = status_col("submitted")  # submitted|approved|returned
    reviewed_by: Mapped[uuid.UUID | None] = user_fk()
    review_note: Mapped[str | None] = text()
    client_summary: Mapped[str | None] = text()
    published_at: Mapped[datetime | None] = ts()
    __table_args__ = (UniqueConstraint("project_id", "report_date", "author_id"),)


class Baseline(Entity, Base):
    """Contract value / budget / schedule baselines; change orders create a new baseline."""

    __tablename__ = "baselines"
    project_id: Mapped[uuid.UUID] = project_fk()
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    reason: Mapped[str] = req_text()
    contract_value: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    budget_total: Mapped[Decimal | None] = mapped_column(MONEY)
    target_handover: Mapped[date | None] = mapped_column(Date)
    source_type: Mapped[str] = string(30, nullable=False)
    source_id: Mapped[uuid.UUID | None] = mapped_column(nullable=True)
    created_by: Mapped[uuid.UUID | None] = user_fk()
    __table_args__ = (UniqueConstraint("project_id", "version"),)
