"""Survey/measurement, design, estimate, budget, tax, terms, quotation and change order models."""

from datetime import date

from sqlalchemy import Boolean, CheckConstraint, Date, Index, Integer, Numeric, UniqueConstraint
from sqlalchemy import text as sql_text

from hyd.db import Base, Entity
from hyd.models._types import (
    MONEY,
    QTY,
    RATE,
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

# ---------------------------------------------------------------- survey & measurements


class SurveyRevision(Entity, Base):
    __tablename__ = "survey_revisions"
    project_id: Mapped[uuid.UUID] = project_fk()
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = status_col("draft")
    measured_on: Mapped[date | None] = mapped_column(Date)
    site_visitor_id: Mapped[uuid.UUID | None] = user_fk()
    property_area: Mapped[Decimal | None] = mapped_column(QTY)
    property_area_unit: Mapped[str] = string(10, nullable=False, default="sq_ft")
    existing_conditions: Mapped[str | None] = text()
    access_notes: Mapped[str | None] = text()
    client_preferences: Mapped[str | None] = text()
    budget_note: Mapped[str | None] = text()
    notes: Mapped[str | None] = text()  # internal only
    submitted_by: Mapped[uuid.UUID | None] = user_fk()
    verified_by: Mapped[uuid.UUID | None] = user_fk()
    return_reason: Mapped[str | None] = text()
    supersedes_id: Mapped[uuid.UUID | None] = fk("survey_revisions.id", index=False)
    media_ids: Mapped[list] = mapped_column(JSONType, default=list, nullable=False)
    __table_args__ = (UniqueConstraint("project_id", "revision"),)


class MeasurementLine(Entity, Base):
    __tablename__ = "measurement_lines"
    survey_id: Mapped[uuid.UUID] = fk("survey_revisions.id", nullable=False, ondelete="CASCADE")
    sort: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    floor: Mapped[str | None] = string(40)
    room_name: Mapped[str] = string(120, nullable=False)
    room_type: Mapped[str] = string(30, nullable=False, default="other")
    work_type: Mapped[str] = string(40, nullable=False)
    description: Mapped[str | None] = text()
    location: Mapped[str | None] = string(120)
    specification: Mapped[str | None] = text()
    basis: Mapped[str] = string(15, nullable=False)
    repeat: Mapped[Decimal] = mapped_column(QTY, nullable=False, default=Decimal("1"))
    manual_quantity: Mapped[Decimal | None] = mapped_column(QTY)
    manual_reason: Mapped[str | None] = text()
    measured_area_sqft: Mapped[Decimal | None] = mapped_column(QTY)
    billable_quantity: Mapped[Decimal] = mapped_column(QTY, nullable=False)
    selling_rate: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Decimal("0"))
    cost_rate: Mapped[Decimal | None] = mapped_column(MONEY)  # internal
    amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Decimal("0"))
    planned_workers: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    trade: Mapped[str | None] = string(60)
    sketch_media_id: Mapped[uuid.UUID | None] = fk("media_assets.id", index=False)
    __table_args__ = (
        CheckConstraint("billable_quantity > 0", name="qty_pos"),
        CheckConstraint("selling_rate >= 0", name="rate_nonneg"),
        CheckConstraint("planned_workers >= 0", name="workers_nonneg"),
    )


class MeasurementSegment(Entity, Base):
    __tablename__ = "measurement_segments"
    line_id: Mapped[uuid.UUID] = fk("measurement_lines.id", nullable=False, ondelete="CASCADE")
    label: Mapped[str | None] = string(80)
    length_ft: Mapped[Decimal | None] = mapped_column(QTY)
    length_in: Mapped[Decimal | None] = mapped_column(QTY)
    width_ft: Mapped[Decimal | None] = mapped_column(QTY)
    width_in: Mapped[Decimal | None] = mapped_column(QTY)
    count: Mapped[Decimal] = mapped_column(QTY, nullable=False, default=Decimal("1"))
    deduct: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    __table_args__ = (
        CheckConstraint("length_in IS NULL OR (length_in >= 0 AND length_in < 12)", name="len_in"),
        CheckConstraint("width_in IS NULL OR (width_in >= 0 AND width_in < 12)", name="wid_in"),
    )


