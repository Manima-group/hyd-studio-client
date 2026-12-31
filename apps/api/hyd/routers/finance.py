"""Invoices, offline client payments, receipts, site bills/expenses, extraction and vendor payments."""

import re
import uuid
from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, File, Header, UploadFile
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import and_, case, func, inspect, or_, select
from sqlalchemy.orm import Session

from hyd.core.bulk import group, load, names_of
from hyd.core.common import (
    PageParams,
    idem_lookup,
    idem_store,
    like,
    next_number,
    notify,
    page_params,
    paginate,
    project_labels,
    setting,
    users_with_permission,
)
from hyd.core.deps import (
    Principal,
    audit,
    ensure_independent,
    ensure_project,
    get_or_404,
    load_scoped,
    principal,
    visible_project_filter,
)
from hyd.core.errors import Conflict, Validation
from hyd.core.money import HUNDRED, ZERO, r2
from hyd.core.serialize import dump, jsonable
from hyd.core.workflow import advance
from hyd.db import get_db, utcnow
from hyd.models import (
    BillExtractionJob,
    BudgetVersion,
    Client,
    CreditNote,
    ExpenseBill,
    Invoice,
    InvoiceLine,
    MediaAsset,
    Organization,
    Payment,
    PaymentAllocation,
    PaymentMilestone,
    Project,
    PurchaseOrder,
    Quotation,
    QuotationVersion,
    Receipt,
    Vendor,
    VendorPayment,
)
from hyd.routers.quotes import pdf_response
from hyd.services import invoicing
from hyd.services.documents import TermIn, document_org, dump_terms, fill_terms, tax_wording, with_paid_stamp
from hyd.services.invoicing import Part, contract_groups, credit_notes_of, invoiced_groups
from hyd.services.jobs import enqueue
from hyd.services.media import store_generated, store_upload
from hyd.services.pdf import render_credit_note, render_invoice, render_receipt
from hyd.services.storage import get_storage

router = APIRouter(tags=["finance"])
SEES_INVOICES = ("invoices.manage", "finance.view", "payments.record", "payments.verify")
METHOD_LABELS = {"cash": "Cash", "upi": "UPI", "bank_transfer": "Bank transfer", "cheque": "Cheque", "other": "Other"}


# ---------------------------------------------------------------- invoice amounts
def plan_invoice(db: Session, pr: Project, *, percent=None, amount=None, final=False, exclude_id=None):
    contract = contract_groups(db, pr)
    done = invoiced_groups(db, pr.id, exclude_id)
    remaining = {k: [v[0] - done.get(k, [ZERO, ZERO])[0], v[1] - done.get(k, [ZERO, ZERO])[1]]
                 for k, v in contract.items()}
    total_contract = sum((v[0] + v[1] for v in contract.values()), ZERO)
    total_remaining = sum((v[0] + v[1] for v in remaining.values()), ZERO)
    if total_remaining <= 0:
        raise Validation("The accepted contract is fully invoiced", code="fully_invoiced")
    lines: list[tuple[str, Decimal, Decimal]] = []
    if final:
        lines = [(k, v[0], v[1]) for k, v in remaining.items() if v[0] or v[1]]
    else:
        if percent is not None:
            factor = Decimal(percent) / HUNDRED
        elif amount is not None:
            factor = Decimal(amount) / total_contract
        else:
            raise Validation("Enter a percentage or an amount", code="share_required")
        for k, v in contract.items():
            lines.append((k, r2(v[0] * factor), r2(v[1] * factor)))
        if amount is not None:  # make the gross exactly the requested amount
            diff = r2(amount) - sum((n + t for _, n, t in lines), ZERO)
            if diff and lines:
                k, n, t = lines[-1]
                lines[-1] = (k, n + diff, t)
        for k, n, t in lines:
            rem = remaining.get(k, [ZERO, ZERO])
            if n > rem[0] + Decimal("0.01") or t > rem[1] + Decimal("0.01"):
                raise Validation("This invoice would exceed the uninvoiced contract value", code="over_invoicing")
    lines = [(k, n, t) for k, n, t in lines if n or t]
    net = sum((n for _, n, _ in lines), ZERO)
    tax = sum((t for _, _, t in lines), ZERO)
    if net + tax <= 0:
        raise Validation("Invoice amount must be positive", code="invoice_zero")
    if net + tax > total_remaining:
        raise Validation("This invoice would exceed the uninvoiced contract value", code="over_invoicing")
    return lines, net, tax


def invoices_out(db: Session, rows: list[Invoice]) -> list[dict]:
    ids = [i.id for i in rows]
    lines = group(db, InvoiceLine.invoice_id, ids)
    pending = dict(db.execute(select(PaymentAllocation.invoice_id, func.sum(PaymentAllocation.amount))
                              .join(Payment, Payment.id == PaymentAllocation.payment_id)
                              .where(PaymentAllocation.invoice_id.in_(ids), Payment.status == "pending")
                              .group_by(PaymentAllocation.invoice_id)).all())
    notes = credit_notes_of(db, ids)
    accepted = set(db.scalars(select(Project.accepted_quotation_version_id).where(Project.id.in_({i.project_id for i in rows}))))
    out = []
    for inv in rows:
        bal = inv.payable - inv.paid
        overdue = inv.status in ("issued", "partially_paid") and inv.due_date and inv.due_date < date.today() and bal > 0
        out.append(dump(inv, lines=[dump(ln) for ln in lines[inv.id]], balance=bal, overdue=bool(overdue),
                        pending_verification=pending.get(inv.id, Decimal(0)),
                        ready=inv.status == "draft" and inv.quotation_version_id in accepted,  # it can be sent
                        credit_notes=[dump(c) for c in notes[inv.id]]))
    return out


def invoice_out(db: Session, inv: Invoice) -> dict:
    return invoices_out(db, [inv])[0]


def _labelled(db: Session, page: dict) -> dict:
    """Adds the project's code and title to a page of rows that come from several projects."""
    labels = project_labels(db, (uuid.UUID(r["project_id"]) for r in page["items"]))
    for r in page["items"]:
        r |= labels[uuid.UUID(r["project_id"])]
    return page


# ---------------------------------------------------------------- invoices
class InvoiceIn(BaseModel):
    kind: str = Field(pattern="^(advance|milestone|progress|partial|final)$")
    label: str = Field(min_length=1, max_length=200)
    percent: Decimal | None = Field(default=None, gt=0, le=100)
    amount: Decimal | None = Field(default=None, gt=0)
    milestone_id: uuid.UUID | None = None
    invoice_date: date
    due_date: date
    notes: str | None = Field(default=None, max_length=4000)
    payment_instructions: str | None = Field(default=None, max_length=4000)
    locale: str = Field(default="en", pattern="^(en|te|hi)$")

    @model_validator(mode="after")
    def _share(self):
        if self.due_date < self.invoice_date:
            raise ValueError("before_invoice")
        if self.kind != "final" and self.milestone_id is None and (self.percent is None) == (self.amount is None):
            raise ValueError("percent_or_amount")
        return self


