"""How quotations and invoices look and what they say, as the owner set it up under Settings → Documents.

Everything here is about drafts and new documents. A document that was sent is a stored PDF and does not change, except
that a copy of an invoice carries a PAID stamp once it is fully paid.
"""

from __future__ import annotations

import io
import re
import uuid
from datetime import date
from functools import lru_cache

from PIL import Image
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from hyd.core.common import setting
from hyd.core.serialize import dump
from hyd.models import Invoice, MediaAsset, Organization, Payment, PaymentAllocation, TermsItem
from hyd.services.pdf import paid_stamp, qty
from hyd.services.pdf_labels import label
from hyd.services.storage import get_storage

TEMPLATE = "document.template"
TEXTS = ("greeting", "quotation_intro", "invoice_intro", "quotation_closing", "invoice_closing", "sign_off")
COLOR = "^#[0-9a-fA-F]{6}$"
TAX_WORDS = re.compile(r"\b(gst|cgst|sgst|igst|tax|taxes)\b", re.IGNORECASE)


class Template(BaseModel):
    main_color: str = Field(default="#1F3864", pattern=COLOR)
    accent_color: str = Field(default="#2E74B5", pattern=COLOR)
    show_logo: bool = True
    signatory_name: str = Field(default="", max_length=120)
    signatory_title: str = Field(default="", max_length=120)
    signature: bool = True  # the name in handwriting above the printed one
    extra_contact: str = Field(default="", max_length=200)
    client_signature: bool = True  # a line for the client to sign the quotation
    paid_stamp: bool = True
    texts: dict[str, dict[str, str]] = {}  # {language: {text: wording}}; what is left out has a standard wording


def template(db: Session) -> dict:
    return Template(**(setting(db, TEMPLATE) or {})).model_dump()


def document_org(db: Session) -> dict:
    """The sender of a document, with its logo and the template."""
    o = db.scalar(select(Organization))
    org = dump(o, configured=True) if o else {"configured": False, "display_name": "", "legal_name": ""}
    t = template(db)
    logo = None
    if t["show_logo"] and org.get("logo_media_id"):
        logo = _logo(db.get(MediaAsset, uuid.UUID(org["logo_media_id"])).storage_key)
    return org | {"template": t, "logo": logo}


@lru_cache(maxsize=4)
def _logo(storage_key: str) -> bytes | None:
    """Small enough not to slow down every document. A file that cannot be read leaves the document without a logo."""
    try:
        im = Image.open(io.BytesIO(get_storage().get(storage_key)))
        im.thumbnail((600, 600))
        out = io.BytesIO()
        im.convert("RGBA").save(out, "PNG")
        return out.getvalue()
    except (OSError, ValueError):
        return None


# ---------------------------------------------------------------- terms and conditions
def tax_wording(locale: str, tax_mode: str, rates: list[str]) -> str:
    """One sentence on GST, the same wherever the document mentions it."""
    if tax_mode == "none" or not rates:
        return label(locale, "tax_none")
    key = "tax_inside" if tax_mode == "inclusive" else "tax_added"
    return label(locale, key).replace("{rate}", " + ".join(f"{qty(r)}%" for r in rates))


def preset_terms(db: Session, column, locale: str) -> list[dict]:
    """The saved terms that are ticked from the start on a new quotation or invoice."""
    return [as_term(t) for t in db.scalars(select(TermsItem).where(TermsItem.active, column, TermsItem.locale == locale)
                                           .order_by(TermsItem.sort, TermsItem.created_at))]


def as_term(t: TermsItem) -> dict:
    return {"id": str(t.id), "title": t.title, "body": t.body}


def fill_terms(terms: list[dict], **words: str) -> list[dict]:
    return [{"title": t["title"], "body": fill(t["body"], **words)} for t in terms or []]


def fill(text: str, **words: str) -> str:
    for k, v in words.items():
        text = text.replace(f"{{{k}}}", v or "")
    return text


def words_on_tax(terms: list[dict]) -> bool:
    """A term speaks of tax in fixed words, which may not agree with the GST choice."""
    return any("{tax}" not in t["body"] and TAX_WORDS.search(f"{t['title']} {t['body']}") for t in terms or [])


class TermIn(BaseModel):
    id: uuid.UUID | None = None  # the saved term it was picked from
    title: str = Field(min_length=1, max_length=120)
    body: str = Field(min_length=1, max_length=2000)


def dump_terms(terms: list[TermIn]) -> list[dict]:
    return [t.model_dump(mode="json") for t in terms]


# ---------------------------------------------------------------- paid
def with_paid_stamp(db: Session, inv: Invoice, pdf: bytes) -> bytes:
    """The invoice as it was sent, stamped once everything on it is received. The stored document stays untouched."""
    if inv.status != "paid" or inv.paid <= 0 or not template(db)["paid_stamp"]:
        return pdf
    on: date | None = db.scalar(
        select(func.max(Payment.paid_on)).join(PaymentAllocation, PaymentAllocation.payment_id == Payment.id)
        .where(PaymentAllocation.invoice_id == inv.id, Payment.status.in_(["verified", "reversal_pending"])))
    return paid_stamp(pdf, inv.locale, on)