class SurveyPublication(Entity, Base):
    """Immutable client-safe snapshot of a verified survey (no internal cost, notes or GPS)."""

    __tablename__ = "survey_publications"
    project_id: Mapped[uuid.UUID] = project_fk()
    survey_id: Mapped[uuid.UUID] = fk("survey_revisions.id", nullable=False)
    snapshot: Mapped[dict] = mapped_column(JSONType, nullable=False)
    published_by: Mapped[uuid.UUID] = fk("users.id", nullable=False)
    withdrawn_at: Mapped[datetime | None] = ts()


# ---------------------------------------------------------------- design


class Design(Entity, Base):
    __tablename__ = "designs"
    project_id: Mapped[uuid.UUID] = project_fk()
    room_id: Mapped[uuid.UUID | None] = fk("rooms.id")
    title: Mapped[str] = string(200, nullable=False)
    category: Mapped[str] = string(40, nullable=False, default="plan")  # plan, rendering, material, elevation
    created_by: Mapped[uuid.UUID | None] = user_fk()


class DesignVersion(Entity, Base):
    __tablename__ = "design_versions"
    design_id: Mapped[uuid.UUID] = fk("designs.id", nullable=False)
    project_id: Mapped[uuid.UUID] = project_fk()
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = status_col("draft")
    notes: Mapped[str | None] = text()  # client-visible description
    internal_notes: Mapped[str | None] = text()
    media_ids: Mapped[list] = mapped_column(JSONType, default=list, nullable=False)
    decision_due: Mapped[date | None] = mapped_column(Date)
    client_feedback: Mapped[str | None] = text()
    decided_at: Mapped[datetime | None] = ts()
    decided_grant_id: Mapped[uuid.UUID | None] = fk("access_grants.id", index=False)
    created_by: Mapped[uuid.UUID | None] = user_fk()
    reviewed_by: Mapped[uuid.UUID | None] = user_fk()
    __table_args__ = (UniqueConstraint("design_id", "version"),)


# ---------------------------------------------------------------- estimate & budget


class RateItem(Entity, Base):
    __tablename__ = "rate_items"
    code: Mapped[str] = string(40, nullable=False, unique=True)
    name: Mapped[str] = string(200, nullable=False)
    work_type: Mapped[str] = string(40, nullable=False)
    basis: Mapped[str] = string(15, nullable=False)
    selling_rate: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    cost_rate: Mapped[Decimal | None] = mapped_column(MONEY)
    labour_rate: Mapped[Decimal | None] = mapped_column(MONEY)
    specification: Mapped[str | None] = text()
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class EstimateVersion(Entity, Base):
    __tablename__ = "estimate_versions"
    project_id: Mapped[uuid.UUID] = project_fk()
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = status_col("draft")
    source_survey_id: Mapped[uuid.UUID | None] = fk("survey_revisions.id", index=False)
    wastage_percent: Mapped[Decimal] = mapped_column(RATE, default=Decimal("0"), nullable=False)
    overhead_percent: Mapped[Decimal] = mapped_column(RATE, default=Decimal("0"), nullable=False)
    contingency_percent: Mapped[Decimal] = mapped_column(RATE, default=Decimal("0"), nullable=False)
    design_fee: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"), nullable=False)
    transport_cost: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"), nullable=False)
    assumptions: Mapped[str | None] = text()
    totals: Mapped[dict] = mapped_column(JSONType, default=dict, nullable=False)
    submitted_by: Mapped[uuid.UUID | None] = user_fk()
    approved_by: Mapped[uuid.UUID | None] = user_fk()
    approved_at: Mapped[datetime | None] = ts()
    return_reason: Mapped[str | None] = text()
    price_override_reason: Mapped[str | None] = text()
    __table_args__ = (UniqueConstraint("project_id", "version"),)


class EstimateLine(Entity, Base):
    __tablename__ = "estimate_lines"
    estimate_id: Mapped[uuid.UUID] = fk("estimate_versions.id", nullable=False, ondelete="CASCADE")
    sort: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    room: Mapped[str | None] = string(120)
    category: Mapped[str] = string(60, nullable=False)
    description: Mapped[str] = req_text()
    quantity: Mapped[Decimal] = mapped_column(QTY, nullable=False)
    unit: Mapped[str] = string(15, nullable=False)
    material_cost_rate: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Decimal("0"))
    labour_cost_rate: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Decimal("0"))
    selling_rate: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Decimal("0"))
    vendor_id: Mapped[uuid.UUID | None] = fk("vendors.id", index=False)
    source_measurement_line_id: Mapped[uuid.UUID | None] = fk("measurement_lines.id", index=False)
    __table_args__ = (CheckConstraint("quantity > 0", name="qty_pos"),)


