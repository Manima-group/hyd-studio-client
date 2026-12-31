"""The full contents of anything that needs approval, on one read-only sheet.

The approver sees exactly what was sent before deciding, and the sender sees the same sheet before and after sending.
Role limits stay as they are elsewhere: internal costs are left out for people without ``costing.view``.
"""

import uuid
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from decimal import Decimal

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from hyd.core.deps import Principal, ensure_project, get_or_404, principal
from hyd.core.errors import NotFound
from hyd.core.serialize import jsonable
from hyd.db import get_db
from hyd.models import (
    AttendanceEvent,
    AttendanceException,
    AttendanceSession,
    BudgetVersion,
    ChangeOrder,
    Client,
    CreditNote,
    DailyReport,
    Design,
    DesignVersion,
    EstimateVersion,
    ExpenseBill,
    Invoice,
    MaterialRequest,
    MaterialRequestLine,
    MediaAsset,
    Payment,
    Project,
    Publication,
    PurchaseOrder,
    Quotation,
    QuotationResponse,
    QuotationVersion,
    Room,
    SiteVisit,
    SiteVisitMeasurement,
    Snag,
    SurveyRevision,
    Task,
    User,
    WorkUpdate,
)
from hyd.routers.estimates import budget_out, co_out, est_out
from hyd.routers.finance import _buyer, _quotation_ref, invoice_out, payment_out
from hyd.routers.media import can_view_media, media_out
from hyd.routers.procurement import mr_out, po_out
from hyd.routers.quotes import version_out
from hyd.routers.surveys import survey_out
from hyd.routers.visits import _load as load_visit
from hyd.services.enquiry_flow import approvers, visit_out
from hyd.services.material_requests import WAITING, requested_before

router = APIRouter(tags=["approvals"])


class Sheet:
    """Collects what to show. Labels are translation keys under ``review.``; ``type`` tells the screen how to format."""

    def __init__(self, db: Session, title: str):
        self.db, self.title = db, title
        self.facts: list[dict] = []
        self.notes: list[dict] = []
        self.people: list[dict] = []
        self.warnings: list[str] = []
        self.media_ids: list = []
        self.table: dict | None = None

    def fact(self, key: str, value, type: str = "text") -> None:
        if value not in (None, "", []):
            self.facts.append({"key": key, "value": value, "type": type})

    def note(self, key: str, value: str | None) -> None:
        if value:
            self.notes.append({"key": key, "value": value})

    def person(self, key: str, user_id: uuid.UUID | None, at=None) -> None:
        user = self.db.get(User, user_id) if user_id else None
        if user:
            self.people.append({"key": key, "name": user.display_name, "at": at})

    def rows(self, columns: list[tuple[str, str]], rows: Iterable[Iterable]) -> None:
        rows = [list(r) for r in rows]
        if rows:
            self.table = {"columns": [{"key": k, "type": t} for k, t in columns], "rows": rows}

    def room(self, room_id: uuid.UUID | None) -> None:
        self.fact("room", self.db.get(Room, room_id).name if room_id else None)


def _amount(quantity, rate) -> Decimal | None:
    return None if rate is None else (Decimal(quantity) * Decimal(rate)).quantize(Decimal("0.01"))


def _work_update(db, p, o: WorkUpdate) -> Sheet:
    task = db.get(Task, o.task_id)
    s = Sheet(db, task.title)
    s.fact("reported_status", o.reported_status, "status")
    s.fact("due_date", task.revised_due or task.planned_due, "date")
    s.fact("priority", task.priority, "priority")
    s.room(task.room_id)
    s.note("task_description", task.description)
    s.note("note", o.note)
    s.note("return_reason", o.review_reason)
    s.person("sent_by", o.submitted_by, o.created_at)
    s.person("done_by", o.on_behalf_of)
    s.person("reviewed_by", o.reviewed_by, o.reviewed_at)
    s.media_ids = o.media_ids
    if task.evidence_required and not o.media_ids:
        s.warnings.append("no_photo")
    return s


