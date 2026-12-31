"""Attendance, procurement/stock, expenses, invoices, payments."""

from datetime import date, time

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    Float,
    Index,
    Integer,
    Numeric,
    Time,
    UniqueConstraint,
)
from sqlalchemy import text as sql_text
from sqlalchemy.ext.hybrid import hybrid_property

from hyd.db import Base, Entity
from hyd.models._types import (
    MONEY,
    QTY,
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

# ---------------------------------------------------------------- attendance


class SiteGeofence(Entity, Base):
    __tablename__ = "site_geofences"
    project_id: Mapped[uuid.UUID] = project_fk()
    label: Mapped[str] = string(120, nullable=False)
    latitude: Mapped[float] = mapped_column(Float, nullable=False)
    longitude: Mapped[float] = mapped_column(Float, nullable=False)
    radius_m: Mapped[float] = mapped_column(Float, nullable=False)
    max_accuracy_m: Mapped[float] = mapped_column(Float, nullable=False)
    max_age_seconds: Mapped[int] = mapped_column(Integer, nullable=False)
    window_start: Mapped[time | None] = mapped_column(Time)
    window_end: Mapped[time | None] = mapped_column(Time)
    active_from: Mapped[date | None] = mapped_column(Date)
    active_to: Mapped[date | None] = mapped_column(Date)
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    configured_by: Mapped[uuid.UUID | None] = user_fk()
    __table_args__ = (
        CheckConstraint("radius_m > 0", name="radius"),
        CheckConstraint("latitude between -90 and 90 and longitude between -180 and 180", name="coord"),
    )


class AttendanceSession(Entity, Base):
    __tablename__ = "attendance_sessions"
    project_id: Mapped[uuid.UUID] = project_fk()
    user_id: Mapped[uuid.UUID] = fk("users.id", nullable=False)
    status: Mapped[str] = status_col("open")  # open|closed
    review_status: Mapped[str] = string(20, nullable=False, default="accepted")  # accepted|exception|adjusted|rejected
    started_at: Mapped[datetime] = ts(nullable=False)
    ended_at: Mapped[datetime | None] = ts()
    adjusted_start: Mapped[datetime | None] = ts()
    adjusted_end: Mapped[datetime | None] = ts()
    __table_args__ = (
        Index("ix_attendance_sessions_user_started", "user_id", "started_at"),
        Index("ix_attendance_sessions_project_started", "project_id", "started_at"),
        Index("uq_one_open_session_per_user", "user_id", unique=True, postgresql_where=sql_text("status = 'open'")),
    )


class AttendanceEvent(Entity, Base):
    __tablename__ = "attendance_events"
    project_id: Mapped[uuid.UUID] = project_fk()
    user_id: Mapped[uuid.UUID] = fk("users.id", nullable=False)
    session_id: Mapped[uuid.UUID | None] = fk("attendance_sessions.id")
    geofence_id: Mapped[uuid.UUID | None] = fk("site_geofences.id", index=False)
    kind: Mapped[str] = string(10, nullable=False)  # check_in|check_out
    latitude: Mapped[float | None] = mapped_column(Float)
    longitude: Mapped[float | None] = mapped_column(Float)
    accuracy_m: Mapped[float | None] = mapped_column(Float)
    permission: Mapped[str] = string(15, nullable=False)
    captured_at: Mapped[datetime | None] = ts()
    received_at: Mapped[datetime] = ts(nullable=False)
    offline: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    distance_m: Mapped[float | None] = mapped_column(Float)
    passed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    reasons: Mapped[list] = mapped_column(JSONType, default=list, nullable=False)
    idempotency_key: Mapped[str] = string(80, nullable=False)
    __table_args__ = (UniqueConstraint("user_id", "idempotency_key"),)


class AttendanceException(Entity, Base):
    __tablename__ = "attendance_exceptions"
    project_id: Mapped[uuid.UUID] = project_fk()
    user_id: Mapped[uuid.UUID] = fk("users.id", nullable=False)
    session_id: Mapped[uuid.UUID | None] = fk("attendance_sessions.id")
    event_id: Mapped[uuid.UUID | None] = fk("attendance_events.id")
    kind: Mapped[str] = string(20, nullable=False)  # policy|correction_request|manual
    reasons: Mapped[list] = mapped_column(JSONType, default=list, nullable=False)
    note: Mapped[str | None] = text()
    requested_start: Mapped[datetime | None] = ts()
    requested_end: Mapped[datetime | None] = ts()
    evidence_media_id: Mapped[uuid.UUID | None] = fk("media_assets.id", index=False)
    status: Mapped[str] = status_col("open")
    reviewed_by: Mapped[uuid.UUID | None] = user_fk()
    reviewed_at: Mapped[datetime | None] = ts()
    review_note: Mapped[str | None] = text()


# ---------------------------------------------------------------- procurement & stock


class Vendor(Entity, Base):
    __tablename__ = "vendors"
    name: Mapped[str] = string(200, nullable=False)
    normalized_name: Mapped[str] = string(200, nullable=False, index=True)
    gstin: Mapped[str | None] = string(20)
    contact_name: Mapped[str | None] = string(120)
    phone: Mapped[str | None] = string(30)
    email: Mapped[str | None] = string(254)
    address: Mapped[str | None] = text()
    categories: Mapped[list] = mapped_column(JSONType, default=list, nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class Material(Entity, Base):
    __tablename__ = "materials"
    name: Mapped[str] = string(200, nullable=False)
    category: Mapped[str | None] = string(60)
    unit: Mapped[str] = string(15, nullable=False)
    specification: Mapped[str | None] = text()
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class VendorRate(Entity, Base):
    __tablename__ = "vendor_rates"
    vendor_id: Mapped[uuid.UUID] = fk("vendors.id", nullable=False)
    material_id: Mapped[uuid.UUID] = fk("materials.id", nullable=False)
    rate: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    valid_from: Mapped[date] = mapped_column(Date, nullable=False)
    valid_to: Mapped[date | None] = mapped_column(Date)
    approved: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class MaterialRequest(Entity, Base):
    __tablename__ = "material_requests"
    project_id: Mapped[uuid.UUID] = project_fk()
    number: Mapped[str] = string(40, nullable=False, unique=True)
    room_id: Mapped[uuid.UUID | None] = fk("rooms.id", index=False)
    task_id: Mapped[uuid.UUID | None] = fk("tasks.id", index=False)
    status: Mapped[str] = status_col("requested")
    urgency: Mapped[str] = string(10, nullable=False, default="normal")
    need_by: Mapped[date | None] = mapped_column(Date)
    reason: Mapped[str | None] = text()
    estimated_value: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"), nullable=False)
    requested_by: Mapped[uuid.UUID] = fk("users.id", nullable=False)
    validated_by: Mapped[uuid.UUID | None] = user_fk()
    approved_by: Mapped[uuid.UUID | None] = user_fk()
    decision_note: Mapped[str | None] = text()


class MaterialRequestLine(Entity, Base):
    __tablename__ = "material_request_lines"
    request_id: Mapped[uuid.UUID] = fk("material_requests.id", nullable=False, ondelete="CASCADE")
    material_id: Mapped[uuid.UUID | None] = fk("materials.id", index=False)
    description: Mapped[str] = string(200, nullable=False)
    quantity: Mapped[Decimal] = mapped_column(QTY, nullable=False)
    unit: Mapped[str] = string(15, nullable=False)
    approved_quantity: Mapped[Decimal | None] = mapped_column(QTY)
    __table_args__ = (CheckConstraint("quantity > 0", name="qty_pos"),)


class PurchaseOrder(Entity, Base):
    __tablename__ = "purchase_orders"
    project_id: Mapped[uuid.UUID] = project_fk()
    vendor_id: Mapped[uuid.UUID] = fk("vendors.id", nullable=False)
    request_id: Mapped[uuid.UUID | None] = fk("material_requests.id")
    number: Mapped[str] = string(40, nullable=False, unique=True)
    status: Mapped[str] = status_col("draft")
    expected_delivery: Mapped[date | None] = mapped_column(Date)
    notes: Mapped[str | None] = text()
    total: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"), nullable=False)
    created_by: Mapped[uuid.UUID | None] = user_fk()
    approved_by: Mapped[uuid.UUID | None] = user_fk()


class PurchaseOrderLine(Entity, Base):
    __tablename__ = "purchase_order_lines"
    po_id: Mapped[uuid.UUID] = fk("purchase_orders.id", nullable=False, ondelete="CASCADE")
    material_id: Mapped[uuid.UUID] = fk("materials.id", nullable=False)
    description: Mapped[str | None] = string(200)
    quantity: Mapped[Decimal] = mapped_column(QTY, nullable=False)
    unit: Mapped[str] = string(15, nullable=False)
    rate: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    received_quantity: Mapped[Decimal] = mapped_column(QTY, default=Decimal("0"), nullable=False)
    damaged_quantity: Mapped[Decimal] = mapped_column(QTY, default=Decimal("0"), nullable=False)
    returned_quantity: Mapped[Decimal] = mapped_column(QTY, default=Decimal("0"), nullable=False)
    __table_args__ = (
        CheckConstraint("quantity > 0", name="qty_pos"),
        CheckConstraint("received_quantity >= 0 AND damaged_quantity >= 0 AND returned_quantity >= 0", name="nn"),
        CheckConstraint("returned_quantity <= received_quantity", name="ret_le_recv"),
    )


class Delivery(Entity, Base):
    __tablename__ = "deliveries"
    po_id: Mapped[uuid.UUID] = fk("purchase_orders.id", nullable=False)
    project_id: Mapped[uuid.UUID] = project_fk()
    received_on: Mapped[date] = mapped_column(Date, nullable=False)
    received_by: Mapped[uuid.UUID] = fk("users.id", nullable=False)
    vendor_invoice_ref: Mapped[str | None] = string(80)
    notes: Mapped[str | None] = text()
    media_ids: Mapped[list] = mapped_column(JSONType, default=list, nullable=False)


class DeliveryLine(Entity, Base):
    __tablename__ = "delivery_lines"
    delivery_id: Mapped[uuid.UUID] = fk("deliveries.id", nullable=False, ondelete="CASCADE")
    po_line_id: Mapped[uuid.UUID] = fk("purchase_order_lines.id", nullable=False)
    received: Mapped[Decimal] = mapped_column(QTY, nullable=False, default=Decimal("0"))
    damaged: Mapped[Decimal] = mapped_column(QTY, nullable=False, default=Decimal("0"))
    shortage_note: Mapped[str | None] = text()
    __table_args__ = (CheckConstraint("received >= 0 AND damaged >= 0 AND damaged <= received", name="qty"),)


class StockMovement(Entity, Base):
    """Signed ledger per project/material. Balance never negative except documented adjustments."""

    __tablename__ = "stock_movements"
    project_id: Mapped[uuid.UUID] = project_fk()
    material_id: Mapped[uuid.UUID] = fk("materials.id", nullable=False)
    kind: Mapped[str] = string(20, nullable=False)
    quantity: Mapped[Decimal] = mapped_column(QTY, nullable=False)  # signed
    reference_type: Mapped[str | None] = string(30)
    reference_id: Mapped[uuid.UUID | None] = mapped_column(nullable=True)
    reason: Mapped[str | None] = text()
    actor_id: Mapped[uuid.UUID] = fk("users.id", nullable=False)
    approved_by: Mapped[uuid.UUID | None] = user_fk()
    __table_args__ = (
        CheckConstraint(
            "kind in ('received','consumed','transferred_in','transferred_out','returned','damaged','adjusted')",
            name="kind",
        ),
        CheckConstraint("quantity <> 0", name="nonzero"),
    )


# ---------------------------------------------------------------- expenses


class ExpenseBill(Entity, Base):
    __tablename__ = "expense_bills"
    project_id: Mapped[uuid.UUID] = project_fk()
    vendor_id: Mapped[uuid.UUID | None] = fk("vendors.id")
    vendor_name: Mapped[str | None] = string(200)
    bill_number: Mapped[str | None] = string(80)
    bill_date: Mapped[date | None] = mapped_column(Date)
    subtotal: Mapped[Decimal | None] = mapped_column(MONEY)
    tax_amount: Mapped[Decimal | None] = mapped_column(MONEY)
    amount: Mapped[Decimal | None] = mapped_column(MONEY)
    category: Mapped[str | None] = string(60)
    room_id: Mapped[uuid.UUID | None] = fk("rooms.id", index=False)
    po_id: Mapped[uuid.UUID | None] = fk("purchase_orders.id", index=False)
    notes: Mapped[str | None] = text()
    status: Mapped[str] = status_col("draft")
    original_media_id: Mapped[uuid.UUID | None] = fk("media_assets.id", index=False)
    content_sha256: Mapped[str | None] = string(64, index=True)
    dedupe_key: Mapped[str | None] = string(200, index=True)
    duplicate_flags: Mapped[list] = mapped_column(JSONType, default=list, nullable=False)
    submitted_by: Mapped[uuid.UUID | None] = user_fk(index=True)
    project_verified_by: Mapped[uuid.UUID | None] = user_fk()
    accounts_reviewed_by: Mapped[uuid.UUID | None] = user_fk()
    approved_by: Mapped[uuid.UUID | None] = user_fk()
    approved_at: Mapped[datetime | None] = ts()
    return_reason: Mapped[str | None] = text()
    paid_amount: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"), nullable=False)
    reversal_reason: Mapped[str | None] = text()
    reversed_by: Mapped[uuid.UUID | None] = user_fk()
    __table_args__ = (
        CheckConstraint("amount IS NULL OR amount > 0", name="amount_pos"),
        Index("ix_expense_bills_created_at", "created_at"),
        Index("ix_expense_bills_po_id", "po_id"),
    )


class BillExtractionJob(Entity, Base):
    __tablename__ = "bill_extraction_jobs"
    bill_id: Mapped[uuid.UUID] = fk("expense_bills.id", nullable=False)
    media_id: Mapped[uuid.UUID] = fk("media_assets.id", nullable=False)
    status: Mapped[str] = status_col("queued")  # queued|running|done|failed
    engine: Mapped[str | None] = string(40)
    fields: Mapped[dict] = mapped_column(JSONType, default=dict, nullable=False)
    raw_text_chars: Mapped[int | None] = mapped_column(Integer)
    error: Mapped[str | None] = text()
    attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    requested_by: Mapped[uuid.UUID | None] = user_fk()


class VendorPayment(Entity, Base):
    __tablename__ = "vendor_payments"
    project_id: Mapped[uuid.UUID] = project_fk()
    vendor_id: Mapped[uuid.UUID | None] = fk("vendors.id")
    bill_id: Mapped[uuid.UUID | None] = fk("expense_bills.id")
    amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    method: Mapped[str] = string(20, nullable=False)
    reference: Mapped[str | None] = string(120)
    paid_on: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[str] = status_col("recorded")  # recorded|reversed
    recorded_by: Mapped[uuid.UUID] = fk("users.id", nullable=False)
    reversal_reason: Mapped[str | None] = text()
    __table_args__ = (CheckConstraint("amount > 0", name="amount_pos"),)


# ---------------------------------------------------------------- invoices & client payments


class Invoice(Entity, Base):
    __tablename__ = "invoices"
    project_id: Mapped[uuid.UUID] = project_fk()
    quotation_version_id: Mapped[uuid.UUID] = fk("quotation_versions.id", nullable=False)
    change_order_id: Mapped[uuid.UUID | None] = fk("change_orders.id", index=False)
    milestone_id: Mapped[uuid.UUID | None] = fk("payment_milestones.id", index=False)
    number: Mapped[str | None] = string(40, unique=True)  # assigned at issue
    kind: Mapped[str] = string(15, nullable=False)  # advance|milestone|progress|partial|final
    label: Mapped[str] = string(200, nullable=False)
    status: Mapped[str] = status_col("draft")
    invoice_date: Mapped[date | None] = mapped_column(Date)
    due_date: Mapped[date | None] = mapped_column(Date)
    percent: Mapped[Decimal | None] = mapped_column(Numeric(7, 3))
    net: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    tax: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    total: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    paid: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"), nullable=False)
    credited: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"), nullable=False)  # by issued credit notes
    # An automatic draft follows the quotation (services/invoicing.py). ``part`` is its place in the payment split, which
    # it takes as ``percent`` or as ``fixed_amount``; ``own_fields`` are those a person set, which no longer follow.
    auto: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    part: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    fixed_amount: Mapped[Decimal | None] = mapped_column(MONEY)
    own_fields: Mapped[list] = mapped_column(JSONType, default=list, nullable=False)
    seller: Mapped[dict] = mapped_column(JSONType, default=dict, nullable=False)
    buyer: Mapped[dict] = mapped_column(JSONType, default=dict, nullable=False)
    tax_snapshot: Mapped[list] = mapped_column(JSONType, default=list, nullable=False)
    terms_list: Mapped[list] = mapped_column(JSONType, default=list, nullable=False)  # ticked terms: [{id, title, body}]
    notes: Mapped[str | None] = text()
    payment_instructions: Mapped[str | None] = text()
    locale: Mapped[str] = string(5, nullable=False, default="en")
    document_media_id: Mapped[uuid.UUID | None] = fk("media_assets.id", index=False)
    document_sha256: Mapped[str | None] = string(64)
    prepared_by: Mapped[uuid.UUID | None] = user_fk()
    issued_by: Mapped[uuid.UUID | None] = user_fk()
    issued_at: Mapped[datetime | None] = ts()
    cancelled_by: Mapped[uuid.UUID | None] = user_fk()
    cancel_reason: Mapped[str | None] = text()
    __table_args__ = (
        Index("ix_invoices_created_at", "created_at"),
        CheckConstraint("net >= 0 AND tax >= 0 AND total = net + tax", name="amounts"),
        CheckConstraint("paid >= 0 AND credited >= 0 AND paid + credited <= total", name="paid"),
    )

    @hybrid_property
    def payable(self):
        """What the client owes on it in all: the total less what was credited."""
        return self.total - self.credited


class InvoiceLine(Entity, Base):
    __tablename__ = "invoice_lines"
    invoice_id: Mapped[uuid.UUID] = fk("invoices.id", nullable=False, ondelete="CASCADE")
    description: Mapped[str] = req_text()
    net: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    tax_rate: Mapped[Decimal] = mapped_column(Numeric(7, 4), nullable=False, default=Decimal("0"))
    tax: Mapped[Decimal] = mapped_column(MONEY, nullable=False)


class CreditNote(Entity, Base):
    """Takes back part of an invoice the client already has, which is itself never changed."""

    __tablename__ = "credit_notes"
    project_id: Mapped[uuid.UUID] = project_fk()
    invoice_id: Mapped[uuid.UUID] = fk("invoices.id", nullable=False)
    number: Mapped[str | None] = string(40, unique=True)  # assigned at issue
    status: Mapped[str] = status_col("draft")  # draft|issued
    reason: Mapped[str] = req_text()
    note_date: Mapped[date | None] = mapped_column(Date)
    net: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    tax: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    total: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    lines: Mapped[list] = mapped_column(JSONType, default=list, nullable=False)  # [{tax_rate, net, tax}]
    document_media_id: Mapped[uuid.UUID | None] = fk("media_assets.id", index=False)
    document_sha256: Mapped[str | None] = string(64)
    issued_by: Mapped[uuid.UUID | None] = user_fk()
    issued_at: Mapped[datetime | None] = ts()
    __table_args__ = (CheckConstraint("total > 0 AND total = net + tax", name="amounts"),)


class Payment(Entity, Base):
    """Client payment completed outside the application (cash, UPI, bank transfer, cheque, other)."""

    __tablename__ = "payments"
    project_id: Mapped[uuid.UUID] = project_fk()
    kind: Mapped[str] = string(10, nullable=False, default="payment")  # payment|refund
    amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    method: Mapped[str] = string(20, nullable=False)
    reference: Mapped[str | None] = string(120)
    normalized_reference: Mapped[str | None] = string(120, index=True)
    paid_on: Mapped[date] = mapped_column(Date, nullable=False)
    proof_media_id: Mapped[uuid.UUID | None] = fk("media_assets.id", index=False)
    notes: Mapped[str | None] = text()
    status: Mapped[str] = status_col("pending")
    recorded_by: Mapped[uuid.UUID] = fk("users.id", nullable=False)
    verified_by: Mapped[uuid.UUID | None] = user_fk()
    verified_at: Mapped[datetime | None] = ts()
    rejection_reason: Mapped[str | None] = text()
    reversal_reason: Mapped[str | None] = text()
    reversal_requested_by: Mapped[uuid.UUID | None] = user_fk()
    reversal_approved_by: Mapped[uuid.UUID | None] = user_fk()
    original_payment_id: Mapped[uuid.UUID | None] = fk("payments.id", index=False)
    duplicate_warning: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    __table_args__ = (
        Index("ix_payments_created_at", "created_at"),
        CheckConstraint("amount > 0", name="amount_pos"),
        CheckConstraint("method in ('cash','upi','bank_transfer','cheque','other')", name="method"),
    )


class PaymentAllocation(Entity, Base):
    __tablename__ = "payment_allocations"
    payment_id: Mapped[uuid.UUID] = fk("payments.id", nullable=False)
    invoice_id: Mapped[uuid.UUID] = fk("invoices.id", nullable=False)
    amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    __table_args__ = (UniqueConstraint("payment_id", "invoice_id"), CheckConstraint("amount > 0", name="amt"))


class Receipt(Entity, Base):
    __tablename__ = "receipts"
    project_id: Mapped[uuid.UUID] = project_fk()
    payment_id: Mapped[uuid.UUID] = fk("payments.id", nullable=False, index=True)
    number: Mapped[str] = string(40, nullable=False, unique=True)
    amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    status: Mapped[str] = status_col("valid")  # valid|void
    document_media_id: Mapped[uuid.UUID | None] = fk("media_assets.id", index=False)
    locale: Mapped[str] = string(5, nullable=False, default="en")