class BudgetVersion(Entity, Base):
    __tablename__ = "budget_versions"
    project_id: Mapped[uuid.UUID] = project_fk()
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[str] = string(10, nullable=False, default="baseline")  # baseline|revised
    status: Mapped[str] = status_col("draft")  # draft|approved|superseded
    estimate_id: Mapped[uuid.UUID | None] = fk("estimate_versions.id", index=False)
    total: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    reason: Mapped[str | None] = text()
    prepared_by: Mapped[uuid.UUID | None] = user_fk()
    approved_by: Mapped[uuid.UUID | None] = user_fk()
    approved_at: Mapped[datetime | None] = ts()
    __table_args__ = (UniqueConstraint("project_id", "version"),)


class BudgetAllocation(Entity, Base):
    __tablename__ = "budget_allocations"
    budget_id: Mapped[uuid.UUID] = fk("budget_versions.id", nullable=False, ondelete="CASCADE")
    category: Mapped[str] = string(60, nullable=False)
    amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    __table_args__ = (UniqueConstraint("budget_id", "category"), CheckConstraint("amount >= 0", name="amt"))


# ---------------------------------------------------------------- tax and terms


class TaxRate(Entity, Base):
    """Tax configuration maintained by accounts. Only ``approved`` rates can be used on documents."""

    __tablename__ = "tax_rates"
    name: Mapped[str] = string(80, nullable=False)
    tax_type: Mapped[str] = string(30, nullable=False)  # e.g. GST, IGST, CGST+SGST, other
    rate: Mapped[Decimal] = mapped_column(RATE, nullable=False)
    components: Mapped[list] = mapped_column(JSONType, default=list, nullable=False)  # [{name, rate}]
    hsn_sac: Mapped[str | None] = string(20)
    status: Mapped[str] = status_col("draft")  # draft|approved|retired
    note: Mapped[str | None] = text()
    approved_by: Mapped[uuid.UUID | None] = user_fk()
    approved_at: Mapped[datetime | None] = ts()
    __table_args__ = (CheckConstraint("rate >= 0 AND rate <= 100", name="rate_range"),)


class TermsTemplate(Entity, Base):
    __tablename__ = "terms_templates"
    name: Mapped[str] = string(120, nullable=False)
    locale: Mapped[str] = string(5, nullable=False, default="en")
    kind: Mapped[str] = string(20, nullable=False, default="quotation")  # quotation|invoice|handover
    body: Mapped[str] = req_text()
    status: Mapped[str] = status_col("draft")  # draft|approved|retired
    approved_by: Mapped[uuid.UUID | None] = user_fk()


class TermsItem(Entity, Base):
    """One saved term or condition, to be ticked on quotations and invoices. ``{tax}`` in it stands for the sentence that
    follows from the GST choice."""

    __tablename__ = "terms_items"
    title: Mapped[str] = string(120, nullable=False)
    body: Mapped[str] = req_text()
    locale: Mapped[str] = string(5, nullable=False, default="en")
    sort: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    on_quotation: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)  # ticked from the start
    on_invoice: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


# ---------------------------------------------------------------- quotation


class Quotation(Entity, Base):
    """A quotation series for a project; each issued revision is a QuotationVersion."""

    __tablename__ = "quotations"
    project_id: Mapped[uuid.UUID] = project_fk()
    number: Mapped[str] = string(40, nullable=False, unique=True)
    title: Mapped[str] = string(200, nullable=False)
    created_by: Mapped[uuid.UUID | None] = user_fk()