def _survey(db, p, o: SurveyRevision) -> Sheet:
    d = survey_out(db, o, p)
    s = Sheet(db, f"Measurements revision {o.revision}")
    s.fact("measured_on", o.measured_on, "date")
    s.fact("visited_by", d["site_visitor_name"])
    s.fact("selling_total", d["summary"]["selling_total"], "money")
    for key in ("existing_conditions", "access_notes", "client_preferences", "budget_note", "notes", "return_reason"):
        s.note(key, getattr(o, key))
    s.rows([("room", "text"), ("work", "work_type"), ("description", "text"), ("quantity", "qty"), ("unit", "unit"),
            ("rate", "money"), ("amount", "money")],
           ((ln["room_name"], ln["work_type"], ln["description"], ln["billable_quantity"], ln["basis"], ln["selling_rate"],
             ln["amount"]) for ln in d["lines"]))
    s.person("sent_by", o.submitted_by)
    s.person("verified_by", o.verified_by)
    s.media_ids = [*o.media_ids, *(ln["sketch_media_id"] for ln in d["lines"] if ln["sketch_media_id"])]
    return s


def _estimate(db, p, o: EstimateVersion) -> Sheet:
    d = est_out(db, o)
    s = Sheet(db, f"Estimate v{o.version}")
    for key in ("total_cost", "sales_pre_tax", "gross_profit"):
        s.fact(key, d["computed"].get(key), "money")
    s.fact("margin_percent", d["computed"].get("margin_percent"), "percent")
    for key in ("wastage_percent", "overhead_percent", "contingency_percent"):
        s.fact(key, getattr(o, key) or None, "percent")
    s.fact("design_fee", o.design_fee or None, "money")
    s.fact("transport_cost", o.transport_cost or None, "money")
    s.note("assumptions", o.assumptions)
    s.note("price_override_reason", o.price_override_reason)
    s.note("return_reason", o.return_reason)
    s.rows([("room", "text"), ("work", "work_type"), ("description", "text"), ("quantity", "qty"), ("unit", "unit"),
            ("material_rate", "money"), ("labour_rate", "money"), ("selling_rate", "money")],
           ((ln["room"], ln["category"], ln["description"], ln["quantity"], ln["unit"], ln["material_cost_rate"],
             ln["labour_cost_rate"], ln["selling_rate"]) for ln in d["lines"]))
    s.person("sent_by", o.submitted_by)
    s.person("approved_by", o.approved_by, o.approved_at)
    return s


def _budget(db, p, o: BudgetVersion) -> Sheet:
    s = Sheet(db, f"Budget v{o.version}")
    s.fact("kind", o.kind, "budget_kind")
    s.fact("total", o.total, "money")
    s.note("reason", o.reason)
    s.rows([("work", "work_type"), ("amount", "money")],
           ((a["category"], a["amount"]) for a in budget_out(db, o)["allocations"]))
    s.person("sent_by", o.prepared_by, o.created_at)
    s.person("approved_by", o.approved_by, o.approved_at)
    return s


