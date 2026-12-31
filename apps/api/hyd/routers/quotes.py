"""Client-facing quotation builder, revisions, issue, PDF and acceptance.

Client decisions are exactly APPROVE, REQUEST_CORRECTION and REQUEST_NEW_QUOTATION (see client portal).
There is no rejection action anywhere in this module.
"""

import uuid
from datetime import date, timedelta
from decimal import Decimal

from fastapi import APIRouter, Depends, Header
from fastapi.responses import Response
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from hyd.core.common import (
    PageParams,
    idem_lookup,
    idem_store,
    like,
    next_number,
    notify,
    page_params,
    setting,
    users_with_permission,
)
from hyd.core.deps import (
    Principal,
    audit,
    ensure_project,
    get_or_404,
    load_scoped,
    principal,
    visible_project_filter,
)
from hyd.core.errors import Conflict, Validation
from hyd.core.money import ZERO, LineInput, compute_document, r2
from hyd.core.security import sha256_bytes
from hyd.core.serialize import dump, jsonable
from hyd.core.workflow import advance
from hyd.db import get_db, utcnow
from hyd.models import (
    Baseline,
    Client,
    Enquiry,
    Invoice,
    MeasurementLine,
    MediaAsset,
    Organization,
    PaymentMilestone,
    Project,
    Property,
    Quotation,
    QuotationLine,
    QuotationResponse,
    QuotationVersion,
    SurveyRevision,
    TaxRate,
    TermsItem,
    TermsTemplate,
)
from hyd.services import invoicing
from hyd.services.documents import TermIn, document_org, dump_terms, fill_terms, preset_terms, tax_wording, words_on_tax
from hyd.services.enquiry_flow import visit_counts, visit_out
from hyd.services.lead_quotation import (
    OPEN,
    TO_QUOTE,
    buyer_of,
    follow_quotation,
    latest_visit,
    latest_visits,
    open_quoting,
    site_label,
    visited_rooms,
    win_lead,
)
from hyd.services.media import store_generated
from hyd.services.pdf import render_quotation
from hyd.services.site_location import directions_url
from hyd.services.storage import get_storage

router = APIRouter(tags=["quotations"])
EDITABLE = {"draft"}
UNIT_LABELS = {"sq_ft": "sq ft", "sq_m": "sq m", "running_ft": "rft", "inch": "in", "piece": "pc", "lot": "lot",
               "manual": "unit"}


# ---------------------------------------------------------------- calculation & snapshot
def _tax_rates(db: Session, ids) -> dict:
    ids = {i for i in ids if i}
    rates = {t.id: t for t in db.scalars(select(TaxRate).where(TaxRate.id.in_(ids)))} if ids else {}
    return rates


def compute_version(db: Session, v: QuotationVersion, lines: list[QuotationLine] | None = None,
                    strict: bool = False) -> tuple[dict, list[dict], list[str]]:
    lines = lines if lines is not None else load_lines(db, v.id)
    rates = _tax_rates(db, [ln.tax_rate_id for ln in lines] + [v.fee_tax_rate_id])
    warnings = []
    for t in rates.values():
        if t.status != "approved":
            if strict:
                raise Validation("Only accountant-approved tax rates can be issued", code="tax_not_approved")
            warnings.append(f"Tax rate '{t.name}' is not approved by accounts")
    if v.tax_mode != "none" and any(ln.tax_rate_id is None for ln in lines):
        warnings.append("Some lines have no tax rate selected and will carry no tax")
    if any(ln.rate == 0 for ln in lines):
        warnings.append("Some lines have no price yet")
    if not lines:
        if strict:
            raise Validation("Add at least one line", code="quote_empty")
        return ({"gross": "0", "discount": "0", "fees": "0", "net": "0", "tax": "0", "total": "0",
                 "tax_breakdown": {}, "lines": []}, [], warnings)
    inputs = [LineInput(ln.quantity, ln.rate, ln.discount_percent,
                        rates[ln.tax_rate_id].rate if ln.tax_rate_id in rates else ZERO, ln.tax_rate_id is not None)
              for ln in lines]
    fee_rate = rates[v.fee_tax_rate_id].rate if v.fee_tax_rate_id in rates else ZERO
    try:
        res = compute_document(inputs, tax_mode=v.tax_mode, discount_percent=v.discount_percent,
                               discount_amount=v.discount_amount, fees=v.fees, fee_tax_rate=fee_rate)
    except ValueError as e:
        raise Validation(str(e), code="invalid_amounts") from e
    totals = res.as_dict()
    if res.discount > 0:
        plain = compute_document([LineInput(i.quantity, i.rate, ZERO, i.tax_rate, i.taxable) for i in inputs],
                                 tax_mode=v.tax_mode, fees=v.fees, fee_tax_rate=fee_rate)
        only_percent = v.discount_amount == 0 and not any(i.discount_percent for i in inputs)
        percent = v.discount_percent if only_percent else r2(res.discount * 100 / res.gross)
        # What the client compares: the price before the discount, the discount, and the price to pay.
        totals |= {"original_total": str(plain.total), "discount_percent": f"{percent.normalize():f}",
                   "saved": str(plain.total - res.total)}
    snap = []
    for ln, lr in zip(lines, res.lines, strict=True):
        tr = rates.get(ln.tax_rate_id)
        snap.append({**dump(ln, exclude={"created_at", "updated_at", "row_version", "version_id", "image_media_id"}),
                     "tax_rate": str(tr.rate) if tr else "0", "tax_name": tr.name if tr else None,
                     "unit_label": UNIT_LABELS.get(ln.unit, ln.unit),
                     "computed": {k: str(getattr(lr, k)) for k in ("gross", "line_discount", "doc_discount", "net",
                                                                   "tax", "total")}})
    return totals, snap, warnings


def retotal(db: Session, v: QuotationVersion, *, new_split: bool = False) -> None:
    """After any change to a draft: its totals, and the draft invoices that follow it."""
    db.flush()
    v.totals, lines, _ = compute_version(db, v)
    invoicing.follow_quotation(db, v, db.get(Quotation, v.quotation_id).number, lines, v.totals, new_split=new_split)