class QuotationVersion(Entity, Base):
    __tablename__ = "quotation_versions"
    quotation_id: Mapped[uuid.UUID] = fk("quotations.id", nullable=False)
    project_id: Mapped[uuid.UUID] = project_fk()
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = status_col("draft")
    seller: Mapped[dict] = mapped_column(JSONType, default=dict, nullable=False)
    buyer: Mapped[dict] = mapped_column(JSONType, default=dict, nullable=False)
    site_label: Mapped[str | None] = string(300)
    quote_date: Mapped[date | None] = mapped_column(Date)
    valid_until: Mapped[date | None] = mapped_column(Date)
    timeline_text: Mapped[str | None] = text()
    tax_mode: Mapped[str] = string(10, nullable=False, default="exclusive")
    no_tax_reason: Mapped[str | None] = text()
    show_tax_summary: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    discount_percent: Mapped[Decimal] = mapped_column(RATE, default=Decimal("0"), nullable=False)
    discount_amount: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"), nullable=False)
    fees: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"), nullable=False)
    fees_label: Mapped[str | None] = string(120)
    fee_tax_rate_id: Mapped[uuid.UUID | None] = fk("tax_rates.id", index=False)
    default_tax_rate_id: Mapped[uuid.UUID | None] = fk("tax_rates.id", index=False)  # the GST new lines start with
    terms: Mapped[str | None] = text()
    terms_template_id: Mapped[uuid.UUID | None] = fk("terms_templates.id", index=False)
    terms_list: Mapped[list] = mapped_column(JSONType, default=list, nullable=False)  # ticked terms: [{id, title, body}]
    intro: Mapped[str | None] = text()  # instead of the opening text of the template
    exclusions: Mapped[str | None] = text()
    warranty_text: Mapped[str | None] = text()
    notes: Mapped[str | None] = text()
    locale: Mapped[str] = string(5, nullable=False, default="en")
    source_survey_id: Mapped[uuid.UUID | None] = fk("survey_revisions.id", index=False)
    pricing_mode: Mapped[str] = string(12, nullable=False, default="itemized")  # itemized|package
    totals: Mapped[dict] = mapped_column(JSONType, default=dict, nullable=False)
    tax_snapshot: Mapped[list] = mapped_column(JSONType, default=list, nullable=False)
    issued_snapshot: Mapped[dict | None] = mapped_column(JSONType)
    document_media_id: Mapped[uuid.UUID | None] = fk("media_assets.id", index=False)
    document_sha256: Mapped[str | None] = string(64)
    prepared_by: Mapped[uuid.UUID | None] = user_fk()
    reviewed_by: Mapped[uuid.UUID | None] = user_fk()
    issued_by: Mapped[uuid.UUID | None] = user_fk()
    issued_at: Mapped[datetime | None] = ts()
    accepted_at: Mapped[datetime | None] = ts()
    previous_version_id: Mapped[uuid.UUID | None] = fk("quotation_versions.id", index=False)
    status_reason: Mapped[str | None] = text()
    __table_args__ = (
        UniqueConstraint("quotation_id", "revision"),
        CheckConstraint("tax_mode in ('exclusive','inclusive','none')", name="tax_mode"),
        Index("uq_one_accepted_per_project", "project_id", unique=True,
              postgresql_where=sql_text("status in ('accepted','converted')")),
    )


class QuotationLine(Entity, Base):
    __tablename__ = "quotation_lines"
    version_id: Mapped[uuid.UUID] = fk("quotation_versions.id", nullable=False, ondelete="CASCADE")
    group_name: Mapped[str] = string(120, nullable=False, default="General")
    group_sort: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    sort: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    description: Mapped[str] = req_text()
    specification: Mapped[str | None] = text()
    brand: Mapped[str | None] = string(120)
    dimensions: Mapped[str | None] = string(200)
    unit: Mapped[str] = string(15, nullable=False)
    quantity: Mapped[Decimal] = mapped_column(QTY, nullable=False)
    rate: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    discount_percent: Mapped[Decimal] = mapped_column(RATE, default=Decimal("0"), nullable=False)
    tax_rate_id: Mapped[uuid.UUID | None] = fk("tax_rates.id", index=False)
    image_media_id: Mapped[uuid.UUID | None] = fk("media_assets.id", index=False)
    source_measurement_line_id: Mapped[uuid.UUID | None] = fk("measurement_lines.id", index=False)
    is_package: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    __table_args__ = (CheckConstraint("quantity > 0", name="qty_pos"), CheckConstraint("rate >= 0", name="rate"))