def _quotation(db, p, o: QuotationVersion) -> Sheet:
    d = version_out(db, o)
    snap, totals = d["snapshot"], d["snapshot"]["totals"]
    s = Sheet(db, " · ".join(x for x in (d["number"], d["title"], f"revision {o.revision}") if x))
    s.fact("client", (snap["buyer"] or {}).get("name"))
    s.fact("site", snap["site_label"])
    s.fact("quote_date", snap["quote_date"], "date")
    s.fact("valid_until", snap["valid_until"], "date")
    if totals.get("original_total"):
        s.fact("original_price", totals["original_total"], "money")
        s.fact("discount_percent", totals["discount_percent"], "percent")
        s.fact("discount", totals["saved"], "money")
    s.fact("fees", totals.get("fees") if Decimal(totals.get("fees") or 0) else None, "money")
    s.fact("net", totals["net"], "money")
    s.fact("tax", totals["tax"], "money")
    s.fact("total", totals["total"], "money")
    s.rows([("group", "text"), ("description", "text"), ("dimensions", "text"), ("quantity", "qty"),
            ("unit", "unit"), ("rate", "money"), ("total", "money")],
           ((ln["group_name"], " · ".join(x for x in (ln["description"], ln["specification"], ln["brand"]) if x),
             ln["dimensions"], ln["quantity"], ln["unit"], ln["rate"], ln["computed"]["total"]) for ln in snap["lines"]))
    for key in ("timeline_text", "terms", "exclusions", "warranty_text", "notes"):
        s.note(key, snap[key])
    if o.status in ("draft", "review") and snap.get("warnings"):
        s.warnings.append("tax_incomplete")
    s.person("sent_by", o.prepared_by)
    s.person("issued_by", o.issued_by, o.issued_at)
    return s


def _quotation_request(db, p, o: QuotationResponse) -> Sheet:
    v = db.get(QuotationVersion, o.version_id)
    s = _quotation(db, p, v)
    s.title = f"{db.get(Quotation, v.quotation_id).number} · revision {v.revision}"
    s.people = []
    s.person("recorded_by", o.recorded_by, o.created_at)
    s.person("handled_by", o.handled_by, o.handled_at)
    s.facts.insert(0, {"key": "request", "value": o.action, "type": "quote_action"})
    if o.requested_discount_percent is not None:
        s.facts.insert(1, {"key": "asked_discount", "value": o.requested_discount_percent, "type": "percent"})
    s.fact("proposed_total", o.proposed_total, "money")
    s.notes = [{"key": k, "value": x} for k, x in (("client_note", o.note), ("reply", o.staff_reply)) if x]
    s.media_ids = [o.evidence_media_id]
    return s


def _design(db, p, o: DesignVersion) -> Sheet:
    d = db.get(Design, o.design_id)
    s = Sheet(db, f"{d.title} · v{o.version}")
    s.fact("category", d.category, "design_cat")
    s.room(d.room_id)
    s.fact("decision_due", o.decision_due, "date")
    for key in ("notes", "internal_notes", "client_feedback"):
        s.note(key, getattr(o, key))
    s.person("sent_by", o.created_by, o.created_at)
    s.person("reviewed_by", o.reviewed_by)
    s.media_ids = o.media_ids
    return s


def _change_order(db, p, o: ChangeOrder) -> Sheet:
    d = co_out(db, o, p)
    s = Sheet(db, f"{o.number} · {o.title}")
    s.fact("kind", o.kind, "co")
    s.fact("net", o.net_impact, "money")
    s.fact("tax", o.tax_impact, "money")
    s.fact("total", d["total_impact"], "money")
    s.fact("cost_impact", d.get("cost_impact"), "money")
    s.fact("extra_days", o.schedule_impact_days or None, "qty")
    s.note("description", o.description)
    s.note("owner_note", o.owner_note)
    s.note("client_note", o.client_note)
    s.rows([("description", "text"), ("quantity", "qty"), ("unit", "unit"), ("rate", "money"), ("amount", "money")],
           ((ln["description"], ln["quantity"], ln["unit"], ln["rate"], _amount(ln["quantity"], ln["rate"]))
            for ln in d["lines"]))
    s.person("sent_by", o.requested_by, o.created_at)
    s.person("estimated_by", o.estimated_by)
    s.person("approved_by", o.owner_decided_by)
    s.media_ids = o.media_ids
    return s