def load_lines(db: Session, vid: uuid.UUID) -> list[QuotationLine]:
    return db.scalars(select(QuotationLine).where(QuotationLine.version_id == vid)
                      .order_by(QuotationLine.group_sort, QuotationLine.sort)).all()


def milestones_of(db: Session, vid: uuid.UUID) -> list[PaymentMilestone]:
    return db.scalars(select(PaymentMilestone).where(PaymentMilestone.version_id == vid)
                      .order_by(PaymentMilestone.sort)).all()


def build_snapshot(db: Session, v: QuotationVersion, strict: bool = False) -> dict:
    q = db.get(Quotation, v.quotation_id)
    totals, lines, warnings = compute_version(db, v, strict=strict)
    if words_on_tax(v.terms_list):
        warnings.append("A term mentions tax in its own words; check that it agrees with the GST choice")
    milestones = milestones_of(db, v.id)
    total = Decimal(totals["total"])
    parts = invoicing.split_of(milestones, total, v.locale)
    groups = invoicing.version_groups(lines, totals, v.tax_mode)
    invoicing.share_out(groups, parts)
    rates = sorted({ln["tax_rate"] for ln in lines if Decimal(ln["computed"]["tax"])}, key=Decimal)
    tax = tax_wording(v.locale, v.tax_mode, rates)
    return {
        "number": q.number, "title": q.title, "revision": v.revision, "locale": v.locale, "seller": v.seller,
        "buyer": v.buyer, "site_label": v.site_label, "quote_date": jsonable(v.quote_date),
        "valid_until": jsonable(v.valid_until), "timeline_text": v.timeline_text, "tax_mode": v.tax_mode,
        "show_tax_summary": v.show_tax_summary, "no_tax_reason": v.no_tax_reason,
        "discount_percent": str(v.discount_percent), "discount_amount": str(v.discount_amount), "fees": str(v.fees),
        "fees_label": v.fees_label, "terms": v.terms, "intro": v.intro, "tax_note": tax,
        "terms_list": fill_terms(v.terms_list, tax=tax, client=(v.buyer or {}).get("name")),
        "exclusions": v.exclusions, "warranty_text": v.warranty_text,
        "notes": v.notes, "lines": lines, "totals": totals, "warnings": warnings,
        "milestones": [dump(m, exclude={"created_at", "updated_at", "row_version", "version_id"}) for m in milestones],
        # What each payment comes to, as on the invoices, with the balance the split leaves out.
        "schedule": [{"label": x.label, "percent": f"{(x.gross * 100 / total).quantize(Decimal('0.01')).normalize():f}",
                      "amount": str(x.gross), "due_note": milestones[i].due_note if i < len(milestones) else None,
                      "due_date": jsonable(x.due_date)} for i, x in enumerate(parts)] if milestones and total else [],
    }


def client_safe(snapshot: dict) -> dict:
    """Strip anything internal (none is stored in quotation lines, but keep the guard explicit)."""
    s = {k: v for k, v in snapshot.items() if k not in ("warnings",)}
    s["lines"] = [{k: v for k, v in ln.items() if k not in ("source_measurement_line_id", "image_media_id")} for ln in s["lines"]]
    return s


def version_out(db: Session, v: QuotationVersion) -> dict:
    q = db.get(Quotation, v.quotation_id)
    snap = v.issued_snapshot if v.issued_snapshot else build_snapshot(db, v)
    responses = [dump(r) for r in db.scalars(select(QuotationResponse).where(QuotationResponse.version_id == v.id))]
    return dump(v, exclude={"issued_snapshot"}, number=q.number, title=q.title, snapshot=snap, responses=responses,
                has_pdf=v.document_media_id is not None)