class PaymentMilestone(Entity, Base):
    __tablename__ = "payment_milestones"
    version_id: Mapped[uuid.UUID] = fk("quotation_versions.id", nullable=False, ondelete="CASCADE")
    sort: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    label: Mapped[str] = string(200, nullable=False)
    percent: Mapped[Decimal | None] = mapped_column(Numeric(6, 3))
    amount: Mapped[Decimal | None] = mapped_column(MONEY)
    due_note: Mapped[str | None] = string(200)
    due_date: Mapped[date | None] = mapped_column(Date)


class QuotationResponse(Entity, Base):
    """Client decision on an exact issued revision. Allowed actions are exactly three; no rejection."""

    __tablename__ = "quotation_responses"
    version_id: Mapped[uuid.UUID] = fk("quotation_versions.id", nullable=False)
    project_id: Mapped[uuid.UUID] = project_fk()
    action: Mapped[str] = string(30, nullable=False)
    note: Mapped[str | None] = text()
    proposed_total: Mapped[Decimal | None] = mapped_column(MONEY)
    requested_discount_percent: Mapped[Decimal | None] = mapped_column(RATE)  # asked for on the whole quotation
    referenced_line_ids: Mapped[list] = mapped_column(JSONType, default=list, nullable=False)
    grant_id: Mapped[uuid.UUID | None] = fk("access_grants.id", index=False)
    client_session_id: Mapped[uuid.UUID | None] = fk("client_sessions.id", index=False)
    recorded_by: Mapped[uuid.UUID | None] = user_fk()  # staff recording an offline acceptance
    evidence_media_id: Mapped[uuid.UUID | None] = fk("media_assets.id", index=False)
    confirmation_text: Mapped[str | None] = text()
    document_sha256: Mapped[str | None] = string(64)
    staff_reply: Mapped[str | None] = text()
    handled_by: Mapped[uuid.UUID | None] = user_fk()
    handled_at: Mapped[datetime | None] = ts()
    __table_args__ = (
        CheckConstraint("action in ('APPROVE','REQUEST_CORRECTION','REQUEST_NEW_QUOTATION')", name="action"),
        CheckConstraint("proposed_total IS NULL OR proposed_total >= 0", name="proposed"),
        CheckConstraint("requested_discount_percent IS NULL OR "
                        "(requested_discount_percent > 0 AND requested_discount_percent < 100)",
                        name="requested_discount"),
        Index("uq_one_response_per_version", "version_id", unique=True),
    )


class ChangeOrder(Entity, Base):
    __tablename__ = "change_orders"
    project_id: Mapped[uuid.UUID] = project_fk()
    number: Mapped[str] = string(40, nullable=False, unique=True)
    title: Mapped[str] = string(200, nullable=False)
    description: Mapped[str | None] = text()
    kind: Mapped[str] = string(10, nullable=False, default="addition")  # addition|reduction
    status: Mapped[str] = status_col("requested")
    net_impact: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"), nullable=False)
    tax_impact: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"), nullable=False)
    cost_impact: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"), nullable=False)  # internal
    schedule_impact_days: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    requested_by: Mapped[uuid.UUID | None] = user_fk()
    estimated_by: Mapped[uuid.UUID | None] = user_fk()
    owner_decided_by: Mapped[uuid.UUID | None] = user_fk()
    owner_note: Mapped[str | None] = text()
    client_decided_at: Mapped[datetime | None] = ts()
    client_grant_id: Mapped[uuid.UUID | None] = fk("access_grants.id", index=False)
    client_note: Mapped[str | None] = text()
    applied_at: Mapped[datetime | None] = ts()
    media_ids: Mapped[list] = mapped_column(JSONType, default=list, nullable=False)


class ChangeOrderLine(Entity, Base):
    __tablename__ = "change_order_lines"
    change_order_id: Mapped[uuid.UUID] = fk("change_orders.id", nullable=False, ondelete="CASCADE")
    description: Mapped[str] = req_text()
    unit: Mapped[str] = string(15, nullable=False)
    quantity: Mapped[Decimal] = mapped_column(QTY, nullable=False)
    rate: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    cost_rate: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"), nullable=False)
    tax_rate_id: Mapped[uuid.UUID | None] = fk("tax_rates.id", index=False)
    __table_args__ = (CheckConstraint("quantity > 0", name="qty_pos"),)