def _material_request(db, p, o: MaterialRequest) -> Sheet:
    d = mr_out(db, o)
    lines = db.scalars(select(MaterialRequestLine).where(MaterialRequestLine.request_id == o.id)).all()
    before = {str(ln.id): requested_before(db, o, ln) for ln in lines}
    client = db.get(Client, db.get(Project, o.project_id).client_id)
    s = Sheet(db, o.number)
    s.fact("client", client.name if client else None)
    s.fact("priority", o.urgency, "priority")
    s.fact("need_by", o.need_by, "date")
    s.fact("estimated_value", o.estimated_value or None, "money")
    s.room(o.room_id)
    s.fact("task", db.get(Task, o.task_id).title if o.task_id else None)
    s.note("reason", o.reason)
    s.note("decision_note", o.decision_note)
    s.rows([("item", "text"), ("quantity", "qty"), ("unit", "unit"), ("requested_before", "qty"),
            ("approved_quantity", "qty")],
           ((ln["description"], ln["quantity"], ln["unit"], before[str(ln["id"])], ln["approved_quantity"]) for ln in d["lines"]))
    if o.status in WAITING and any(before.values()):
        s.warnings.append("requested_before")
    s.person("sent_by", o.requested_by, o.created_at)
    s.person("verified_by", o.validated_by)
    s.person("approved_by", o.approved_by)
    return s


def _purchase_order(db, p, o: PurchaseOrder) -> Sheet:
    d = po_out(db, o, p)
    s = Sheet(db, o.number)
    s.fact("vendor", d["vendor_name"])
    s.fact("expected_delivery", o.expected_delivery, "date")
    s.fact("material_request", db.get(MaterialRequest, o.request_id).number if o.request_id else None)
    s.fact("total", d.get("total"), "money")
    s.note("notes", o.notes)
    if "total" in d:
        s.rows([("item", "text"), ("quantity", "qty"), ("unit", "unit"), ("rate", "money"), ("amount", "money")],
               ((ln["description"], ln["quantity"], ln["unit"], ln["rate"], _amount(ln["quantity"], ln["rate"]))
                for ln in d["lines"]))
    else:
        s.warnings.append("prices_hidden")
        s.rows([("item", "text"), ("quantity", "qty"), ("unit", "unit")],
               ((ln["description"], ln["quantity"], ln["unit"]) for ln in d["lines"]))
    s.person("sent_by", o.created_by, o.created_at)
    s.person("approved_by", o.approved_by)
    return s


def _bill(db, p, o: ExpenseBill) -> Sheet:
    s = Sheet(db, " · ".join(x for x in (o.vendor_name, o.bill_number) if x) or "Bill")
    s.fact("vendor", o.vendor_name)
    s.fact("bill_number", o.bill_number)
    s.fact("bill_date", o.bill_date, "date")
    s.fact("category", o.category, "bill_cat")
    s.fact("net", o.subtotal, "money")
    s.fact("tax", o.tax_amount, "money")
    s.fact("total", o.amount, "money")
    s.fact("paid", o.paid_amount or None, "money")
    s.room(o.room_id)
    s.fact("purchase_order", db.get(PurchaseOrder, o.po_id).number if o.po_id else None)
    s.note("notes", o.notes)
    s.note("return_reason", o.return_reason)
    s.note("reversal_reason", o.reversal_reason)
    if o.duplicate_flags:
        s.warnings.append("possible_duplicate")
    if not o.original_media_id:
        s.warnings.append("no_original")
    s.person("sent_by", o.submitted_by, o.created_at)
    s.person("verified_by", o.project_verified_by)
    s.person("accounts_checked_by", o.accounts_reviewed_by)
    s.person("approved_by", o.approved_by, o.approved_at)
    s.media_ids = [o.original_media_id]
    return s


