from hyd.db import Base, Entity
from hyd.models._types import (
    MONEY,
    QTY,
    Decimal,
    Mapped,
    datetime,
    fk,
    mapped_column,
    req_text,
    status_col,
    string,
    text,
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


class Enquiry(Entity, Base):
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
    status: Mapped[str] = status_col("scheduled")
    notes: Mapped[str | None] = text()
    outcome: Mapped[str | None] = text()
