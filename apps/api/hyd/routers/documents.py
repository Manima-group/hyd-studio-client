"""Settings → Documents: the look and wording of quotations and invoices, and the saved terms and conditions."""

import uuid
from datetime import date, timedelta

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from hyd.core.deps import Principal, audit, get_or_404, principal
from hyd.core.serialize import dump
from hyd.db import get_db
from hyd.models import Setting, TermsItem
from hyd.routers.quotes import pdf_response
from hyd.services.documents import TEMPLATE, TEXTS, Template, document_org, tax_wording, template
from hyd.services.pdf import paid_stamp, render_invoice, render_quotation
from hyd.services.pdf_labels import LABELS, label

router = APIRouter(tags=["documents"])
WRITERS = ("quote.manage", "invoices.manage", "admin.settings")


class TemplateIn(Template):
    @field_validator("texts")
    @classmethod
    def _known(cls, v):
        return {loc: {k: str(x).strip()[:2000] for k, x in texts.items() if k in TEXTS and str(x).strip()}
                for loc, texts in v.items() if loc in LABELS}


@router.get("/document-template")
def get_template(p: Principal = Depends(principal), db: Session = Depends(get_db)):
    p.require(*WRITERS)
    return template(db) | {"standard": {loc: {k: label(loc, f"text_{k}") for k in TEXTS} for loc in LABELS}}


@router.put("/document-template")
def put_template(body: TemplateIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    authority = p.require("admin.settings")
    row = db.scalar(select(Setting).where(Setting.key == TEMPLATE))
    if row is None:
        db.add(Setting(key=TEMPLATE, value=body.model_dump()))
    else:
        row.value = body.model_dump()
    audit(db, "setting.updated", "setting", TEMPLATE, actor=p, authority=authority)
    db.commit()
    return get_template(p, db)


@router.post("/document-template/preview")
def preview(body: TemplateIn, kind: str = "quotation", locale: str = "en", p: Principal = Depends(principal),
            db: Session = Depends(get_db)):
    """A made-up document in the template as it stands on the screen, saved or not."""
    p.require("admin.settings")
    org = document_org(db) | {"template": body.model_dump()}
    if not body.show_logo:
        org["logo"] = None
    locale = locale if locale in LABELS else "en"
    today = date.today()
    buyer = {"name": "Sample Client", "address": "Sample Residency, Sample City", "phone": "+91 00000 00000", "gstin": None}
    tax = tax_wording(locale, "exclusive", ["18"])
    chosen = TermsItem.on_invoice if kind == "invoice" else TermsItem.on_quotation
    terms = [{"title": t.title, "body": t.body.replace("{tax}", tax)} for t in db.scalars(
        select(TermsItem).where(TermsItem.active, TermsItem.locale == locale, chosen).order_by(TermsItem.sort))]
    if kind == "invoice":
        inv = {"number": "INV-0000", "label": "Advance", "invoice_date": today, "due_date": today + timedelta(days=7),
               "buyer": buyer,
               "locale": locale, "net": "50000", "tax": "9000", "total": "59000", "paid": "0", "project_label": "Sample flat",
               "quotation_ref": "Q-0000 R1", "tax_note": tax, "terms_list": terms, "payment_instructions": "Bank transfer or UPI",
               "lines": [{"description": "Advance (50%)", "net": "50000", "tax_rate": "18", "tax": "9000"}]}
        pdf = render_invoice(inv, org, draft=False)
        return pdf_response(paid_stamp(pdf, locale, today) if body.paid_stamp else pdf, "sample_invoice.pdf", True)
    line = {"unit": "sq_ft", "unit_label": "sq ft", "specification": None, "brand": None}
    snap = {"number": "Q-0000", "title": "Sample interiors", "revision": 1, "locale": locale, "buyer": buyer,
            "site_label": "Sample flat",
            "quote_date": today, "valid_until": today + timedelta(days=30), "tax_mode": "exclusive", "tax_note": tax,
            "terms_list": terms,
            "lines": [line | {"group_name": "Kitchen", "description": "Base and wall cabinets", "dimensions": "10' x 8'",
                              "quantity": "80",
                              "rate": "1000", "computed": {"gross": "80000"}},
                      line | {"group_name": "Living room", "description": "False ceiling", "dimensions": "20' x 10'",
                              "quantity": "200",
                              "rate": "100", "computed": {"gross": "20000"}}],
            "totals": {"gross": "100000", "discount": "0", "fees": "0", "net": "100000", "tax": "18000", "total": "118000",
                       "tax_breakdown": {"18": "18000"}},
            "schedule": [{"label": "Advance", "percent": "50", "amount": "59000", "due_note": None, "due_date": None},
                         {"label": "On completion", "percent": "50", "amount": "59000", "due_note": None, "due_date": None}]}
    return pdf_response(render_quotation(snap, org, draft=False), "sample_quotation.pdf", True)


# ---------------------------------------------------------------- saved terms and conditions
class SavedTerm(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    body: str = Field(min_length=1, max_length=2000)
    locale: str = Field(default="en", pattern="^(en|te|hi)$")
    on_quotation: bool = True  # ticked from the start on a new quotation
    on_invoice: bool = False


@router.get("/terms-items")
def list_items(p: Principal = Depends(principal), db: Session = Depends(get_db)):
    p.require(*WRITERS)
    return [dump(t) for t in db.scalars(select(TermsItem).where(TermsItem.active).order_by(TermsItem.sort, TermsItem.created_at))]


@router.post("/terms-items", status_code=201)
def add_item(body: SavedTerm, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    authority = p.require(*WRITERS)
    t = TermsItem(**body.model_dump(), sort=(db.scalar(select(func.max(TermsItem.sort))) or 0) + 1)
    db.add(t)
    db.flush()
    audit(db, "terms.created", "terms_item", t.id, actor=p, authority=authority)
    db.commit()
    return dump(t)


@router.patch("/terms-items/{tid}")
def change_item(tid: uuid.UUID, body: SavedTerm, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    """Documents that already use the term keep the wording they have."""
    authority = p.require(*WRITERS)
    t = get_or_404(db, TermsItem, tid)
    for k, v in body.model_dump().items():
        setattr(t, k, v)
    audit(db, "terms.updated", "terms_item", t.id, actor=p, authority=authority)
    db.commit()
    return dump(t)


@router.post("/terms-items/{tid}/remove")
def remove_item(tid: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    authority = p.require(*WRITERS)
    t = get_or_404(db, TermsItem, tid)
    t.active = False
    audit(db, "terms.removed", "terms_item", t.id, actor=p, authority=authority)
    db.commit()
    return dump(t)