def _payment(db, p, o: Payment) -> Sheet:
    d = payment_out(db, o)
    s = Sheet(db, o.reference or "Payment")
    s.fact("amount", o.amount, "money")
    s.fact("method", o.method, "method")
    s.fact("reference", o.reference)
    s.fact("paid_on", o.paid_on, "date")
    s.fact("unallocated", d["unallocated"] if Decimal(d["unallocated"]) > 0 else None, "money")
    s.note("notes", o.notes)
    s.note("reversal_reason", o.reversal_reason)
    s.note("return_reason", o.rejection_reason)
    s.rows([("invoice", "text"), ("amount", "money")], ((a["invoice_number"], a["amount"]) for a in d["allocations"]))
    if o.duplicate_warning:
        s.warnings.append("possible_duplicate")
    if not o.proof_media_id:
        s.warnings.append("no_proof")
    s.person("sent_by", o.recorded_by, o.created_at)
    s.person("verified_by", o.verified_by, o.verified_at)
    s.person("reversal_asked_by", o.reversal_requested_by)
    s.media_ids = [o.proof_media_id]
    return s


def _invoice(db, p, o: Invoice) -> Sheet:
    s = Sheet(db, " · ".join(x for x in (o.number, o.label) if x))
    buyer = _buyer(db, o)
    s.fact("client", buyer["name"])
    s.fact("client_gstin", buyer.get("gstin"))
    s.fact("kind", o.kind, "invoice_kind")
    s.fact("quotation", _quotation_ref(db.get(QuotationVersion, o.quotation_version_id), db))
    s.fact("invoice_date", o.invoice_date, "date")
    s.fact("due_date", o.due_date, "date")
    s.fact("net", o.net, "money")
    s.fact("tax", o.tax, "money")
    s.fact("total", o.total, "money")
    s.note("notes", o.notes)
    s.note("payment_instructions", o.payment_instructions)
    s.rows([("description", "text"), ("net", "money"), ("tax_rate", "percent"), ("tax", "money")],
           ((ln["description"], ln["net"], ln["tax_rate"], ln["tax"]) for ln in invoice_out(db, o)["lines"]))
    if o.status == "draft" and not o.tax:
        s.warnings.append("no_gst")
    s.person("sent_by", o.prepared_by, o.created_at)
    s.person("issued_by", o.issued_by, o.issued_at)
    return s


def _credit_note(db, p, o: CreditNote) -> Sheet:
    inv = db.get(Invoice, o.invoice_id)
    s = Sheet(db, " · ".join(x for x in (o.number, o.reason) if x))
    s.fact("client", (inv.buyer or {}).get("name"))
    s.fact("invoice", inv.number)
    s.fact("invoice_total", inv.total, "money")
    s.fact("paid", inv.paid or None, "money")
    s.fact("net", o.net, "money")
    s.fact("tax", o.tax, "money")
    s.fact("credit_total", o.total, "money")
    s.rows([("tax_rate", "percent"), ("net", "money"), ("tax", "money")], ((x["tax_rate"], x["net"], x["tax"]) for x in o.lines))
    if o.status == "draft" and inv.paid + inv.credited + o.total > inv.total:
        s.warnings.append("refund_due")
    s.person("issued_by", o.issued_by, o.issued_at)
    return s


def _attendance(db, p, o: AttendanceException) -> Sheet:
    s = Sheet(db, db.get(User, o.user_id).display_name)
    s.fact("why_flagged", o.reasons, "geo_reason")
    if o.session_id:
        session = db.get(AttendanceSession, o.session_id)
        s.fact("checked_in", session.started_at, "datetime")
        s.fact("checked_out", session.ended_at, "datetime")
    if o.event_id:
        ev = db.get(AttendanceEvent, o.event_id)
        s.fact("distance_m", None if ev.distance_m is None else round(ev.distance_m), "qty")
        s.fact("accuracy_m", None if ev.accuracy_m is None else round(ev.accuracy_m), "qty")
    s.fact("requested_start", o.requested_start, "datetime")
    s.fact("requested_end", o.requested_end, "datetime")
    s.note("note", o.note)
    s.note("decision_note", o.review_note)
    s.person("sent_by", o.user_id, o.created_at)
    s.person("reviewed_by", o.reviewed_by, o.reviewed_at)
    s.media_ids = [o.evidence_media_id]
    return s