@router.get("/projects/{pid}/invoices")
def list_invoices(pid: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    ensure_project(db, p, pid, *SEES_INVOICES)
    return invoices_out(db, db.scalars(select(Invoice).where(Invoice.project_id == pid).order_by(Invoice.created_at)).all())


# Where an invoice stands: waiting (for the client to approve the quotation), ready (to be sent), sent, overdue, paid, cancelled.
def _stage():
    sent = Invoice.status.in_(["issued", "partially_paid"])
    return case(
        (and_(Invoice.status == "draft", Project.accepted_quotation_version_id == Invoice.quotation_version_id), "ready"),
        (Invoice.status == "draft", "waiting"),
        (and_(sent, Invoice.due_date < date.today(), Invoice.payable > Invoice.paid), "overdue"),
        (sent, "sent"), else_=Invoice.status)


def _with_origin(db: Session, page: dict) -> dict:
    """Adds the client, the project and the quotation each invoice comes from."""
    rows = {str(i): {"client_name": client, "project_status": status, "quotation_number": number, "quotation_revision": rev}
            for i, client, status, number, rev in db.execute(
                select(Invoice.id, Client.name, Project.status, Quotation.number, QuotationVersion.revision)
                .join(Project, Project.id == Invoice.project_id).join(Client, Client.id == Project.client_id)
                .join(QuotationVersion, QuotationVersion.id == Invoice.quotation_version_id)
                .join(Quotation, Quotation.id == QuotationVersion.quotation_id)
                .where(Invoice.id.in_([r["id"] for r in page["items"]])))}
    for r in page["items"]:
        r |= rows[r["id"]]
    return _labelled(db, page)


def _matching(stmt, q: str | None):
    """Narrows invoices, already joined to their projects, to those a search finds."""
    if not q:
        return stmt
    return (stmt.join(Client, Client.id == Project.client_id)
            .join(QuotationVersion, QuotationVersion.id == Invoice.quotation_version_id)
            .join(Quotation, Quotation.id == QuotationVersion.quotation_id)
            .where(or_(*(c.ilike(like(q)) for c in (Invoice.number, Invoice.label, Quotation.number, Client.name,
                                                    Project.title, Project.code)))))


@router.get("/invoices/summary")
def invoices_summary(q: str | None = None, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    """How many quotations there are and how many invoices came from them, by where each invoice stands.
    ``q`` narrows the invoices as in the list, not the quotations."""
    p.require(*SEES_INVOICES)
    stage = _stage().label("stage")
    stages = {s: {"count": n, "total": total, "balance": balance} for s, n, total, balance in db.execute(
        _matching(select(stage, func.count(), func.sum(Invoice.total), func.sum(Invoice.payable - Invoice.paid))
                  .select_from(Invoice).join(Project, Project.id == Invoice.project_id)
                  .where(visible_project_filter(db, p, Invoice.project_id)), q).group_by(stage))}
    approved = select(QuotationVersion.id).where(QuotationVersion.quotation_id == Quotation.id,
                                                 QuotationVersion.status.in_(["accepted", "converted"])).exists()
    quotations, agreed = db.execute(select(func.count(), func.count().filter(approved)).select_from(Quotation)
                                    .where(visible_project_filter(db, p, Quotation.project_id))).one()
    return jsonable({"quotations": quotations, "quotations_approved": agreed, "stages": stages})


@router.get("/invoices")
def all_invoices(status: str | None = None, overdue: bool = False, stage: str | None = None, q: str | None = None,
                 params: PageParams = Depends(page_params), p: Principal = Depends(principal), db: Session = Depends(get_db)):
    p.require(*SEES_INVOICES)
    stmt = (select(Invoice).join(Project, Project.id == Invoice.project_id)
            .where(visible_project_filter(db, p, Invoice.project_id))
            # Those of one quotation are made together: newest first, and the payments of each in their order.
            .order_by(func.date_trunc("minute", Invoice.created_at).desc(), Invoice.project_id, Invoice.part, Invoice.id))
    if stage:
        stmt = stmt.where(_stage() == stage)
    stmt = _matching(stmt, q)
    if status:
        stmt = stmt.where(Invoice.status.in_(status.split(",")))
    if overdue:
        stmt = stmt.where(Invoice.due_date < date.today(), Invoice.status.in_(["issued", "partially_paid"]))
    return _with_origin(db, paginate(db, stmt, params, bulk=lambda rows: invoices_out(db, rows)))


def _eligible(db: Session, pr: Project) -> QuotationVersion:
    if not pr.accepted_quotation_version_id:
        raise Validation("Invoices require an accepted quotation", code="quote_not_accepted")
    v = db.get(QuotationVersion, pr.accepted_quotation_version_id)
    if v.status not in ("accepted", "converted"):
        raise Validation("The accepted quotation is not valid for invoicing", code="quote_not_accepted")
    return v


@router.post("/projects/{pid}/invoices", status_code=201)
def create_invoice(pid: uuid.UUID, body: InvoiceIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    authority = ensure_project(db, p, pid, "invoices.manage")
    pr = db.get(Project, pid)
    v = _eligible(db, pr)
    percent, amount = body.percent, body.amount
    if body.milestone_id:
        m = get_or_404(db, PaymentMilestone, body.milestone_id)
        if m.version_id != v.id:
            raise Validation("Milestone belongs to another quotation revision", code="wrong_project")
        percent, amount = m.percent, m.amount
    lines, net, tax = plan_invoice(db, pr, percent=percent, amount=amount, final=body.kind == "final")
    inv = Invoice(project_id=pid, quotation_version_id=v.id, milestone_id=body.milestone_id, kind=body.kind,
                  label=body.label, invoice_date=body.invoice_date, due_date=body.due_date, percent=percent,
                  net=net, tax=tax, total=net + tax, notes=body.notes, payment_instructions=body.payment_instructions,
                  locale=body.locale, prepared_by=p.id)
    db.add(inv)
    db.flush()
    q_ref = f"{v.issued_snapshot['number']} R{v.revision}"
    for rate, n, t in lines:
        db.add(InvoiceLine(invoice_id=inv.id, description=f"{body.label} — {q_ref}", net=n, tax_rate=Decimal(rate),
                           tax=t))
    audit(db, "invoice.drafted", "invoice", inv.id, actor=p, authority=authority, project_id=pid, total=inv.total)
    db.commit()
    return invoice_out(db, inv)


@router.get("/invoices/{iid}")
def get_invoice(iid: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    inv, _ = load_scoped(db, p, Invoice, iid, "invoices.manage", "finance.view", "payments.record", "payments.verify")
    return invoice_out(db, inv) | {"buyer": _buyer(db, inv)}


class InvoicePatch(BaseModel):
    """What a person may set on a draft. Its amount comes from the quotation and the payment split."""

    label: str | None = Field(default=None, min_length=1, max_length=200)
    invoice_date: date | None = None
    due_date: date | None = None
    notes: str | None = Field(default=None, max_length=4000)
    payment_instructions: str | None = Field(default=None, max_length=4000)
    locale: str | None = Field(default=None, pattern="^(en|te|hi)$")
    buyer: dict | None = None
    terms_list: list[TermIn] | None = Field(default=None, max_length=40)
    row_version: int | None = None


@router.patch("/invoices/{iid}")
def patch_invoice(iid: uuid.UUID, body: InvoicePatch, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    inv, authority = load_scoped(db, p, Invoice, iid, "invoices.manage")
    if inv.status != "draft":
        raise Validation("Only draft invoices can be changed", code="invalid_state")
    data = body.model_dump(exclude_unset=True)
    if data.pop("row_version", None) not in (None, inv.row_version):
        raise Conflict("stale_revision", "This invoice was changed by someone else; reload")
    if data.get("invoice_date") and data.get("due_date") and data["due_date"] < data["invoice_date"]:
        raise Validation("The due date is before the invoice date", {"due_date": "before_invoice"}, code="due_before_invoice")
    if "terms_list" in data:
        data["terms_list"] = dump_terms(body.terms_list or [])
    if "buyer" in data:
        data["buyer"] = {k: ((data["buyer"] or {}).get(k) or None) for k in ("name", "address", "gstin")}
        if not data["buyer"]["name"]:
            raise Validation("The client's name is required", {"buyer.name": "required"}, code="client_name_needed")
        if data["buyer"] == _buyer(db, inv):
            del data["buyer"]
    for k in ("label", "locale"):
        if k in data and data[k] is None:
            del data[k]
    changed = [k for k, val in data.items() if getattr(inv, k) != val]
    for k in changed:
        setattr(inv, k, data[k])
    inv.own_fields = sorted({*inv.own_fields, *changed})
    if "label" in changed:
        ref = _quotation_ref(db.get(QuotationVersion, inv.quotation_version_id), db)
        for ln in db.scalars(select(InvoiceLine).where(InvoiceLine.invoice_id == inv.id)):
            ln.description = f"{inv.label} — {ref}"
    audit(db, "invoice.edited", "invoice", inv.id, actor=p, authority=authority, project_id=inv.project_id, fields=changed)
    db.commit()
    return invoice_out(db, inv) | {"buyer": _buyer(db, inv)}


class SplitPart(BaseModel):
    label: str = Field(min_length=1, max_length=200)
    percent: Decimal | None = Field(default=None, gt=0, le=100)  # of what is not invoiced yet
    amount: Decimal | None = Field(default=None, gt=0)
    due_date: date | None = None

    @model_validator(mode="after")
    def _one(self):
        if (self.percent is None) == (self.amount is None):
            raise ValueError("percent_or_amount")
        return self


class SplitIn(BaseModel):
    parts: list[SplitPart] = Field(min_length=1, max_length=12)


@router.put("/projects/{pid}/invoice-split")
def put_split(pid: uuid.UUID, body: SplitIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    """Another payment split for the part of the agreed price that is not invoiced yet."""
    authority = ensure_project(db, p, pid, "invoices.manage")
    pr = db.scalar(select(Project).where(Project.id == pid).with_for_update())
    _eligible(db, pr)
    invoicing.split_rest(db, pr, [Part(x.label, percent=x.percent, amount=x.amount, due_date=x.due_date) for x in body.parts])
    audit(db, "invoice.split_changed", "project", pr.id, actor=p, authority=authority, project_id=pid, payments=len(body.parts))
    db.commit()
    return list_invoices(pid, p, db)


def _buyer(db: Session, inv: Invoice) -> dict:
    v = db.get(QuotationVersion, inv.quotation_version_id)
    return invoicing.buyer_of_invoice(inv, v, db.get(Client, db.get(Project, inv.project_id).client_id))


def _quotation_ref(v: QuotationVersion, db: Session) -> str:
    return f"{db.get(Quotation, v.quotation_id).number} R{v.revision}"


def _invoice_doc(db: Session, inv: Invoice) -> dict:
    pr = db.get(Project, inv.project_id)
    v = db.get(QuotationVersion, inv.quotation_version_id)
    lines = db.scalars(select(InvoiceLine).where(InvoiceLine.invoice_id == inv.id)).all()
    buyer = _buyer(db, inv)
    tax = tax_wording(inv.locale, "exclusive", sorted({str(ln.tax_rate) for ln in lines if ln.tax}))
    return {**dump(inv), "buyer": buyer, "lines": [dump(ln) for ln in lines], "tax_note": tax,
            "terms_list": fill_terms(inv.terms_list, tax=tax, client=buyer["name"]),
            "project_label": f"{pr.code} · {pr.title}",
            "quotation_ref": _quotation_ref(v, db), "paid": "0"}


@router.post("/invoices/{iid}/issue")
def issue_invoice(iid: uuid.UUID, p: Principal = Depends(principal),
                  idempotency_key: str | None = Header(default=None), db: Session = Depends(get_db)):
    scope = f"{p.id}:invoice_issue:{iid}"
    if (prev := idem_lookup(db, scope, idempotency_key)) is not None:
        return prev
    inv, authority = load_scoped(db, p, Invoice, iid, "invoices.manage")
    # Serialize concurrent issues for the same project to prevent over-invoicing.
    pr = db.scalar(select(Project).where(Project.id == inv.project_id).with_for_update())
    if inv.status != "draft":
        raise Validation("Only draft invoices can be issued", code="invalid_state")
    _eligible(db, pr)
    if inv.auto:
        invoicing.follow_contract(db, pr)
        if inspect(inv).deleted or inspect(inv).detached:
            raise Validation("The accepted contract is fully invoiced", code="fully_invoiced")
        if inv.total <= 0:
            raise Validation("Invoice amount must be positive", code="invoice_zero")
    elif inv.kind == "final":
        lines, net, tax = plan_invoice(db, pr, final=True, exclude_id=inv.id)
        for ln in db.scalars(select(InvoiceLine).where(InvoiceLine.invoice_id == inv.id)):
            db.delete(ln)
        db.flush()
        for rate, n, t in lines:
            db.add(InvoiceLine(invoice_id=inv.id, description=inv.label, net=n, tax_rate=Decimal(rate), tax=t))
        inv.net, inv.tax, inv.total = net, tax, net + tax
    else:
        contract = contract_groups(db, pr)
        done = invoiced_groups(db, pr.id, exclude_id=inv.id)
        for ln in db.scalars(select(InvoiceLine).where(InvoiceLine.invoice_id == inv.id)):
            k = str(ln.tax_rate.normalize())
            c, d = contract.get(k, [ZERO, ZERO]), done.get(k, [ZERO, ZERO])
            if ln.net > c[0] - d[0] + Decimal("0.01") or ln.tax > c[1] - d[1] + Decimal("0.01"):
                raise Validation("Issuing would exceed the uninvoiced contract value", code="over_invoicing")
    invoicing.date_on_issue(db, inv)
    buyer = _buyer(db, inv)
    advance("invoice", inv, "issued", "issue")
    inv.number, inv.issued_by, inv.issued_at = next_number(db, "invoice"), p.id, utcnow()
    org = db.scalar(select(Organization))
    inv.seller = {k: getattr(org, k) for k in ("legal_name", "display_name", "address", "gstin", "phone", "email")}
    inv.buyer = buyer
    db.flush()
    invoicing.follow_contract(db, pr)
    pdf = render_invoice(_invoice_doc(db, inv), document_org(db), draft=False)
    asset = store_generated(db, data=pdf, filename=f"{inv.number}.pdf", project_id=pr.id, created_by=p.id)
    inv.document_media_id, inv.document_sha256 = asset.id, asset.sha256
    audit(db, "invoice.issued", "invoice", inv.id, actor=p, authority=authority, project_id=pr.id, number=inv.number,
          total=inv.total)
    out = invoice_out(db, inv)
    idem_store(db, scope, idempotency_key, jsonable(out))
    db.commit()
    return out


class ReasonIn(BaseModel):
    reason: str = Field(min_length=1, max_length=2000)


@router.post("/invoices/{iid}/cancel")
def cancel_invoice(iid: uuid.UUID, body: ReasonIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    inv, authority = load_scoped(db, p, Invoice, iid, "invoices.manage")
    pr = db.scalar(select(Project).where(Project.id == inv.project_id).with_for_update())
    if inv.auto and inv.status == "draft":
        raise Validation("This draft follows the quotation; change the payment split instead", code="invoice_follows_quotation")
    if inv.credited > 0:
        raise Validation("An invoice with a credit note cannot be cancelled", code="invoice_credited")
    if inv.paid > 0 or db.scalar(select(PaymentAllocation.id).join(Payment, Payment.id == PaymentAllocation.payment_id)
                                 .where(PaymentAllocation.invoice_id == inv.id,
                                        Payment.status.in_(["pending", "verified", "reversal_pending"])).limit(1)):
        raise Validation("Invoices with recorded payments cannot be cancelled; reverse the payments first",
                         code="invoice_has_payments")
    sent = inv.status != "draft"
    if sent:
        ensure_independent(p, inv.issued_by, what="cancelling an issued invoice")
    advance("invoice", inv, "cancelled", "cancel")
    inv.cancelled_by, inv.cancel_reason = p.id, body.reason
    db.flush()
    if sent and pr.accepted_quotation_version_id:
        if inv.auto:
            invoicing.redraft(db, inv)
        invoicing.follow_contract(db, pr)
    audit(db, "invoice.cancelled", "invoice", inv.id, actor=p, authority=authority, project_id=inv.project_id,
          reason=body.reason)
    db.commit()
    return invoice_out(db, inv)


@router.get("/invoices/{iid}/pdf")
def invoice_pdf(iid: uuid.UUID, inline: bool = False, p: Principal = Depends(principal),
                db: Session = Depends(get_db)):
    inv, _ = load_scoped(db, p, Invoice, iid, "invoices.manage", "finance.view", "payments.record", "payments.verify")
    if inv.document_media_id:
        data = get_storage().get(db.get(MediaAsset, inv.document_media_id).storage_key)
        return pdf_response(with_paid_stamp(db, inv, data), f"{inv.number}.pdf", inline)
    org = document_org(db)
    return pdf_response(render_invoice(_invoice_doc(db, inv), org, draft=True), "DRAFT_invoice.pdf", inline)


# ---------------------------------------------------------------- credit notes
READ = ("invoices.manage", "finance.view", "payments.record", "payments.verify")


def _credit_doc(db: Session, c: CreditNote) -> dict:
    inv, pr = db.get(Invoice, c.invoice_id), db.get(Project, c.project_id)
    return {**dump(c), "buyer": inv.buyer, "locale": inv.locale, "invoice_number": inv.number, "invoice_date": inv.invoice_date,
            "project_label": f"{pr.code} · {pr.title}"}


@router.post("/credit-notes/{cid}/issue")
def issue_credit_note(cid: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    """Gives the client back what was invoiced beyond the agreed price. The invoice itself stays as it was sent."""
    c, authority = load_scoped(db, p, CreditNote, cid, "invoices.manage")
    pr = db.scalar(select(Project).where(Project.id == c.project_id).with_for_update())
    db.refresh(c)
    if c.status != "draft":
        raise Validation("This credit note is already issued", code="invalid_state")
    invoicing.follow_contract(db, pr)
    if inspect(c).deleted or inspect(c).detached:
        raise Validation("This credit note is no longer needed", code="invalid_state")
    inv = db.scalar(select(Invoice).where(Invoice.id == c.invoice_id).with_for_update())
    invoicing.settle_credit(db, inv, c.total)
    _refresh_invoice(inv)
    c.status, c.number, c.note_date = "issued", next_number(db, "credit_note"), date.today()
    c.issued_by, c.issued_at = p.id, utcnow()
    db.flush()
    pdf = render_credit_note(_credit_doc(db, c), document_org(db), draft=False)
    asset = store_generated(db, data=pdf, filename=f"{c.number}.pdf", project_id=pr.id, created_by=p.id)
    c.document_media_id, c.document_sha256 = asset.id, asset.sha256
    audit(db, "credit_note.issued", "credit_note", c.id, actor=p, authority=authority, project_id=pr.id, number=c.number,
          total=c.total, invoice=inv.number)
    db.commit()
    return invoice_out(db, inv)


@router.get("/credit-notes/{cid}/pdf")
def credit_note_pdf(cid: uuid.UUID, inline: bool = False, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    c, _ = load_scoped(db, p, CreditNote, cid, *READ)
    if c.document_media_id:
        return pdf_response(get_storage().get(db.get(MediaAsset, c.document_media_id).storage_key), f"{c.number}.pdf", inline)
    org = document_org(db)
    return pdf_response(render_credit_note(_credit_doc(db, c), org, draft=True), "DRAFT_credit_note.pdf", inline)


# ---------------------------------------------------------------- payments
def _norm_ref(ref: str | None) -> str | None:
    return re.sub(r"[^A-Za-z0-9]", "", ref).upper() or None if ref else None


class AllocationIn(BaseModel):
    invoice_id: uuid.UUID
    amount: Decimal = Field(gt=0)


class PaymentIn(BaseModel):
    amount: Decimal = Field(gt=0)
    method: str = Field(pattern="^(cash|upi|bank_transfer|cheque|other)$")
    reference: str | None = Field(default=None, max_length=120)
    paid_on: date
    proof_media_id: uuid.UUID | None = None
    notes: str | None = Field(default=None, max_length=2000)
    allocations: list[AllocationIn] = []


def payments_out(db: Session, rows: list[Payment]) -> list[dict]:
    ids = [x.id for x in rows]
    allocations = group(db, PaymentAllocation.payment_id, ids)
    invoices = load(db, Invoice, (a.invoice_id for xs in allocations.values() for a in xs))
    receipts = group(db, Receipt.payment_id, ids)
    out = []
    for pay in rows:
        allocs = [{"invoice_id": str(a.invoice_id), "invoice_number": invoices[a.invoice_id].number, "amount": str(a.amount)}
                  for a in allocations[pay.id]]
        out.append(dump(pay, allocations=allocs, receipt=dump(receipts[pay.id][0]) if receipts[pay.id] else None,
                        unallocated=str(pay.amount - sum((a.amount for a in allocations[pay.id]), ZERO))))
    return out


def payment_out(db: Session, pay: Payment) -> dict:
    return payments_out(db, [pay])[0]


@router.post("/projects/{pid}/payments", status_code=201)
def record_payment(pid: uuid.UUID, body: PaymentIn, p: Principal = Depends(principal),
                   idempotency_key: str | None = Header(default=None), db: Session = Depends(get_db)):
    """Record a payment the client made outside the app. Stays pending until independently verified."""
    scope = f"{p.id}:payment:{pid}"
    if (prev := idem_lookup(db, scope, idempotency_key)) is not None:
        return prev
    authority = ensure_project(db, p, pid, "payments.record")
    if body.paid_on > date.today():
        raise Validation("Payment date cannot be in the future", {"paid_on": "future"}, code="payment_in_future")
    if body.method != "cash" and not body.reference:
        raise Validation("A reference is required for non-cash payments", {"reference": "required"}, code="reference_required")
    if sum((a.amount for a in body.allocations), ZERO) > body.amount:
        raise Validation("Allocations exceed the payment amount", code="allocation_exceeds_payment")
    if body.proof_media_id and get_or_404(db, MediaAsset, body.proof_media_id).project_id != pid:
        raise Validation("Proof belongs to another project", code="wrong_project")
    norm = _norm_ref(body.reference)
    dup = bool(norm and db.scalar(select(Payment.id).where(Payment.project_id == pid,
                                                           Payment.normalized_reference == norm,
                                                           Payment.status.in_(["pending", "verified"])).limit(1)))
    pay = Payment(project_id=pid, normalized_reference=norm, recorded_by=p.id, duplicate_warning=dup,
                  **body.model_dump(exclude={"allocations"}))
    db.add(pay)
    db.flush()
    for a in body.allocations:
        inv = get_or_404(db, Invoice, a.invoice_id)
        if inv.project_id != pid or inv.status not in ("issued", "partially_paid"):
            raise Validation("Allocate only to issued invoices of this project", code="invalid_allocation")
        if a.amount > inv.payable - inv.paid:
            raise Validation("Allocation exceeds the invoice balance", code="allocation_exceeds_balance")
        db.add(PaymentAllocation(payment_id=pay.id, invoice_id=inv.id, amount=a.amount))
    notify(db, users_with_permission(db, "payments.verify", pid), "payment.recorded", "Payment awaiting verification",
           link=f"/payments/{pay.id}", project_id=pid, exclude=p.id)
    audit(db, "payment.recorded", "payment", pay.id, actor=p, authority=authority, project_id=pid, amount=body.amount,
          method=body.method, duplicate_warning=dup)
    out = payment_out(db, pay)
    idem_store(db, scope, idempotency_key, jsonable(out))
    db.commit()
    return out


@router.get("/projects/{pid}/payments")
def list_payments(pid: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    ensure_project(db, p, pid, "payments.record", "payments.verify", "finance.view")
    return payments_out(db, db.scalars(select(Payment).where(Payment.project_id == pid)
                                       .order_by(Payment.created_at.desc())).all())


@router.get("/payments")
def all_payments(status: str | None = None, params: PageParams = Depends(page_params),
                 p: Principal = Depends(principal), db: Session = Depends(get_db)):
    p.require("payments.record", "payments.verify", "finance.view")
    stmt = select(Payment).where(visible_project_filter(db, p, Payment.project_id)).order_by(Payment.created_at.desc())
    if status:
        stmt = stmt.where(Payment.status.in_(status.split(",")))
    return _labelled(db, paginate(db, stmt, params, bulk=lambda rows: payments_out(db, rows)))


def _refresh_invoice(inv: Invoice) -> None:
    if inv.status == "cancelled":
        return
    if inv.paid >= inv.payable:
        inv.status = "paid"
    elif inv.paid > 0:
        inv.status = "partially_paid"
    else:
        inv.status = "issued"


@router.post("/payments/{pay_id}/verify")
def verify_payment(pay_id: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    pay, authority = load_scoped(db, p, Payment, pay_id, "payments.verify")
    ensure_independent(p, pay.recorded_by, what="this payment")
    pay = db.scalar(select(Payment).where(Payment.id == pay.id).with_for_update())
    if pay.status != "pending":
        raise Validation("Payment is not pending verification", code="invalid_state")
    allocs = db.scalars(select(PaymentAllocation).where(PaymentAllocation.payment_id == pay.id)).all()
    for a in allocs:
        inv = db.scalar(select(Invoice).where(Invoice.id == a.invoice_id).with_for_update())
        if a.amount > inv.payable - inv.paid:
            raise Conflict("allocation_exceeds_balance", "Invoice balance changed; adjust the allocation")
        inv.paid += a.amount
        _refresh_invoice(inv)
    if pay.kind == "refund":
        orig = db.get(Payment, pay.original_payment_id)
        refunded = db.scalar(select(func.coalesce(func.sum(Payment.amount), 0)).where(
            Payment.original_payment_id == orig.id, Payment.kind == "refund", Payment.status == "verified"))
        if refunded + pay.amount > orig.amount:
            raise Validation("Refunds exceed the original payment", code="refund_exceeds")
    advance("payment", pay, "verified", "verify")
    pay.verified_by, pay.verified_at = p.id, utcnow()
    db.flush()
    if pay.kind == "payment":
        pr = db.get(Project, pay.project_id)
        rc = Receipt(project_id=pay.project_id, payment_id=pay.id, number=next_number(db, "receipt"), amount=pay.amount,
                     locale="en")
        db.add(rc)
        db.flush()
        c = db.get(Client, pr.client_id)
        doc = {"number": rc.number, "paid_on": pay.paid_on, "client_name": c.name,
               "project_label": f"{pr.code} · {pr.title}", "method_label": METHOD_LABELS[pay.method],
               "reference": pay.reference, "amount": str(pay.amount), "locale": rc.locale,
               "allocations": [{"invoice_number": db.get(Invoice, a.invoice_id).number, "amount": str(a.amount)}
                               for a in allocs] or [{"invoice_number": "On account", "amount": str(pay.amount)}]}
        pdf = render_receipt(doc, document_org(db))
        rc.document_media_id = store_generated(db, data=pdf, filename=f"{rc.number}.pdf", project_id=pr.id,
                                               created_by=p.id).id
    audit(db, "payment.verified", "payment", pay.id, actor=p, authority=authority, project_id=pay.project_id,
          amount=pay.amount)
    db.commit()
    return payment_out(db, pay)


@router.post("/payments/{pay_id}/reject")
def reject_payment(pay_id: uuid.UUID, body: ReasonIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    pay, authority = load_scoped(db, p, Payment, pay_id, "payments.verify")
    ensure_independent(p, pay.recorded_by, what="this payment")
    advance("payment", pay, "rejected", "reject")
    pay.rejection_reason, pay.verified_by = body.reason, p.id
    audit(db, "payment.rejected", "payment", pay.id, actor=p, authority=authority, project_id=pay.project_id,
          reason=body.reason)
    db.commit()
    return payment_out(db, pay)


@router.post("/payments/{pay_id}/request-reversal")
def request_reversal(pay_id: uuid.UUID, body: ReasonIn, p: Principal = Depends(principal),
                     db: Session = Depends(get_db)):
    pay, authority = load_scoped(db, p, Payment, pay_id, "payments.record", "payments.verify")
    advance("payment", pay, "reversal_pending", "request reversal")
    pay.reversal_reason, pay.reversal_requested_by = body.reason, p.id
    notify(db, users_with_permission(db, "payments.verify", pay.project_id), "payment.reversal_requested",
           "Payment reversal awaiting approval", link=f"/payments/{pay.id}",
           project_id=pay.project_id, exclude=p.id)
    audit(db, "payment.reversal_requested", "payment", pay.id, actor=p, authority=authority,
          project_id=pay.project_id, reason=body.reason)
    db.commit()
    return payment_out(db, pay)


class ReversalDecision(BaseModel):
    approve: bool


@router.post("/payments/{pay_id}/decide-reversal")
def decide_reversal(pay_id: uuid.UUID, body: ReversalDecision, p: Principal = Depends(principal),
                    db: Session = Depends(get_db)):
    pay, authority = load_scoped(db, p, Payment, pay_id, "payments.verify")
    ensure_independent(p, pay.reversal_requested_by, what="this reversal")
    if not body.approve:
        advance("payment", pay, "verified", "keep")
        audit(db, "payment.reversal_declined", "payment", pay.id, actor=p, authority=authority,
              project_id=pay.project_id)
        db.commit()
        return payment_out(db, pay)
    advance("payment", pay, "reversed", "reverse")
    pay.reversal_approved_by = p.id
    for a in db.scalars(select(PaymentAllocation).where(PaymentAllocation.payment_id == pay.id)):
        inv = db.scalar(select(Invoice).where(Invoice.id == a.invoice_id).with_for_update())
        inv.paid -= a.amount
        _refresh_invoice(inv)
    for rc in db.scalars(select(Receipt).where(Receipt.payment_id == pay.id)):
        rc.status = "void"
    audit(db, "payment.reversed", "payment", pay.id, actor=p, authority=authority, project_id=pay.project_id)
    db.commit()
    return payment_out(db, pay)


class RefundIn(BaseModel):
    original_payment_id: uuid.UUID
    amount: Decimal = Field(gt=0)
    method: str = Field(pattern="^(cash|upi|bank_transfer|cheque|other)$")
    reference: str | None = Field(default=None, max_length=120)
    paid_on: date
    notes: str = Field(min_length=1, max_length=2000)
    proof_media_id: uuid.UUID | None = None


@router.post("/projects/{pid}/refunds", status_code=201)
def record_refund(pid: uuid.UUID, body: RefundIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    authority = ensure_project(db, p, pid, "payments.record")
    orig = get_or_404(db, Payment, body.original_payment_id)
    if orig.project_id != pid or orig.status != "verified" or orig.kind != "payment":
        raise Validation("Refunds must reference a verified payment of this project", code="wrong_project")
    allocated = db.scalar(select(func.coalesce(func.sum(PaymentAllocation.amount), 0))
                          .where(PaymentAllocation.payment_id == orig.id))
    if body.amount > orig.amount - allocated:
        raise Validation("Only unallocated credit can be refunded; reverse allocations first", code="refund_exceeds")
    ref = Payment(project_id=pid, kind="refund", original_payment_id=orig.id, recorded_by=p.id,
                  normalized_reference=_norm_ref(body.reference),
                  **body.model_dump(exclude={"original_payment_id"}))
    db.add(ref)
    db.flush()
    audit(db, "refund.recorded", "payment", ref.id, actor=p, authority=authority, project_id=pid, amount=body.amount)
    db.commit()
    return payment_out(db, ref)


@router.get("/receipts/{rid}/pdf")
def receipt_pdf(rid: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    rc, _ = load_scoped(db, p, Receipt, rid, "payments.record", "payments.verify", "finance.view")
    data = get_storage().get(db.get(MediaAsset, rc.document_media_id).storage_key)
    return pdf_response(data, f"{rc.number}.pdf")


# ---------------------------------------------------------------- bills / expenses
BILL_CATEGORIES = {"material", "labour", "transport", "equipment", "consumables", "services", "other"}


def _dedupe_key(vendor: str | None, number: str | None, bill_date, amount) -> str | None:
    if not (vendor and number):
        return None
    v = re.sub(r"[^a-z0-9]", "", vendor.lower())
    n = re.sub(r"[^a-z0-9]", "", number.lower())
    return f"{v}|{n}|{bill_date or ''}|{amount or ''}"[:200]


def _flag_duplicates(db: Session, b: ExpenseBill) -> None:
    flags = []
    if b.content_sha256:
        same_file = db.scalar(select(ExpenseBill.id).where(ExpenseBill.content_sha256 == b.content_sha256,
                                                           ExpenseBill.id != b.id).limit(1))
        if same_file:
            flags.append({"type": "same_file", "bill_id": str(same_file)})
    b.dedupe_key = _dedupe_key(b.vendor_name, b.bill_number, b.bill_date, b.amount)
    if b.vendor_name and b.bill_number:
        vn = re.sub(r"[^a-z0-9]", "", b.vendor_name.lower())
        nn = re.sub(r"[^a-z0-9]", "", b.bill_number.lower())
        same_no = db.scalar(select(ExpenseBill.id).where(ExpenseBill.id != b.id,
                                                         ExpenseBill.dedupe_key.like(f"{vn}|{nn}|%")).limit(1))
        if same_no:
            flags.append({"type": "same_vendor_bill_number", "bill_id": str(same_no)})
    if b.amount and b.bill_date:
        same_amt = db.scalar(select(ExpenseBill.id).where(ExpenseBill.id != b.id, ExpenseBill.amount == b.amount,
                                                          ExpenseBill.bill_date == b.bill_date,
                                                          ExpenseBill.project_id == b.project_id).limit(1))
        if same_amt:
            flags.append({"type": "same_date_amount", "bill_id": str(same_amt)})
    b.duplicate_flags = flags


class BillIn(BaseModel):
    vendor_id: uuid.UUID | None = None
    vendor_name: str | None = Field(default=None, max_length=200)
    bill_number: str | None = Field(default=None, max_length=80)
    bill_date: date | None = None
    subtotal: Decimal | None = Field(default=None, ge=0)
    tax_amount: Decimal | None = Field(default=None, ge=0)
    amount: Decimal | None = Field(default=None, gt=0)
    category: str | None = None
    room_id: uuid.UUID | None = None
    po_id: uuid.UUID | None = None
    notes: str | None = Field(default=None, max_length=4000)


def bills_out(db: Session, rows: list[ExpenseBill]) -> list[dict]:
    jobs = group(db, BillExtractionJob.bill_id, (b.id for b in rows), BillExtractionJob.created_at.desc())
    return [dump(b, extraction=dump(jobs[b.id][0]) if jobs[b.id] else None) for b in rows]


def bill_out(db: Session, b: ExpenseBill) -> dict:
    return bills_out(db, [b])[0]


@router.get("/projects/{pid}/bills")
def list_bills(pid: uuid.UUID, status: str | None = None, p: Principal = Depends(principal),
               db: Session = Depends(get_db)):
    ensure_project(db, p, pid, "bills.submit", "bills.verify", "bills.review", "bills.approve", "finance.view")
    stmt = select(ExpenseBill).where(ExpenseBill.project_id == pid).order_by(ExpenseBill.created_at.desc())
    if not any(p.has(x, pid) for x in ("bills.verify", "bills.review", "bills.approve", "finance.view")):
        stmt = stmt.where(ExpenseBill.submitted_by == p.id)  # workers see only their own bills
    if status:
        stmt = stmt.where(ExpenseBill.status.in_(status.split(",")))
    return bills_out(db, db.scalars(stmt).all())


@router.get("/bills")
def bill_queue(status: str | None = None, params: PageParams = Depends(page_params), p: Principal = Depends(principal),
               db: Session = Depends(get_db)):
    p.require("bills.submit", "bills.verify", "bills.review", "bills.approve", "finance.view")
    stmt = (select(ExpenseBill).where(visible_project_filter(db, p, ExpenseBill.project_id))
            .order_by(ExpenseBill.created_at.desc()))
    if status:
        stmt = stmt.where(ExpenseBill.status.in_(status.split(",")))
    if not any(p.has(x) for x in ("bills.verify", "bills.review", "bills.approve", "finance.view")):
        stmt = stmt.where(ExpenseBill.submitted_by == p.id)  # site staff see their own bills
    page = _labelled(db, paginate(db, stmt, params, bulk=lambda rows: bills_out(db, rows)))
    names = names_of(db, (uuid.UUID(b["submitted_by"]) for b in page["items"] if b["submitted_by"]))
    for b in page["items"]:
        b["submitter_name"] = names.get(uuid.UUID(b["submitted_by"])) if b["submitted_by"] else None
    return page


def _apply_bill(db: Session, b: ExpenseBill, body: BillIn) -> None:
    data = body.model_dump(exclude_unset=True)
    if "category" in data and data["category"] and data["category"] not in BILL_CATEGORIES:
        raise Validation("Unknown category", {"category": data["category"]}, code="unknown_choice")
    if data.get("vendor_id"):
        v = get_or_404(db, Vendor, data["vendor_id"])
        data.setdefault("vendor_name", v.name)
    if data.get("po_id") and get_or_404(db, PurchaseOrder, data["po_id"]).project_id != b.project_id:
        raise Validation("Purchase order belongs to another project", code="wrong_project")
    for k, val in data.items():
        setattr(b, k, val)
    if b.subtotal is not None and b.tax_amount is not None and b.amount is not None:
        if abs(b.subtotal + b.tax_amount - b.amount) > Decimal("1.00"):
            raise Validation("Subtotal plus tax does not match the total", {"amount": "mismatch"},
                             code="bill_arithmetic")
    _flag_duplicates(db, b)


@router.post("/projects/{pid}/bills", status_code=201)
def create_bill(pid: uuid.UUID, body: BillIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    authority = ensure_project(db, p, pid, "bills.submit")
    b = ExpenseBill(project_id=pid, submitted_by=p.id)
    db.add(b)
    db.flush()
    _apply_bill(db, b, body)
    audit(db, "bill.created", "bill", b.id, actor=p, authority=authority, project_id=pid)
    db.commit()
    return bill_out(db, b)


@router.post("/bills/{bid}/original")
async def upload_original(bid: uuid.UUID, file: UploadFile = File(...), p: Principal = Depends(principal),
                          db: Session = Depends(get_db)):
    b, authority = load_scoped(db, p, ExpenseBill, bid, "bills.submit")
    if b.status not in ("draft", "returned") or b.submitted_by != p.id:
        raise Validation("Only the submitter can attach the original to a draft bill", code="not_the_submitter")
    asset = store_upload(db, data=await file.read(), filename=file.filename, kind="bill", project_id=b.project_id,
                         uploaded_by=p.id, preserve_original=True)
    b.original_media_id, b.content_sha256 = asset.id, asset.sha256
    _flag_duplicates(db, b)
    audit(db, "bill.original_uploaded", "bill", b.id, actor=p, authority=authority, project_id=b.project_id)
    db.commit()
    return bill_out(db, b)


@router.post("/bills/{bid}/extract", status_code=202)
def extract(bid: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    """Queue local deterministic extraction. Result is a draft for the person to confirm; never auto-posted."""
    b, authority = load_scoped(db, p, ExpenseBill, bid, "bills.submit", "bills.review")
    if not b.original_media_id:
        raise Validation("Upload the original bill first", code="no_original")
    job = BillExtractionJob(bill_id=b.id, media_id=b.original_media_id, requested_by=p.id)
    db.add(job)
    db.commit()
    enqueue("hyd.services.extraction:run_extraction", str(job.id))
    db.refresh(job)
    return dump(job)


@router.get("/extraction-jobs/{jid}")
def get_job(jid: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    job = get_or_404(db, BillExtractionJob, jid)
    load_scoped(db, p, ExpenseBill, job.bill_id, "bills.submit", "bills.review")
    return dump(job)


@router.patch("/bills/{bid}")
def update_bill(bid: uuid.UUID, body: BillIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    b, authority = load_scoped(db, p, ExpenseBill, bid, "bills.submit", "bills.review")
    if b.status not in ("draft", "returned"):
        raise Validation("Submitted bills cannot be edited; ask the reviewer to return it", code="bill_locked")
    if b.submitted_by != p.id and not p.has("bills.review", b.project_id):
        raise Validation("Only the submitter can edit this bill", code="not_the_submitter")
    _apply_bill(db, b, body)
    audit(db, "bill.updated", "bill", b.id, actor=p, authority=authority, project_id=b.project_id)
    db.commit()
    return bill_out(db, b)


@router.post("/bills/{bid}/submit")
def submit_bill(bid: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    b, authority = load_scoped(db, p, ExpenseBill, bid, "bills.submit")
    missing = {k: "required" for k in ("vendor_name", "bill_date", "amount", "category") if not getattr(b, k)}
    if not b.original_media_id:
        missing["original"] = "attach_original"
    if missing:
        raise Validation("Complete the bill before submitting", missing, code="bill_incomplete")
    advance("bill", b, "submitted", "submit")
    _flag_duplicates(db, b)
    notify(db, users_with_permission(db, "bills.verify", b.project_id), "bill.submitted", "Bill awaiting verification",
           link=f"/bills/{b.id}", project_id=b.project_id, exclude=p.id)
    audit(db, "bill.submitted", "bill", b.id, actor=p, authority=authority, project_id=b.project_id,
          duplicate_flags=b.duplicate_flags)
    db.commit()
    return bill_out(db, b)


@router.post("/bills/{bid}/verify")
def verify_bill(bid: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    """Project-level attribution check (PM/supervisor)."""
    b, authority = load_scoped(db, p, ExpenseBill, bid, "bills.verify")
    ensure_independent(p, b.submitted_by, what="this bill")
    advance("bill", b, "project_verified", "verify")
    b.project_verified_by = p.id
    notify(db, users_with_permission(db, "bills.review", b.project_id), "bill.verified", "Bill ready for accounts review",
           link=f"/bills/{b.id}", project_id=b.project_id, exclude=p.id)
    audit(db, "bill.project_verified", "bill", b.id, actor=p, authority=authority, project_id=b.project_id)
    db.commit()
    return bill_out(db, b)


@router.post("/bills/{bid}/review")
def review_bill(bid: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    b, authority = load_scoped(db, p, ExpenseBill, bid, "bills.review")
    ensure_independent(p, b.submitted_by, what="this bill")
    advance("bill", b, "accounts_reviewed", "review")
    b.accounts_reviewed_by = p.id
    notify(db, users_with_permission(db, "bills.approve", b.project_id), "bill.reviewed", "Bill awaiting approval",
           link=f"/bills/{b.id}", project_id=b.project_id, exclude=p.id)
    audit(db, "bill.accounts_reviewed", "bill", b.id, actor=p, authority=authority, project_id=b.project_id)
    db.commit()
    return bill_out(db, b)


@router.post("/bills/{bid}/approve")
def approve_bill(bid: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    b, authority = load_scoped(db, p, ExpenseBill, bid, "bills.approve")
    ensure_independent(p, b.submitted_by, what="this expense")
    threshold = Decimal(str(setting(db, "approval.bill_threshold") or "0"))
    if b.amount and b.amount > threshold:
        ensure_independent(p, b.accounts_reviewed_by, what="an expense above the approval threshold")
    if b.duplicate_flags and not p.has("estimate.approve", b.project_id):
        raise Validation("Possible duplicate: owner-level approval required", code="duplicate_needs_owner")
    advance("bill", b, "approved", "approve")
    b.approved_by, b.approved_at = p.id, utcnow()
    audit(db, "bill.approved", "bill", b.id, actor=p, authority=authority, project_id=b.project_id, amount=b.amount)
    db.commit()
    return bill_out(db, b)


@router.post("/bills/{bid}/return")
def return_bill(bid: uuid.UUID, body: ReasonIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    b, authority = load_scoped(db, p, ExpenseBill, bid, "bills.verify", "bills.review", "bills.approve")
    advance("bill", b, "returned", "return")
    b.return_reason = body.reason
    notify(db, [b.submitted_by], "bill.returned", "Bill returned for correction", body=body.reason,
           link=f"/bills/{b.id}", project_id=b.project_id)
    audit(db, "bill.returned", "bill", b.id, actor=p, authority=authority, project_id=b.project_id, reason=body.reason)
    db.commit()
    return bill_out(db, b)


@router.post("/bills/{bid}/reject")
def reject_bill(bid: uuid.UUID, body: ReasonIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    b, authority = load_scoped(db, p, ExpenseBill, bid, "bills.approve")
    ensure_independent(p, b.submitted_by, what="this expense")
    advance("bill", b, "rejected", "reject")
    b.return_reason = body.reason
    audit(db, "bill.rejected", "bill", b.id, actor=p, authority=authority, project_id=b.project_id, reason=body.reason)
    db.commit()
    return bill_out(db, b)


@router.post("/bills/{bid}/reverse")
def reverse_bill(bid: uuid.UUID, body: ReasonIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    b, authority = load_scoped(db, p, ExpenseBill, bid, "bills.approve")
    ensure_independent(p, b.submitted_by, b.approved_by, what="reversing this expense")
    if db.scalar(select(VendorPayment.id).where(VendorPayment.bill_id == b.id, VendorPayment.status == "recorded")
                 .limit(1)):
        raise Validation("Reverse the vendor payments first", code="bill_has_payments")
    advance("bill", b, "reversed", "reverse")
    b.reversal_reason, b.reversed_by = body.reason, p.id
    audit(db, "bill.reversed", "bill", b.id, actor=p, authority=authority, project_id=b.project_id, reason=body.reason)
    db.commit()
    return bill_out(db, b)


# ---------------------------------------------------------------- vendor payments
class VendorPaymentIn(BaseModel):
    bill_id: uuid.UUID | None = None
    vendor_id: uuid.UUID | None = None
    amount: Decimal = Field(gt=0)
    method: str = Field(pattern="^(cash|upi|bank_transfer|cheque|other)$")
    reference: str | None = Field(default=None, max_length=120)
    paid_on: date


@router.post("/projects/{pid}/vendor-payments", status_code=201)
def record_vendor_payment(pid: uuid.UUID, body: VendorPaymentIn, p: Principal = Depends(principal),
                          db: Session = Depends(get_db)):
    authority = ensure_project(db, p, pid, "vendorpayments.manage")
    if body.bill_id:
        b = db.scalar(select(ExpenseBill).where(ExpenseBill.id == body.bill_id).with_for_update())
        if b is None or b.project_id != pid:
            raise Validation("Bill not found in this project", code="wrong_project")
        if b.status not in ("approved", "partially_paid"):
            raise Validation("Only approved bills can be paid", code="bill_not_approved")
        ensure_independent(p, b.submitted_by, what="paying this bill")
        if b.paid_amount + body.amount > b.amount:
            raise Validation("Payment exceeds the bill balance", code="overpayment")
        b.paid_amount += body.amount
        target = "paid" if b.paid_amount == b.amount else "partially_paid"
        if b.status != target:
            advance("bill", b, target, "pay")
    vp = VendorPayment(project_id=pid, recorded_by=p.id, **body.model_dump())
    db.add(vp)
    db.flush()
    audit(db, "vendor_payment.recorded", "vendor_payment", vp.id, actor=p, authority=authority, project_id=pid,
          amount=body.amount)
    db.commit()
    return dump(vp)


@router.post("/vendor-payments/{vid}/reverse")
def reverse_vendor_payment(vid: uuid.UUID, body: ReasonIn, p: Principal = Depends(principal),
                           db: Session = Depends(get_db)):
    vp, authority = load_scoped(db, p, VendorPayment, vid, "vendorpayments.manage")
    ensure_independent(p, vp.recorded_by, what="reversing this vendor payment")
    if vp.status != "recorded":
        raise Validation("Already reversed", code="already_reversed")
    vp.status, vp.reversal_reason = "reversed", body.reason
    if vp.bill_id:
        b = db.get(ExpenseBill, vp.bill_id)
        b.paid_amount -= vp.amount
        b.status = "partially_paid" if b.paid_amount > 0 else "approved"
    audit(db, "vendor_payment.reversed", "vendor_payment", vp.id, actor=p, authority=authority,
          project_id=vp.project_id, reason=body.reason)
    db.commit()
    return dump(vp)


@router.get("/projects/{pid}/vendor-payments")
def list_vendor_payments(pid: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    ensure_project(db, p, pid, "vendorpayments.manage", "finance.view")
    return [dump(v) for v in db.scalars(select(VendorPayment).where(VendorPayment.project_id == pid)
                                         .order_by(VendorPayment.paid_on.desc()))]


# ---------------------------------------------------------------- finance summary
def finance_summary(db: Session, pid: uuid.UUID, costs: bool) -> dict:
    from hyd.models import PurchaseOrderLine

    pr = db.get(Project, pid)

    def s(stmt):
        return db.scalar(stmt) or ZERO

    issued = ("issued", "partially_paid", "paid")
    invoiced = s(select(func.sum(Invoice.payable)).where(Invoice.project_id == pid, Invoice.status.in_(issued)))
    collected = s(select(func.sum(Invoice.paid)).where(Invoice.project_id == pid, Invoice.status.in_(issued)))
    verified = s(select(func.sum(Payment.amount)).where(Payment.project_id == pid, Payment.kind == "payment",
                                                        Payment.status == "verified"))
    refunds = s(select(func.sum(Payment.amount)).where(Payment.project_id == pid, Payment.kind == "refund",
                                                       Payment.status == "verified"))
    pending = s(select(func.sum(Payment.amount)).where(Payment.project_id == pid, Payment.status == "pending"))
    overdue = s(select(func.sum(Invoice.payable - Invoice.paid)).where(
        Invoice.project_id == pid, Invoice.status.in_(["issued", "partially_paid"]), Invoice.due_date < date.today()))
    out = {
        "contract_value": str(pr.contract_value), "contract_net": str(pr.contract_net),
        "contract_tax": str(pr.contract_tax), "invoiced": str(invoiced),
        "outstanding_invoiced": str(invoiced - collected), "unbilled_contract": str(pr.contract_value - invoiced),
        "verified_collections": str(verified - refunds), "pending_verification": str(pending),
        "overdue": str(overdue),
    }
    if costs:
        approved_statuses = ("approved", "partially_paid", "paid")
        approved_exp = s(select(func.sum(ExpenseBill.amount)).where(ExpenseBill.project_id == pid,
                                                                    ExpenseBill.status.in_(approved_statuses)))
        vendor_paid = s(select(func.sum(VendorPayment.amount)).where(VendorPayment.project_id == pid,
                                                                     VendorPayment.status == "recorded"))
        # Committed = open PO value not yet covered by an approved bill linked to that PO (no double counting).
        committed = ZERO
        orders = db.scalars(select(PurchaseOrder.id).where(
            PurchaseOrder.project_id == pid,
            PurchaseOrder.status.in_(["approved", "ordered", "partially_received", "received"]))).all()
        po_lines = group(db, PurchaseOrderLine.po_id, orders)
        billed = dict(db.execute(select(ExpenseBill.po_id, func.sum(ExpenseBill.amount)).where(
            ExpenseBill.po_id.in_(orders), ExpenseBill.status.in_(approved_statuses)).group_by(ExpenseBill.po_id)).all())
        for po_id in orders:
            po_value = sum((r2(ln.quantity * ln.rate) for ln in po_lines[po_id]), ZERO)
            committed += max(po_value - (billed.get(po_id) or ZERO), ZERO)
        budget = db.scalar(select(BudgetVersion).where(BudgetVersion.project_id == pid,
                                                       BudgetVersion.status == "approved"))
        budget_total = budget.total if budget else ZERO
        projected = approved_exp + committed
        estimated_to_complete = max(budget_total - projected, ZERO)
        projected_final = projected + estimated_to_complete
        out |= {
            "budget": str(budget_total), "approved_expenses": str(approved_exp), "committed_po": str(committed),
            "vendor_paid": str(vendor_paid), "vendor_outstanding": str(approved_exp - vendor_paid),
            "budget_remaining": str(budget_total - approved_exp - committed),
            "estimated_cost_to_complete": str(estimated_to_complete), "projected_final_cost": str(projected_final),
            "projected_margin": str(pr.contract_net - projected_final),
            "overrun": projected_final > budget_total and budget_total > 0,
        }
    return out


@router.get("/projects/{pid}/finance-summary")
def get_finance_summary(pid: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    ensure_project(db, p, pid, "finance.view", "invoices.manage", "payments.verify")
    return finance_summary(db, pid, p.has("costing.view", pid))


@router.get("/projects/{pid}/expense-breakdown")
def expense_breakdown(pid: uuid.UUID, by: str = "category", p: Principal = Depends(principal),
                      db: Session = Depends(get_db)):
    ensure_project(db, p, pid, "finance.view")
    p.require("costing.view", project_id=pid)
    col = {"category": ExpenseBill.category, "vendor": ExpenseBill.vendor_name,
           "month": func.to_char(ExpenseBill.bill_date, "YYYY-MM")}.get(by)
    if col is None:
        raise Validation("Group by category, vendor or month", code="unknown_choice")
    rows = db.execute(select(col, func.sum(ExpenseBill.amount)).where(
        ExpenseBill.project_id == pid, ExpenseBill.status.in_(["approved", "partially_paid", "paid"]))
        .group_by(col).order_by(func.sum(ExpenseBill.amount).desc())).all()
    return [{"key": k or "-", "amount": str(v)} for k, v in rows]