# ---------------------------------------------------------------- series & versions
@router.get("/projects/{pid}/quotations")
def list_quotations(pid: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    ensure_project(db, p, pid, "quote.manage", "quote.issue", "finance.view")
    out = []
    for q in db.scalars(select(Quotation).where(Quotation.project_id == pid).order_by(Quotation.created_at)):
        versions = db.scalars(select(QuotationVersion).where(QuotationVersion.quotation_id == q.id)
                              .order_by(QuotationVersion.revision.desc())).all()
        out.append(dump(q, versions=[{
            "id": str(v.id), "revision": v.revision, "status": v.status,
            "total": (v.issued_snapshot or {}).get("totals", {}).get("total") or v.totals.get("total"),
            "issued_at": jsonable(v.issued_at), "valid_until": jsonable(v.valid_until)} for v in versions]))
    return out


class QuotationIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    terms_template_id: uuid.UUID | None = None
    locale: str = Field(default="en", pattern="^(en|te|hi)$")
    billing: "BillingIn | None" = None


def _seller(db: Session) -> dict:
    org = db.scalar(select(Organization))
    if org is None:
        raise Validation("Configure the organization identity in Settings before preparing quotations",
                         code="organization_missing")
    return {k: getattr(org, k) for k in ("legal_name", "display_name", "address", "gstin", "phone", "email")}


def _buyer(db: Session, pr: Project) -> dict:
    c = db.get(Client, pr.client_id)
    prop = db.get(Property, pr.property_id) if pr.property_id else None
    return buyer_of(c, prop.address if prop else None)


@router.post("/projects/{pid}/quotations", status_code=201)
def create_quotation(pid: uuid.UUID, body: QuotationIn, p: Principal = Depends(principal),
                     db: Session = Depends(get_db)):
    authority = ensure_project(db, p, pid, "quote.manage")
    pr = db.get(Project, pid)
    if pr.accepted_quotation_version_id:
        raise Validation("This project already has an accepted quotation; use a change order", code="already_accepted")
    v = _new_quotation(db, pr, body, p, next_number(db, "quotation"))
    if body.billing:
        _set_billing(db, v, body.billing)
    retotal(db, v)
    audit(db, "quotation.created", "quotation", v.quotation_id, actor=p, authority=authority, project_id=pid)
    follow_quotation(db, pid, p)
    db.commit()
    return version_out(db, v)


def _new_quotation(db: Session, pr: Project, body: QuotationIn, p: Principal, number: str) -> QuotationVersion:
    q = Quotation(project_id=pr.id, number=number, title=body.title, created_by=p.id)
    db.add(q)
    db.flush()
    terms = None
    if body.terms_template_id:
        t = get_or_404(db, TermsTemplate, body.terms_template_id)
        if t.status != "approved":
            raise Validation("Use an approved terms template", code="terms_not_approved")
        terms = t.body
    days = int(setting(db, "quote.default_validity_days") or 30)
    v = QuotationVersion(quotation_id=q.id, project_id=pr.id, revision=1, seller=_seller(db), buyer=_buyer(db, pr),
                         site_label=site_label(pr),
                         quote_date=date.today(), valid_until=date.today() + timedelta(days=days), terms=terms,
                         terms_template_id=body.terms_template_id, locale=body.locale, prepared_by=p.id,
                         terms_list=preset_terms(db, TermsItem.on_quotation, body.locale))
    db.add(v)
    db.flush()
    return v


@router.post("/enquiries/{eid}/quotation", status_code=201)
def quote_lead(eid: uuid.UUID, body: "QuoteLeadIn | None" = None, p: Principal = Depends(principal),
               db: Session = Depends(get_db)):
    """Starts the quotation of a visited lead, with a line for every room measured on site, and its draft invoices."""
    authority = p.require("quote.manage")
    e = get_or_404(db, Enquiry, eid)
    pr, number = open_quoting(db, e, p)
    terms = db.scalar(select(TermsTemplate).where(TermsTemplate.kind == "quotation", TermsTemplate.status == "approved",
                                                  TermsTemplate.locale == "en")
                      .order_by(TermsTemplate.created_at.desc()).limit(1))
    if preset_terms(db, TermsItem.on_quotation, "en"):
        terms = None  # the saved terms take the place of the standard text
    title = " ".join((e.requirements or "").split())[:200] or "Interior works"
    v = _new_quotation(db, pr, QuotationIn(title=title, terms_template_id=terms.id if terms else None), p, number)
    db.add_all(visited_rooms(db, e.id, v.id))
    db.flush()
    if body and body.billing:
        _set_billing(db, v, body.billing)
    retotal(db, v)
    audit(db, "quotation.created", "quotation", v.quotation_id, actor=p, authority=authority, project_id=pr.id,
          enquiry=str(e.id))
    db.commit()
    return version_out(db, v)


@router.get("/enquiries/{eid}/quotation-details")
def lead_details(eid: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    """Everything recorded about a lead that its quotation is based on, read live from the enquiry and its visit."""
    p.require("quote.manage", "quote.issue")
    e = get_or_404(db, Enquiry, eid)
    c = db.get(Client, e.client_id)
    v = latest_visit(db, e.id)
    prop = db.get(Property, e.property_id) if e.property_id else None
    return jsonable({"enquiry_id": e.id, "status": e.status, "ready": e.status in TO_QUOTE,
                     "client": buyer_of(c, None) | {"alt_phone": c.alt_phone},
                     "site_address": e.site_address or (prop.address if prop else None),
                     "directions_url": directions_url(e), "requirements": e.requirements, "preferences": e.preferences,
                     "budget_min": e.budget_min, "budget_max": e.budget_max, "source": e.source,
                     "created_at": e.created_at, "visit": visit_out(db, v, detail=True) if v else None})


@router.get("/quotations")
def all_quotations(q: str | None = None, status: str | None = None, params: PageParams = Depends(page_params),
                   p: Principal = Depends(principal), db: Session = Depends(get_db)):
    """Every lead that has no quotation yet, those ready for one first, and the latest revision of every quotation
    this person may see."""
    p.require("quote.manage", "quote.issue")
    leads = []
    if p.has("quote.manage"):
        waiting = db.execute(select(Enquiry, Client).join(Client, Client.id == Enquiry.client_id)
                             .where(Enquiry.status.in_(OPEN))
                             .order_by(Enquiry.status.in_(TO_QUOTE).desc(), Enquiry.created_at.desc()).limit(300)).all()
        visits = latest_visits(db, [e.id for e, _ in waiting])
        counted = visit_counts(db, list(visits.values()))
        for e, c in waiting:
            photos, rooms = counted[visits[e.id].id] if e.id in visits else (0, 0)
            leads.append({"enquiry_id": e.id, "client_name": c.name, "requirements": e.requirements,
                          "site_address": e.site_address, "status": e.status, "ready": e.status in TO_QUOTE,
                          "rooms": rooms, "photos": photos})
    newest = (select(func.max(QuotationVersion.revision)).where(QuotationVersion.quotation_id == Quotation.id)
              .correlate(Quotation).scalar_subquery())
    mine = visible_project_filter(db, p, Project.id)
    stmt = (select(QuotationVersion, Quotation, Project, Client)
            .join(Quotation, Quotation.id == QuotationVersion.quotation_id)
            .join(Project, Project.id == Quotation.project_id).join(Client, Client.id == Project.client_id)
            .where(QuotationVersion.revision == newest, mine))
    if status:
        stmt = stmt.where(QuotationVersion.status == status)
    if q:
        stmt = stmt.where(or_(*(c.ilike(like(q)) for c in (Quotation.number, Quotation.title, Client.name, Project.title))))
    total = db.scalar(select(func.count()).select_from(stmt.with_only_columns(QuotationVersion.id).subquery()))
    rows = db.execute(stmt.order_by(QuotationVersion.updated_at.desc(), QuotationVersion.id)
                      .limit(params.limit).offset(params.offset)).all()
    invoices = dict(db.execute(select(QuotationVersion.quotation_id, func.count(Invoice.id))
                               .join(Invoice, Invoice.quotation_version_id == QuotationVersion.id)
                               .where(QuotationVersion.quotation_id.in_([quote.id for _, quote, _, _ in rows]),
                                      Invoice.status != "cancelled")
                               .group_by(QuotationVersion.quotation_id)).tuples().all())
    return jsonable({"total": total, "limit": params.limit, "offset": params.offset, "leads": leads, "quotations": [{
        "id": v.id, "number": quote.number, "title": quote.title, "revision": v.revision, "status": v.status,
        "total": (v.issued_snapshot or {}).get("totals", {}).get("total") or v.totals.get("total"),
        "issued_at": v.issued_at, "valid_until": v.valid_until, "client_name": c.name, "project_id": pr.id,
        "project_code": pr.code, "project_title": pr.title, "project_status": pr.status, "enquiry_id": pr.enquiry_id,
        "invoices": invoices.get(quote.id, 0),
    } for v, quote, pr, c in rows]})


@router.get("/quotation-versions/{vid}")
def get_version(vid: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    v, _ = load_scoped(db, p, QuotationVersion, vid, "quote.manage", "quote.issue", "finance.view")
    return version_out(db, v)


class VersionPatch(BaseModel):
    buyer: dict | None = None
    seller: dict | None = None
    site_label: str | None = Field(default=None, max_length=300)
    quote_date: date | None = None
    valid_until: date | None = None
    timeline_text: str | None = Field(default=None, max_length=2000)
    tax_mode: str | None = Field(default=None, pattern="^(exclusive|inclusive|none)$")
    no_tax_reason: str | None = None
    show_tax_summary: bool | None = None
    discount_percent: Decimal | None = Field(default=None, ge=0, le=100)
    discount_amount: Decimal | None = Field(default=None, ge=0)
    fees: Decimal | None = Field(default=None, ge=0)
    fees_label: str | None = Field(default=None, max_length=120)
    fee_tax_rate_id: uuid.UUID | None = None
    terms: str | None = None
    terms_list: list[TermIn] | None = Field(default=None, max_length=40)
    intro: str | None = Field(default=None, max_length=4000)
    terms_template_id: uuid.UUID | None = None
    exclusions: str | None = None
    warranty_text: str | None = None
    notes: str | None = None
    locale: str | None = Field(default=None, pattern="^(en|te|hi)$")
    row_version: int | None = None


def _draft(v: QuotationVersion):
    if v.status not in EDITABLE:
        raise Validation("Only draft revisions can be edited; create a revision", code="quote_frozen")


def _check_version(v, expected: int | None):
    if expected is not None and expected != v.row_version:
        raise Conflict("stale_revision", "This quotation was changed by someone else; reload")


BUYER_KEYS = {"name", "address", "gstin", "phone", "email"}
SELLER_KEYS = {"legal_name", "display_name", "address", "gstin", "phone", "email"}


@router.patch("/quotation-versions/{vid}")
def patch_version(vid: uuid.UUID, body: VersionPatch, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    v, authority = load_scoped(db, p, QuotationVersion, vid, "quote.manage")
    _draft(v)
    data = body.model_dump(exclude_unset=True)
    _check_version(v, data.pop("row_version", None))
    if "buyer" in data:
        data["buyer"] = {k: data["buyer"].get(k) for k in BUYER_KEYS}
    if "seller" in data:
        data["seller"] = {k: data["seller"].get(k) for k in SELLER_KEYS}
    if "terms_list" in data:
        data["terms_list"] = dump_terms(body.terms_list or [])
    if "terms_template_id" in data and data["terms_template_id"]:
        t = get_or_404(db, TermsTemplate, data["terms_template_id"])
        if t.status != "approved":
            raise Validation("Use an approved terms template", code="terms_not_approved")
        data.setdefault("terms", t.body)
    for k, val in data.items():
        setattr(v, k, val)
    retotal(db, v)
    audit(db, "quotation.edited", "quotation_version", v.id, actor=p, authority=authority, project_id=v.project_id,
          fields=sorted(data))
    db.commit()
    return version_out(db, v)


class QLineIn(BaseModel):
    group_name: str = Field(default="General", min_length=1, max_length=120)
    description: str = Field(min_length=1, max_length=4000)
    specification: str | None = Field(default=None, max_length=2000)
    brand: str | None = Field(default=None, max_length=120)
    dimensions: str | None = Field(default=None, max_length=200)
    unit: str = Field(min_length=1, max_length=15)
    quantity: Decimal = Field(gt=0)
    rate: Decimal = Field(ge=0)
    discount_percent: Decimal = Field(default=Decimal("0"), ge=0, le=100)
    tax_rate_id: uuid.UUID | None = None
    source_measurement_line_id: uuid.UUID | None = None
    is_package: bool = False


class LinesIn(BaseModel):
    lines: list[QLineIn]
    row_version: int | None = None


def _write_lines(db: Session, v: QuotationVersion, lines: list[QLineIn]) -> None:
    pkg = [ln for ln in lines if ln.is_package]
    measured = [ln for ln in lines if ln.source_measurement_line_id]
    if pkg and measured:
        raise Validation("A whole-property package cannot be combined with measured BOQ lines (double counting)",
                         code="package_double_count")
    seen = set()
    for ln in measured:
        if ln.source_measurement_line_id in seen:
            raise Validation("The same measurement line is imported twice", code="duplicate_boq_line")
        seen.add(ln.source_measurement_line_id)
    for old in load_lines(db, v.id):
        db.delete(old)
    db.flush()
    groups: dict[str, int] = {}
    for i, ln in enumerate(lines):
        gs = groups.setdefault(ln.group_name, len(groups))
        db.add(QuotationLine(version_id=v.id, group_sort=gs, sort=i, **ln.model_dump()))
    v.pricing_mode = "package" if pkg else "itemized"
    retotal(db, v)


@router.put("/quotation-versions/{vid}/lines")
def put_lines(vid: uuid.UUID, body: LinesIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    """Replace all lines (supports add/remove/reorder of groups and lines in one atomic save)."""
    v, authority = load_scoped(db, p, QuotationVersion, vid, "quote.manage")
    _draft(v)
    _check_version(v, body.row_version)
    _write_lines(db, v, body.lines)
    audit(db, "quotation.lines_saved", "quotation_version", v.id, actor=p, authority=authority,
          project_id=v.project_id, count=len(body.lines))
    db.commit()
    return version_out(db, v)


class ImportBoq(BaseModel):
    survey_id: uuid.UUID
    mode: str = Field(default="replace", pattern="^(replace|append)$")


@router.post("/quotation-versions/{vid}/import-boq")
def import_boq(vid: uuid.UUID, body: ImportBoq, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    v, authority = load_scoped(db, p, QuotationVersion, vid, "quote.manage")
    _draft(v)
    s = get_or_404(db, SurveyRevision, body.survey_id)
    if s.project_id != v.project_id or s.status not in ("verified", "published"):
        raise Validation("Import a verified survey revision of this project", code="survey_not_verified")
    existing = [] if body.mode == "replace" else [QLineIn(**{k: getattr(ln, k) for k in QLineIn.model_fields})
                                                  for ln in load_lines(db, v.id)]
    new = []
    for ln in db.scalars(select(MeasurementLine).where(MeasurementLine.survey_id == s.id)
                         .order_by(MeasurementLine.sort, MeasurementLine.room_name)):
        segs_txt = None
        from hyd.models import MeasurementSegment

        segs = db.scalars(select(MeasurementSegment).where(MeasurementSegment.line_id == ln.id)).all()
        if segs:
            def ftin(ft, inch):
                return f"{(ft or 0):g} ft {(inch or 0):g} in" if inch else f"{(ft or 0):g} ft"
            segs_txt = "; ".join(
                (f"{ftin(sg.length_ft, sg.length_in)} × {ftin(sg.width_ft, sg.width_in)}"
                 if sg.width_ft is not None or sg.width_in is not None else ftin(sg.length_ft, sg.length_in))
                + (f" ×{sg.count:g}" if sg.count != 1 else "") + (" (deduct)" if sg.deduct else "") for sg in segs)
        new.append(QLineIn(group_name=f"{ln.floor + ' · ' if ln.floor else ''}{ln.room_name}",
                           description=ln.description or ln.work_type.replace("_", " ").title(),
                           specification=ln.specification, dimensions=segs_txt, unit=ln.basis,
                           quantity=ln.billable_quantity, rate=ln.selling_rate, source_measurement_line_id=ln.id,
                           tax_rate_id=v.default_tax_rate_id))
    if not new:
        raise Validation("The survey has no measurement lines", code="survey_empty")
    _write_lines(db, v, existing + new)
    v.source_survey_id = s.id
    audit(db, "quotation.boq_imported", "quotation_version", v.id, actor=p, authority=authority,
          project_id=v.project_id, survey=str(s.id), revision=s.revision, lines=len(new))
    db.commit()
    return version_out(db, v)


class PackageIn(BaseModel):
    area: Decimal = Field(gt=0)
    unit: str = Field(default="sq_ft", pattern="^(sq_ft|sq_m)$")
    rate: Decimal = Field(ge=0)
    description: str = Field(min_length=1, max_length=2000)
    tax_rate_id: uuid.UUID | None = None


@router.post("/quotation-versions/{vid}/package")
def set_package(vid: uuid.UUID, body: PackageIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    """Whole-property package (floor area × owner rate). Replaces itemized lines to avoid double counting."""
    v, authority = load_scoped(db, p, QuotationVersion, vid, "quote.manage")
    _draft(v)
    _write_lines(db, v, [QLineIn(group_name="Complete interior package", description=body.description,
                                 unit=body.unit, quantity=body.area, rate=body.rate, tax_rate_id=body.tax_rate_id,
                                 is_package=True)])
    audit(db, "quotation.package_set", "quotation_version", v.id, actor=p, authority=authority,
          project_id=v.project_id, area=body.area, rate=body.rate)
    db.commit()
    return version_out(db, v)


class MilestoneIn(BaseModel):
    label: str = Field(min_length=1, max_length=200)
    percent: Decimal | None = Field(default=None, gt=0, le=100)
    amount: Decimal | None = Field(default=None, gt=0)
    due_note: str | None = Field(default=None, max_length=200)
    due_date: date | None = None


class MilestonesIn(BaseModel):
    milestones: list[MilestoneIn]


@router.put("/quotation-versions/{vid}/milestones")
def put_milestones(vid: uuid.UUID, body: MilestonesIn, p: Principal = Depends(principal),
                   db: Session = Depends(get_db)):
    v, authority = load_scoped(db, p, QuotationVersion, vid, "quote.manage")
    _draft(v)
    _write_split(db, v, body.milestones)
    retotal(db, v, new_split=True)
    audit(db, "quotation.milestones_saved", "quotation_version", v.id, actor=p, authority=authority,
          project_id=v.project_id)
    db.commit()
    return version_out(db, v)


def _write_split(db: Session, v: QuotationVersion, milestones: list[MilestoneIn]) -> None:
    if sum((m.percent or ZERO for m in milestones), ZERO) > 100:
        raise Validation("Milestone percentages exceed 100%", code="milestones_exceed")
    for m in milestones:
        if (m.percent is None) == (m.amount is None):
            raise Validation("Each milestone needs either a percentage or an amount", {"milestones": m.label},
                             code="milestone_amount_needed")
    for old in milestones_of(db, v.id):
        db.delete(old)
    db.flush()
    for i, m in enumerate(milestones):
        db.add(PaymentMilestone(version_id=v.id, sort=i, **m.model_dump()))
    db.flush()


class BillingIn(BaseModel):
    """How the price is billed: with or without GST, and in which payments. The invoices follow it."""

    gst: bool
    prices_include_gst: bool = False
    tax_rate_id: uuid.UUID | None = None  # for every line; left out, the lines keep their own
    no_tax_reason: str | None = Field(default=None, max_length=500)
    milestones: list[MilestoneIn] = Field(max_length=12)
    row_version: int | None = None

    @model_validator(mode="after")
    def _reason(self):
        if not self.gst and not (self.no_tax_reason or "").strip():
            raise ValueError("no_tax_reason")
        return self


class QuoteLeadIn(BaseModel):
    billing: BillingIn | None = None


def _set_billing(db: Session, v: QuotationVersion, b: BillingIn) -> None:
    if b.gst:
        v.tax_mode, v.no_tax_reason = "inclusive" if b.prices_include_gst else "exclusive", None
        if b.tax_rate_id:
            rate = get_or_404(db, TaxRate, b.tax_rate_id)
            if rate.status != "approved":
                raise Validation("Only accountant-approved tax rates can be used", code="tax_not_approved")
            v.default_tax_rate_id = rate.id
            if v.fees:
                v.fee_tax_rate_id = rate.id
            for ln in load_lines(db, v.id):
                ln.tax_rate_id = rate.id
    else:
        v.tax_mode, v.no_tax_reason = "none", b.no_tax_reason.strip()
    _write_split(db, v, b.milestones)


@router.put("/quotation-versions/{vid}/billing")
def put_billing(vid: uuid.UUID, body: BillingIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    v, authority = load_scoped(db, p, QuotationVersion, vid, "quote.manage")
    _draft(v)
    _check_version(v, body.row_version)
    _set_billing(db, v, body)
    retotal(db, v, new_split=True)
    audit(db, "quotation.billing_set", "quotation_version", v.id, actor=p, authority=authority, project_id=v.project_id,
          gst=body.gst, payments=len(body.milestones))
    db.commit()
    return version_out(db, v)


@router.get("/quotation-versions/{vid}/invoices")
def version_invoices(vid: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    """The invoices of this quotation, drafts included, whatever its revision."""
    from hyd.routers.finance import invoices_out

    v, _ = load_scoped(db, p, QuotationVersion, vid, "quote.manage", "quote.issue", "finance.view")
    revisions = select(QuotationVersion.id).where(QuotationVersion.quotation_id == v.quotation_id)
    return invoices_out(db, db.scalars(
        select(Invoice).where(Invoice.quotation_version_id.in_(revisions), Invoice.status != "cancelled")
        .order_by(Invoice.part, Invoice.created_at)).all())


@router.post("/quotation-versions/{vid}/preview")
def preview(vid: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    v, _ = load_scoped(db, p, QuotationVersion, vid, "quote.manage", "quote.issue")
    return build_snapshot(db, v)


# ---------------------------------------------------------------- lifecycle
@router.post("/quotation-versions/{vid}/submit-review")
def submit_review(vid: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    v, authority = load_scoped(db, p, QuotationVersion, vid, "quote.manage")
    build_snapshot(db, v, strict=True)
    advance("quotation", v, "review", "submit for review")
    notify(db, users_with_permission(db, "quote.issue", v.project_id), "quotation.review",
           "Quotation ready for review", link=f"/quotations/{v.id}", project_id=v.project_id, exclude=p.id)
    audit(db, "quotation.submitted_review", "quotation_version", v.id, actor=p, authority=authority,
          project_id=v.project_id)
    db.commit()
    return version_out(db, v)


@router.post("/quotation-versions/{vid}/return-to-draft")
def back_to_draft(vid: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    v, authority = load_scoped(db, p, QuotationVersion, vid, "quote.issue", "quote.manage")
    advance("quotation", v, "draft", "return to draft")
    audit(db, "quotation.returned_to_draft", "quotation_version", v.id, actor=p, authority=authority,
          project_id=v.project_id)
    db.commit()
    return version_out(db, v)


def _validate_issue(v: QuotationVersion, p: Principal) -> None:
    errors = {}
    if not (v.buyer or {}).get("name"):
        errors["buyer.name"] = "required"
    if not (v.seller or {}).get("legal_name"):
        errors["seller.legal_name"] = "required"
    if not v.quote_date:
        errors["quote_date"] = "required"
    if not v.valid_until or (v.quote_date and v.valid_until < v.quote_date):
        errors["valid_until"] = "before_quotation"
    if v.tax_mode == "none":
        if not (v.no_tax_reason or "").strip():
            errors["no_tax_reason"] = "required"
        elif not p.has("tax.configure", v.project_id):
            errors["tax_mode"] = "needs_accounts"
    if errors:
        raise Validation("Complete the quotation before issuing", errors, code="quote_incomplete")


@router.post("/quotation-versions/{vid}/issue")
def issue(vid: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    """Freeze the revision, number it, generate the immutable PDF and make it visible to the client."""
    v, authority = load_scoped(db, p, QuotationVersion, vid, "quote.issue")
    if v.status != "review":
        raise Validation("Submit the draft for review before issuing", code="invalid_state")
    _validate_issue(v, p)
    snap = build_snapshot(db, v, strict=True)
    if Decimal(snap["totals"]["total"]) <= 0:
        raise Validation("The quotation total must be positive", code="quote_zero")
    advance("quotation", v, "issued", "issue")
    snap.pop("warnings", None)
    v.issued_snapshot, v.totals = snap, snap["totals"]
    v.tax_snapshot = [{"line": i, "rate": ln["tax_rate"], "name": ln["tax_name"]} for i, ln in enumerate(snap["lines"])]
    v.issued_by, v.reviewed_by, v.issued_at = p.id, p.id, utcnow()
    org = document_org(db)
    pdf = render_quotation(snap, org, draft=False)
    asset = store_generated(db, data=pdf, filename=f"{snap['number']}_R{v.revision}.pdf", project_id=v.project_id,
                            created_by=p.id)
    v.document_media_id, v.document_sha256 = asset.id, asset.sha256
    for older in db.scalars(select(QuotationVersion).where(QuotationVersion.quotation_id == v.quotation_id,
                                                           QuotationVersion.id != v.id,
                                                           QuotationVersion.status.in_([
                                                               "issued", "correction_requested", "new_requested",
                                                               "expired", "withdrawn"]))):
        older.status = "superseded"
    follow_quotation(db, v.project_id, p, f"{snap['number']} R{v.revision}")
    audit(db, "quotation.issued", "quotation_version", v.id, actor=p, authority=authority, project_id=v.project_id,
          total=snap["totals"]["total"], sha256=asset.sha256)
    db.commit()
    return version_out(db, v)


class ReviseIn(BaseModel):
    discount_percent: Decimal | None = Field(default=None, ge=0, le=100)  # replaces the percentage on the source
    reply: str | None = Field(default=None, max_length=2000)  # shown to the client next to their request


@router.post("/quotation-versions/{vid}/revise", status_code=201)
def revise(vid: uuid.UUID, body: ReviseIn | None = None, p: Principal = Depends(principal),
           db: Session = Depends(get_db)):
    """New editable draft revision. The prior issued snapshot and any client response stay intact."""
    body = body or ReviseIn()
    src, authority = load_scoped(db, p, QuotationVersion, vid, "quote.manage")
    if src.status not in ("issued", "correction_requested", "new_requested", "expired", "withdrawn"):
        raise Validation("Only issued or responded revisions can be revised", code="invalid_state")
    if db.scalar(select(QuotationVersion.id).where(QuotationVersion.quotation_id == src.quotation_id,
                                                   QuotationVersion.status.in_(["draft", "review"]))):
        raise Validation("A draft revision already exists", code="draft_exists")
    n = db.scalar(select(func.max(QuotationVersion.revision)).where(QuotationVersion.quotation_id == src.quotation_id))
    fields = ["seller", "buyer", "site_label", "timeline_text", "tax_mode", "no_tax_reason", "show_tax_summary",
              "discount_percent", "discount_amount", "fees", "fees_label", "fee_tax_rate_id", "terms",
              "terms_template_id", "exclusions", "warranty_text", "notes", "locale", "source_survey_id",
              "pricing_mode", "default_tax_rate_id", "terms_list", "intro"]
    days = int(setting(db, "quote.default_validity_days") or 30)
    v = QuotationVersion(quotation_id=src.quotation_id, project_id=src.project_id, revision=n + 1,
                         previous_version_id=src.id, prepared_by=p.id, quote_date=date.today(),
                         valid_until=date.today() + timedelta(days=days),
                         **{f: getattr(src, f) for f in fields})
    if body.discount_percent is not None:
        v.discount_percent = body.discount_percent
    db.add(v)
    db.flush()
    for ln in load_lines(db, src.id):
        db.add(QuotationLine(version_id=v.id, **{k: getattr(ln, k) for k in QLineIn.model_fields},
                             group_sort=ln.group_sort, sort=ln.sort))
    for m in milestones_of(db, src.id):
        db.add(PaymentMilestone(version_id=v.id, sort=m.sort, label=m.label, percent=m.percent, amount=m.amount,
                                due_note=m.due_note, due_date=m.due_date))
    if src.status == "issued":
        advance("quotation", src, "superseded", "revise")
        src.status_reason = f"Superseded by revision {v.revision}"
    for r in db.scalars(select(QuotationResponse).where(QuotationResponse.version_id == src.id,
                                                        QuotationResponse.handled_at.is_(None))):
        r.handled_by, r.handled_at = p.id, utcnow()
        r.staff_reply = body.reply or r.staff_reply
    retotal(db, v)
    audit(db, "quotation.revised", "quotation_version", v.id, actor=p, authority=authority, project_id=v.project_id,
          source_revision=src.revision, discount_percent=str(v.discount_percent))
    follow_quotation(db, v.project_id, p)
    db.commit()
    return version_out(db, v)


class ReasonIn(BaseModel):
    reason: str = Field(min_length=1, max_length=2000)


@router.post("/quotation-versions/{vid}/withdraw")
def withdraw(vid: uuid.UUID, body: ReasonIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    """Staff withdrawal (distinct from any client action)."""
    v, authority = load_scoped(db, p, QuotationVersion, vid, "quote.issue")
    advance("quotation", v, "withdrawn", "withdraw")
    v.status_reason = body.reason
    latest = db.scalar(select(func.max(QuotationVersion.revision)).where(QuotationVersion.quotation_id == v.quotation_id))
    if v.revision == latest:
        invoicing.drop_drafts(db, v.quotation_id)
    audit(db, "quotation.withdrawn", "quotation_version", v.id, actor=p, authority=authority, project_id=v.project_id,
          reason=body.reason)
    follow_quotation(db, v.project_id, p)
    db.commit()
    return version_out(db, v)


@router.post("/quotation-versions/{vid}/expire")
def expire(vid: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    v, authority = load_scoped(db, p, QuotationVersion, vid, "quote.issue")
    advance("quotation", v, "expired", "expire")
    v.status_reason = "Validity ended"
    audit(db, "quotation.expired", "quotation_version", v.id, actor=p, authority=authority, project_id=v.project_id)
    follow_quotation(db, v.project_id, p)
    db.commit()
    return version_out(db, v)


def accept_version(db: Session, v: QuotationVersion, *, grant_id=None, session_id=None, recorded_by=None,
                   evidence_media_id=None, note=None, confirmation: str | None = None) -> QuotationResponse:
    """Accept an exact issued revision. Validity, staleness and duplicates are enforced here."""
    if v.status != "issued":
        raise Validation("Only the current issued revision can be approved", code="quote_not_approvable")
    if v.valid_until and v.valid_until < date.today():
        raise Validation("This quotation has expired; ask for a new revision", code="quote_expired")
    pr = db.get(Project, v.project_id)
    if pr.accepted_quotation_version_id:
        raise Validation("A quotation is already accepted for this project", code="already_accepted")
    advance("quotation", v, "accepted", "approve")
    v.accepted_at = utcnow()
    resp = QuotationResponse(version_id=v.id, project_id=v.project_id, action="APPROVE", note=note,
                             grant_id=grant_id, client_session_id=session_id, recorded_by=recorded_by,
                             evidence_media_id=evidence_media_id, confirmation_text=confirmation,
                             document_sha256=v.document_sha256)
    db.add(resp)
    totals = v.issued_snapshot["totals"]
    pr.accepted_quotation_version_id = v.id
    pr.contract_net, pr.contract_tax = Decimal(totals["net"]), Decimal(totals["tax"])
    pr.contract_value = pr.contract_net + pr.contract_tax
    n = (db.scalar(select(func.max(Baseline.version)).where(Baseline.project_id == pr.id)) or 0) + 1
    db.add(Baseline(project_id=pr.id, version=n, reason=f"Accepted quotation revision {v.revision}",
                    contract_value=pr.contract_value, target_handover=pr.target_handover,
                    source_type="quotation", source_id=v.id, created_by=recorded_by))
    invoicing.quotation_approved(db, pr, v)
    told = win_lead(db, pr, f"{v.issued_snapshot['number']} approved by the client")
    notify(db, {*users_with_permission(db, "quote.issue", pr.id), *users_with_permission(db, "invoices.manage", pr.id)} - told,
           "quotation.accepted", f"Quotation revision {v.revision} approved", link=f"/quotations/{v.id}",
           project_id=pr.id)
    return resp


class OfflineAcceptance(BaseModel):
    evidence_media_id: uuid.UUID
    note: str | None = Field(default=None, max_length=2000)
    row_version: int


@router.post("/quotation-versions/{vid}/record-acceptance")
def record_acceptance(vid: uuid.UUID, body: OfflineAcceptance, p: Principal = Depends(principal),
                      idempotency_key: str | None = Header(default=None), db: Session = Depends(get_db)):
    scope = f"{p.id}:quote_accept:{vid}"
    if (prev := idem_lookup(db, scope, idempotency_key)) is not None:
        return prev
    v, authority = load_scoped(db, p, QuotationVersion, vid, "quote.issue")
    _check_version(v, body.row_version)
    m = get_or_404(db, MediaAsset, body.evidence_media_id)
    if m.project_id != v.project_id:
        raise Validation("Evidence belongs to another project", code="wrong_project")
    accept_version(db, v, recorded_by=p.id, evidence_media_id=m.id, note=body.note,
                   confirmation="Offline acceptance recorded by staff with attached evidence")
    audit(db, "quotation.offline_acceptance", "quotation_version", v.id, actor=p, authority=authority,
          project_id=v.project_id, evidence=str(m.id))
    out = version_out(db, v)
    idem_store(db, scope, idempotency_key, jsonable(out))
    db.commit()
    return out


def pdf_bytes(db: Session, v: QuotationVersion) -> tuple[bytes, str]:
    q = db.get(Quotation, v.quotation_id)
    name = f"{q.number}_R{v.revision}.pdf"
    if v.document_media_id:
        m = db.get(MediaAsset, v.document_media_id)
        return get_storage().get(m.storage_key), name
    org = document_org(db)
    return render_quotation(build_snapshot(db, v), org, draft=True), f"DRAFT_{name}"


def pdf_response(data: bytes, filename: str, inline: bool = False) -> Response:
    disp = "inline" if inline else "attachment"
    return Response(data, media_type="application/pdf", headers={
        "Content-Disposition": f'{disp}; filename="{filename}"', "Cache-Control": "private, no-store",
        "X-Content-Type-Options": "nosniff"})


@router.get("/quotation-versions/{vid}/pdf")
def quotation_pdf(vid: uuid.UUID, inline: bool = False, p: Principal = Depends(principal),
                  db: Session = Depends(get_db)):
    v, authority = load_scoped(db, p, QuotationVersion, vid, "quote.manage", "quote.issue", "finance.view")
    data, name = pdf_bytes(db, v)
    if v.document_sha256 and sha256_bytes(data) != v.document_sha256:
        raise Conflict("document_integrity", "Stored document failed integrity check")
    audit(db, "quotation.pdf_downloaded", "quotation_version", v.id, actor=p, authority=authority,
          project_id=v.project_id)
    db.commit()
    return pdf_response(data, name, inline)


# ---------------------------------------------------------------- client response inbox
@router.get("/quotation-requests")
def inbox(open_only: bool = True, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    """Discount, correction and new-quotation requests from clients, for the issuer to act on."""
    p.require("quote.manage", "quote.issue")
    return client_requests(db, p, open_only)


def client_requests(db: Session, p: Principal, open_only: bool = True) -> list[dict]:
    stmt = (select(QuotationResponse, QuotationVersion, Quotation, Project, Client)
            .join(QuotationVersion, QuotationVersion.id == QuotationResponse.version_id)
            .join(Quotation, Quotation.id == QuotationVersion.quotation_id)
            .join(Project, Project.id == QuotationResponse.project_id)
            .join(Client, Client.id == Project.client_id)
            .where(QuotationResponse.action != "APPROVE",
                   visible_project_filter(db, p, QuotationResponse.project_id))
            .order_by(QuotationResponse.created_at.desc()).limit(300))
    if open_only:
        stmt = stmt.where(QuotationResponse.handled_at.is_(None))
    return [dump(r, number=q.number, revision=v.revision, version_status=v.status, project_code=pr.code,
                 project_title=pr.title, client_name=c.name, total=v.totals.get("total"),
                 current_discount_percent=v.totals.get("discount_percent"),
                 can_revise=p.has("quote.manage", r.project_id)) for r, v, q, pr, c in db.execute(stmt)]


class HandleIn(BaseModel):
    reply: str | None = Field(default=None, max_length=2000)


@router.post("/quotation-responses/{rid}/acknowledge")
def acknowledge(rid: uuid.UUID, body: HandleIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    r, authority = load_scoped(db, p, QuotationResponse, rid, "quote.manage")
    r.staff_reply = body.reply
    audit(db, "quotation.response_acknowledged", "quotation_response", r.id, actor=p, authority=authority,
          project_id=r.project_id)
    db.commit()
    return dump(r)