def _publication(db, p, o: Publication) -> Sheet:
    s = Sheet(db, o.title or "Client update")
    s.fact("kind", o.kind, "pub_kind")
    s.note("client_text", o.body)
    s.note("return_reason", o.withdrawn_reason)
    s.person("sent_by", o.requested_by, o.created_at)
    s.person("published_by", o.published_by, o.published_at)
    s.media_ids = [o.media_id]
    return s


def _daily_report(db, p, o: DailyReport) -> Sheet:
    s = Sheet(db, "Daily report")
    s.fact("report_date", o.report_date, "date")
    for key, value in (o.auto_facts or {}).items():
        s.facts.append({"key": f"facts.{key}", "value": value, "type": "text"})
    s.note("work_done", o.summary)
    s.note("blockers", o.blockers)
    s.note("tomorrow_plan", o.tomorrow_plan)
    s.note("client_text", o.client_summary)
    s.note("decision_note", o.review_note)
    s.person("sent_by", o.author_id, o.created_at)
    s.person("reviewed_by", o.reviewed_by)
    return s


def _snag(db, p, o: Snag) -> Sheet:
    s = Sheet(db, o.defect_type)
    s.fact("priority", o.priority, "priority")
    s.fact("trade", o.trade)
    s.fact("due_date", o.due_date, "date")
    s.room(o.room_id)
    s.note("description", o.description)
    s.note("correction_note", o.correction_note)
    s.person("reported_by", o.created_by, o.created_at)
    s.person("done_by", o.assignee_id)
    s.person("sent_by", o.corrected_by)
    s.person("verified_by", o.verified_by)
    s.media_ids = o.evidence_media_ids
    return s


def _site_visit(db, p, o: SiteVisit) -> Sheet:
    d = visit_out(db, o, detail=True)
    s = Sheet(db, d["client_name"])
    s.fact("address", o.address)
    s.fact("scheduled_at", o.scheduled_at, "datetime")
    s.fact("started_at", o.started_at, "datetime")
    if o.start_latitude is not None:
        s.fact("started_from", f"https://www.google.com/maps/search/?api=1&query={o.start_latitude},{o.start_longitude}", "map")
    elif o.started_at:
        s.warnings.append("no_location")
    s.fact("client_decision", o.client_decision, "status")
    s.note("summary", o.outcome)
    s.note("return_reason", o.review_note)
    s.rows([("room", "text"), ("length", "text"), ("width", "text"), ("area_sqft", "qty")],
           ((m["room_name"], _feet(m, "length"), _feet(m, "width"), m["area_sqft"]) for m in d["measurements"]))
    s.person("sent_by", o.assigned_user_id, o.submitted_at)
    s.person("approved_by" if o.status == "completed" else "reviewed_by", o.reviewed_by, o.reviewed_at)
    order = [m["id"] for m in d["measurements"]] + [None]
    s.media_ids = [m["id"] for m in sorted(d["photos"], key=lambda m: order.index(m["visit_room_id"]))]
    return s


def _feet(m: dict, side: str) -> str:
    inches = float(m[f"{side}_in"] or 0)
    return f"{float(m[f'{side}_ft']):g}'" + (f' {inches:g}"' if inches else "")


@dataclass(frozen=True)
class Kind:
    model: type
    build: Callable[..., Sheet]
    senders: tuple[str, ...]  # who sent it: they can always open their own
    perms: tuple[str, ...]  # any of these opens it, as on the project screens
    also: str | None = None  # needed by everyone, including the sender


