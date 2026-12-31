from sqlalchemy import Float, Index

from hyd.db import Base, Entity
from hyd.models._types import (
    MONEY,
    QTY,
    Decimal,
    Mapped,
    SiteLocated,
    datetime,
    fk,
    mapped_column,
    req_text,
    status_col,
    string,
    text,
    trgm,
    ts,
    user_fk,
    uuid,
)


class Client(Entity, Base):
    __tablename__ = "clients"
    name: Mapped[str] = string(200, nullable=False)
    phone: Mapped[str | None] = string(30)
    alt_phone: Mapped[str | None] = string(30)
    email: Mapped[str | None] = string(254)
    gstin: Mapped[str | None] = string(20)
    billing_address: Mapped[str | None] = text()
    preferred_language: Mapped[str | None] = string(5)
    notes: Mapped[str | None] = text()
    created_by: Mapped[uuid.UUID | None] = user_fk()
    __table_args__ = (
        trgm("ix_clients_name_trgm", "name"),
        trgm("ix_clients_phone_trgm", "phone"),
        trgm("ix_clients_email_trgm", "email"),
    )


class Property(Entity, Base):
    __tablename__ = "properties"
    client_id: Mapped[uuid.UUID] = fk("clients.id", nullable=False)
    label: Mapped[str] = string(200, nullable=False)
    property_type: Mapped[str | None] = string(40)
    address: Mapped[str | None] = text()
    floor_area: Mapped[Decimal | None] = mapped_column(QTY)
    floor_area_unit: Mapped[str] = string(10, nullable=False, default="sq_ft")
    floors: Mapped[int | None] = mapped_column(nullable=True)
    notes: Mapped[str | None] = text()


class Enquiry(SiteLocated, Entity, Base):
    __tablename__ = "enquiries"
    client_id: Mapped[uuid.UUID] = fk("clients.id", nullable=False)
    property_id: Mapped[uuid.UUID | None] = fk("properties.id")
    source: Mapped[str | None] = string(60)
    status: Mapped[str] = status_col("new")
    owner_user_id: Mapped[uuid.UUID | None] = user_fk(index=True)
    budget_min: Mapped[Decimal | None] = mapped_column(MONEY)
    budget_max: Mapped[Decimal | None] = mapped_column(MONEY)
    requirements: Mapped[str | None] = text()
    preferences: Mapped[str | None] = text()
    next_followup_at: Mapped[datetime | None] = ts()
    closed_reason: Mapped[str | None] = text()
    converted_project_id: Mapped[uuid.UUID | None] = fk("projects.id")
    __table_args__ = (
        Index("ix_enquiries_created_at", "created_at"),
        Index("ix_enquiries_next_followup_at", "next_followup_at"),
        trgm("ix_enquiries_requirements_trgm", "requirements"),
    )


class CommunicationLog(Entity, Base):
    """Follow-ups, manual call notes and other contact history. No recordings, no automated calls."""

    __tablename__ = "communication_logs"
    enquiry_id: Mapped[uuid.UUID | None] = fk("enquiries.id")
    project_id: Mapped[uuid.UUID | None] = fk("projects.id")
    client_id: Mapped[uuid.UUID | None] = fk("clients.id")
    channel: Mapped[str] = string(20, nullable=False)  # call, meeting, whatsapp_manual, email, note
    direction: Mapped[str | None] = string(10)
    summary: Mapped[str] = req_text()
    outcome: Mapped[str | None] = string(120)
    next_followup_at: Mapped[datetime | None] = ts()
    actor_id: Mapped[uuid.UUID | None] = user_fk()


class SiteVisit(Entity, Base):
    __tablename__ = "site_visits"
    enquiry_id: Mapped[uuid.UUID | None] = fk("enquiries.id")
    project_id: Mapped[uuid.UUID | None] = fk("projects.id")
    scheduled_at: Mapped[datetime] = ts(nullable=False)
    assigned_user_id: Mapped[uuid.UUID | None] = user_fk(index=True)
    priority: Mapped[str] = string(10, nullable=False, default="normal", server_default="normal")  # normal|high|urgent
    address: Mapped[str | None] = text()
    status: Mapped[str] = status_col("scheduled")
    notes: Mapped[str | None] = text()
    started_at: Mapped[datetime | None] = ts()
    # Read once when the visitor taps Start, as for attendance. Missing when the phone did not share it.
    start_latitude: Mapped[float | None] = mapped_column(Float)
    start_longitude: Mapped[float | None] = mapped_column(Float)
    start_accuracy_m: Mapped[float | None] = mapped_column(Float)
    client_decision: Mapped[str | None] = string(10)  # accepted|declined, asked on site before measuring
    client_decision_at: Mapped[datetime | None] = ts()
    submitted_at: Mapped[datetime | None] = ts()
    reviewed_by: Mapped[uuid.UUID | None] = user_fk()
    reviewed_at: Mapped[datetime | None] = ts()
    review_note: Mapped[str | None] = text()  # why the approver sent the visit back
    closed_at: Mapped[datetime | None] = ts()
    outcome: Mapped[str | None] = text()  # visit summary, or the reason it was declined or cancelled
    created_by: Mapped[uuid.UUID | None] = user_fk()
    __table_args__ = (
        Index("ix_site_visits_scheduled_at", "scheduled_at"),
    )


class SiteVisitMeasurement(Entity, Base):
    """Quick room sizes taken before there is a project. The detailed, priced survey lives on the project."""

    __tablename__ = "site_visit_measurements"
    visit_id: Mapped[uuid.UUID] = fk("site_visits.id", nullable=False, ondelete="CASCADE")
    room_name: Mapped[str] = string(120, nullable=False)
    room_type: Mapped[str] = string(30, nullable=False, default="other")
    unit: Mapped[str] = string(5, nullable=False, default="ft", server_default="ft")  # as entered; sizes are kept in feet
    length_ft: Mapped[Decimal] = mapped_column(QTY, nullable=False)
    length_in: Mapped[Decimal] = mapped_column(QTY, nullable=False, default=Decimal(0))
    width_ft: Mapped[Decimal] = mapped_column(QTY, nullable=False)
    width_in: Mapped[Decimal] = mapped_column(QTY, nullable=False, default=Decimal(0))
    height_ft: Mapped[Decimal | None] = mapped_column(QTY)
    height_in: Mapped[Decimal | None] = mapped_column(QTY)
    area_sqft: Mapped[Decimal] = mapped_column(QTY, nullable=False)
    notes: Mapped[str | None] = text()
    created_by: Mapped[uuid.UUID | None] = user_fk()