KINDS: dict[str, Kind] = {
    "work_update": Kind(WorkUpdate, _work_update, ("submitted_by", "on_behalf_of"), ("tasks.verify", "tasks.manage")),
    "survey": Kind(SurveyRevision, _survey, ("submitted_by",), (
        "survey.edit", "survey.verify", "survey.publish", "quote.manage", "estimate.manage")),
    "estimate": Kind(EstimateVersion, _estimate, (), ("estimate.manage", "estimate.approve"), "costing.view"),
    "budget": Kind(BudgetVersion, _budget, (), ("finance.view", "estimate.approve"), "costing.view"),
    "quotation": Kind(QuotationVersion, _quotation, (), ("quote.manage", "quote.issue", "finance.view")),
    "quotation_request": Kind(QuotationResponse, _quotation_request, (), ("quote.manage", "quote.issue")),
    "design": Kind(DesignVersion, _design, ("created_by",), ("design.manage", "design.publish")),
    "change_order": Kind(ChangeOrder, _change_order, ("requested_by", "estimated_by"), (
        "changeorder.request", "changeorder.approve", "finance.view")),
    "material_request": Kind(MaterialRequest, _material_request, ("requested_by",), (
        "materials.validate", "materials.approve", "procurement.manage")),
    "purchase_order": Kind(PurchaseOrder, _purchase_order, ("created_by",), (
        "procurement.manage", "materials.approve", "materials.validate", "finance.view")),
    "bill": Kind(ExpenseBill, _bill, ("submitted_by",), ("bills.verify", "bills.review", "bills.approve", "finance.view")),
    "payment": Kind(Payment, _payment, (), ("payments.record", "payments.verify", "finance.view")),
    "payment_reversal": Kind(Payment, _payment, (), ("payments.record", "payments.verify", "finance.view")),
    "invoice": Kind(Invoice, _invoice, (), ("invoices.manage", "finance.view", "payments.record", "payments.verify")),
    "credit_note": Kind(CreditNote, _credit_note, (), ("invoices.manage", "finance.view", "payments.record", "payments.verify")),
    "attendance_exception": Kind(AttendanceException, _attendance, ("user_id",), ("attendance.review", "attendance.adjust")),
    "publication": Kind(Publication, _publication, ("requested_by",), ("updates.publish", "media.upload")),
    "daily_report": Kind(DailyReport, _daily_report, ("author_id",), ("reports.daily", "updates.publish")),
    "snag": Kind(Snag, _snag, ("corrected_by", "created_by", "assignee_id"), ("quality.manage", "quality.verify")),
}


def _open(db: Session, p: Principal, kind: str, oid: uuid.UUID):
    if kind == "site_visit":
        v = get_or_404(db, SiteVisit, oid, "Site visit")
        return (v if v.status == "submitted" and p.id in approvers(db, v) else load_visit(db, p, oid)), _site_visit
    spec = KINDS.get(kind)
    if spec is None:
        raise NotFound("Item")
    obj = get_or_404(db, spec.model, oid)
    ensure_project(db, p, obj.project_id)
    if not any(getattr(obj, c) == p.id for c in spec.senders):
        p.require(*spec.perms, project_id=obj.project_id)
    if spec.also:
        p.require(spec.also, project_id=obj.project_id)
    return obj, spec.build


@router.get("/review/{kind}/{oid}")
def review_sheet(kind: str, oid: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    """Everything that was sent, for the approver to check and for the sender to double-check."""
    obj, build = _open(db, p, kind, oid)
    s = build(db, p, obj)
    media, seen = [], set()
    for mid in s.media_ids:
        if mid and str(mid) not in seen:
            seen.add(str(mid))
            m = db.get(MediaAsset, uuid.UUID(str(mid)))
            if m and m.status == "active" and can_view_media(db, p, m):
                room = db.get(SiteVisitMeasurement, m.visit_room_id) if m.visit_room_id else None
                media.append(media_out(db, m) | {"room_name": room.room_name if room else None})
    if len(media) < len(seen):
        s.warnings.append("files_hidden")
    project = db.get(Project, obj.project_id) if obj.project_id else None
    return jsonable({
        "kind": kind, "id": obj.id, "title": s.title,
        "status": obj.status if hasattr(obj, "status") else getattr(obj, "decision", None),
        "project_id": obj.project_id, "project": f"{project.code} · {project.title}" if project else None,
        "facts": s.facts, "notes": s.notes, "people": s.people, "table": s.table, "warnings": s.warnings, "media": media})
