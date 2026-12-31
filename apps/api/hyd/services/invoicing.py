"""Invoices that follow the quotation.

A quotation has draft invoices from the start, one for each part of its payment split. They are rewritten with every
change to it, and can be sent once the client has approved it. From then on the agreed price changes only through change
orders, and the drafts that are left share what is not invoiced yet.

An invoice the client already has is never rewritten. When the price drops below what was invoiced, credit notes are
drafted for the difference, and somebody has to look at them and issue them.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from hyd.core.bulk import group
from hyd.core.common import notify, setting, users_with_permission
from hyd.core.errors import Validation
from hyd.core.money import HUNDRED, ZERO, r2
from hyd.models import (
    ChangeOrder,
    ChangeOrderLine,
    Client,
    CreditNote,
    Invoice,
    InvoiceLine,
    Payment,
    PaymentAllocation,
    PaymentMilestone,
    Project,
    QuotationVersion,
    TaxRate,
    TermsItem,
)
from hyd.services.documents import preset_terms
from hyd.services.pdf_labels import label

SENT = ("issued", "partially_paid", "paid")
Groups = dict[str, list[Decimal]]  # {tax rate: [net, tax]}


# ---------------------------------------------------------------- amounts by tax rate
def _add(groups: Groups, rate: Decimal, net: Decimal, tax: Decimal) -> None:
    g = groups.setdefault(str(rate.normalize()), [ZERO, ZERO])
    g[0] += net
    g[1] += tax


def _gross(groups: Groups) -> Decimal:
    return sum((n + t for n, t in groups.values()), ZERO)


def version_groups(lines: list[dict], totals: dict, tax_mode: str) -> Groups:
    """The price of a quotation, from its snapshot. Without GST the rates chosen on the lines do not count."""
    groups: Groups = {}
    line_tax = ZERO
    for ln in lines:
        c = ln["computed"]
        _add(groups, ZERO if tax_mode == "none" else Decimal(ln["tax_rate"]), Decimal(c["net"]), Decimal(c["tax"]))
        line_tax += Decimal(c["tax"])
    fees = Decimal(totals.get("fees", "0"))
    if fees:
        fee_tax = Decimal(totals["tax"]) - line_tax
        _add(groups, (fee_tax * 100 / fees).quantize(Decimal("0.01")), fees, fee_tax)
    return groups


def contract_groups(db: Session, pr: Project) -> Groups:
    """The accepted quotation plus the applied change orders."""
    snap = db.get(QuotationVersion, pr.accepted_quotation_version_id).issued_snapshot
    groups = version_groups(snap["lines"], snap["totals"], snap["tax_mode"])
    for co, ln, rate in db.execute(
            select(ChangeOrder, ChangeOrderLine, TaxRate.rate)
            .join(ChangeOrderLine, ChangeOrderLine.change_order_id == ChangeOrder.id)
            .outerjoin(TaxRate, TaxRate.id == ChangeOrderLine.tax_rate_id)
            .where(ChangeOrder.project_id == pr.id, ChangeOrder.status == "applied")):
        sign, rate, net = -1 if co.kind == "reduction" else 1, rate or ZERO, r2(ln.quantity * ln.rate)
        _add(groups, rate, sign * net, sign * r2(net * rate / HUNDRED))
    return groups


def invoiced_groups(db: Session, pid: uuid.UUID, exclude_id: uuid.UUID | None = None) -> Groups:
    """What the client was invoiced, less what was credited."""
    out: Groups = {}
    for ln in db.scalars(select(InvoiceLine).join(Invoice, Invoice.id == InvoiceLine.invoice_id).where(
            Invoice.project_id == pid, Invoice.status.in_(SENT), Invoice.id != exclude_id if exclude_id else True)):
        _add(out, ln.tax_rate, ln.net, ln.tax)
    for lines in db.scalars(select(CreditNote.lines).where(CreditNote.project_id == pid, CreditNote.status == "issued")):
        for x in lines:
            _add(out, Decimal(x["tax_rate"]), -Decimal(x["net"]), -Decimal(x["tax"]))
    return out


def uninvoiced_groups(db: Session, pr: Project) -> Groups:
    left = contract_groups(db, pr)
    for rate, (net, tax) in invoiced_groups(db, pr.id).items():
        _add(left, Decimal(rate), -net, -tax)
    return left


# ---------------------------------------------------------------- the payment split
@dataclass
class Part:
    """One payment: a share of what the split covers, or a fixed amount including tax."""

    label: str
    percent: Decimal | None = None
    amount: Decimal | None = None
    due_date: date | None = None
    kind: str = "milestone"
    lines: list[tuple[Decimal, Decimal, Decimal]] = field(default_factory=list)  # (tax rate, net, tax)

    @property
    def gross(self) -> Decimal:
        return sum((n + t for _, n, t in self.lines), ZERO)


def share_out(groups: Groups, parts: Sequence[Part]) -> None:
    """Splits the amounts over the parts so that together they are exactly the whole. Fixed amounts come first, and the
    percentages share the rest in proportion."""
    total = left = _gross(groups)
    gross = [ZERO] * len(parts)
    for i, p in enumerate(parts):
        if p.amount is not None:
            gross[i] = min(p.amount, left)
            left -= gross[i]
    flexible = [i for i, p in enumerate(parts) if p.amount is None]
    weight = sum((parts[i].percent or ZERO for i in flexible), ZERO)
    rest = left
    for i in flexible:
        gross[i] = r2(left * parts[i].percent / weight) if weight else r2(left / len(flexible))
        rest -= gross[i]
    gross[flexible[-1] if flexible else -1] += rest
    open_ = {k: list(v) for k, v in groups.items()}
    for i, p in enumerate(parts):
        p.lines = []
        last = i == len(parts) - 1
        for k, (net, tax) in groups.items():
            share = gross[i] / total if total else ZERO
            n, t = open_[k] if last else (r2(net * share), r2(tax * share))
            p.lines.append((Decimal(k), n, t))
        diff = gross[i] - sum((n + t for _, n, t in p.lines), ZERO)
        if diff and p.lines and not last:  # paise lost in rounding, so that a fixed amount is met exactly
            k, n, t = p.lines[0]
            p.lines[0] = (k, n + diff, t)
        for k, n, t in p.lines:
            o = open_[str(k.normalize())]
            o[0] -= n
            o[1] -= t


def split_of(milestones: Sequence[PaymentMilestone], total: Decimal, locale: str) -> list[Part]:
    """The parts a quotation asks for. What its split leaves out is added as a last payment."""
    parts = [Part(m.label, percent=m.percent, amount=m.amount, due_date=m.due_date) for m in milestones]
    if not parts:
        return [Part(label(locale, "full_payment"), percent=HUNDRED, kind="final")]
    for p in parts:
        if p.percent is not None and any(x.amount is not None for x in parts):  # a percentage is of the whole price
            p.amount, p.percent = r2(total * p.percent / HUNDRED), None
    percent = sum((p.percent or ZERO for p in parts), ZERO)
    amount = sum((p.amount or ZERO for p in parts), ZERO)
    if (parts[0].amount is None and percent < HUNDRED) or (parts[0].amount is not None and amount < total):
        parts.append(Part(label(locale, "balance_payment"), percent=HUNDRED - percent if parts[0].amount is None else HUNDRED))
    if len(parts) > 1:
        parts[0].kind, parts[-1].kind = "advance", "final"
    else:
        parts[0].kind = "final"
    return parts


# ---------------------------------------------------------------- writing the drafts
def _drafts(db: Session, *where) -> list[Invoice]:
    return list(db.scalars(select(Invoice).where(Invoice.auto.is_(True), Invoice.status == "draft", *where)
                           .order_by(Invoice.part, Invoice.created_at)))


def _of_quotation(quotation_id: uuid.UUID):
    return Invoice.quotation_version_id.in_(select(QuotationVersion.id).where(QuotationVersion.quotation_id == quotation_id))


def _price(db: Session, inv: Invoice, lines: list[tuple[Decimal, Decimal, Decimal]], reference: str) -> None:
    for old in db.scalars(select(InvoiceLine).where(InvoiceLine.invoice_id == inv.id)):
        db.delete(old)
    for rate, net, tax in lines:
        if net or tax:
            db.add(InvoiceLine(invoice_id=inv.id, description=f"{inv.label} — {reference}", net=net, tax_rate=rate, tax=tax))
    inv.net = sum((n for _, n, _ in lines), ZERO)
    inv.tax = sum((t for _, _, t in lines), ZERO)
    inv.total = inv.net + inv.tax


def _new_draft(db: Session, v: QuotationVersion, part: int, p: Part) -> Invoice:
    return Invoice(project_id=v.project_id, quotation_version_id=v.id, auto=True, part=part, kind=p.kind, label=p.label,
                   percent=p.percent, fixed_amount=p.amount, due_date=p.due_date, locale=v.locale, net=ZERO, tax=ZERO, total=ZERO,
                   own_fields=[], prepared_by=v.prepared_by, terms_list=preset_terms(db, TermsItem.on_invoice, v.locale),
                   payment_instructions=setting(db, "invoice.payment_instructions") or None)


def _write(db: Session, v: QuotationVersion, reference: str, have: list[Invoice], parts: list[Part],
           first: int = 0) -> list[Invoice]:
    """Makes the drafts equal to the parts, keeping the ones there are, with what people set on them."""
    for extra in have[len(parts):]:
        db.delete(extra)
    out = have[:len(parts)]
    for i, p in enumerate(parts):
        if i == len(out):
            inv = _new_draft(db, v, first + i, p)
            db.add(inv)
            db.flush()
            out.append(inv)
        inv = out[i]
        inv.quotation_version_id, inv.part, inv.kind = v.id, first + i, p.kind
        inv.percent, inv.fixed_amount = p.percent, p.amount
        for name, value in (("label", p.label), ("due_date", p.due_date), ("locale", v.locale)):
            if name not in inv.own_fields:
                setattr(inv, name, value)
        _price(db, inv, p.lines, reference)
    db.flush()
    return out


def follow_quotation(db: Session, v: QuotationVersion, number: str, lines: list[dict], totals: dict, *,
                     new_split: bool = False) -> None:
    """Brings the drafts of a quotation that is not approved yet in line with its latest revision."""
    groups = version_groups(lines, totals, v.tax_mode)
    milestones = db.scalars(select(PaymentMilestone).where(PaymentMilestone.version_id == v.id)
                            .order_by(PaymentMilestone.sort)).all()
    parts = split_of(milestones, _gross(groups), v.locale)
    share_out(groups, parts)
    have = _drafts(db, _of_quotation(v.quotation_id))
    if new_split:  # names and dates belong to the parts, and these are other parts
        for inv in have:
            inv.own_fields = [f for f in inv.own_fields if f not in ("label", "due_date")]
    _write(db, v, f"{number} R{v.revision}", have, parts)


def drop_drafts(db: Session, quotation_id: uuid.UUID) -> None:
    """The quotation was taken back, so there is nothing to invoice for it."""
    for inv in _drafts(db, _of_quotation(quotation_id)):
        db.delete(inv)
    db.flush()


def quotation_approved(db: Session, pr: Project, v: QuotationVersion) -> None:
    """The drafts can be sent now. Those of other quotations for the same project are dropped."""
    for inv in _drafts(db, Invoice.project_id == pr.id):
        if db.get(QuotationVersion, inv.quotation_version_id).quotation_id != v.quotation_id:
            db.delete(inv)
    snap = v.issued_snapshot
    follow_quotation(db, v, snap["number"], snap["lines"], snap["totals"])
    first = db.scalar(select(Invoice).where(Invoice.project_id == pr.id, Invoice.auto.is_(True), Invoice.status == "draft")
                      .order_by(Invoice.part).limit(1))
    if first:
        notify(db, users_with_permission(db, "invoices.manage", pr.id), "invoice.ready", "Invoice ready to send",
               body=first.label, link=f"/invoices/{first.id}", project_id=pr.id)


def follow_contract(db: Session, pr: Project, reason: str | None = None) -> None:
    """Shares what is not invoiced yet over the drafts that are left. Call it with the project row locked."""
    v = db.get(QuotationVersion, pr.accepted_quotation_version_id)
    reference = f"{v.issued_snapshot['number']} R{v.revision}"
    left = uninvoiced_groups(db, pr)
    total = _gross(left)
    have = _drafts(db, Invoice.project_id == pr.id)
    if total <= 0:
        for inv in have:
            db.delete(inv)
        db.flush()
        _credit(db, pr, {k: [-n, -t] for k, (n, t) in left.items()}, reason)
        return
    _credit(db, pr, {}, None)
    if have:
        first = have[0].part
        parts = [Part(i.label, percent=i.percent, amount=i.fixed_amount, due_date=i.due_date, kind=i.kind) for i in have]
    else:  # everything was invoiced, and then more work was agreed
        last = db.scalar(select(func.max(Invoice.part)).where(Invoice.project_id == pr.id, Invoice.auto.is_(True)))
        if last is None:  # agreed before invoices were automatic: made by hand, until somebody sets a payment split
            return
        first = last + 1
        parts = [Part(label(v.locale, "additional_work"), percent=share_of(total, pr), kind="progress")]
    share_out(left, parts)
    places = [i.part for i in have]
    for inv, place in zip(_write(db, v, reference, have, parts, first), places, strict=False):
        inv.part = place
    db.flush()


def share_of(amount: Decimal, pr: Project) -> Decimal:
    """An amount as a percentage of the agreed price, for the split."""
    whole = pr.contract_value or amount
    return max((amount * 100 / whole).quantize(Decimal("0.001")), Decimal("0.001"))


def split_rest(db: Session, pr: Project, parts: list[Part]) -> None:
    """Another payment split for what is not invoiced yet. Percentages are of that rest, and all of it must be covered."""
    left = uninvoiced_groups(db, pr)
    total = _gross(left)
    if total <= 0:
        raise Validation("The agreed price is fully invoiced", code="fully_invoiced")
    covered = sum((p.amount if p.amount is not None else r2(total * p.percent / HUNDRED) for p in parts), ZERO)
    if abs(covered - total) > 1:
        raise Validation("The parts must add up to the amount that is not invoiced yet", {"parts": "total"}, code="split_total")
    for i, p in enumerate(parts):
        p.kind = "final" if i == len(parts) - 1 else "milestone"
        if p.percent is not None:
            p.percent = max((p.percent * total / (pr.contract_value or total)).quantize(Decimal("0.001")), Decimal("0.001"))
    share_out(left, parts)
    v = db.get(QuotationVersion, pr.accepted_quotation_version_id)
    have = _drafts(db, Invoice.project_id == pr.id)
    for inv in have:
        inv.own_fields = [f for f in inv.own_fields if f not in ("label", "due_date")]
    sent = db.scalar(select(func.max(Invoice.part)).where(Invoice.project_id == pr.id, Invoice.status.in_(SENT)))
    _write(db, v, f"{v.issued_snapshot['number']} R{v.revision}", have, parts, 0 if sent is None else sent + 1)


def redraft(db: Session, inv: Invoice) -> None:
    """A sent invoice was cancelled, so its part of the split is to be invoiced again."""
    db.add(Invoice(**{f: getattr(inv, f) for f in (
        "project_id", "quotation_version_id", "auto", "part", "kind", "label", "percent", "fixed_amount", "locale",
        "notes", "terms_list",
        "payment_instructions", "prepared_by")}, own_fields=["label"], net=ZERO, tax=ZERO, total=ZERO))
    db.flush()


# ---------------------------------------------------------------- credit notes
def _credit(db: Session, pr: Project, over: Groups, reason: str | None) -> None:
    """Drafts credit notes for what was invoiced beyond the agreed price, on the latest invoices first."""
    drafts = {c.invoice_id: c for c in db.scalars(select(CreditNote).where(CreditNote.project_id == pr.id,
                                                                          CreditNote.status == "draft"))}
    left = _gross(over)
    parts, invoices = [], []
    if left > 0:
        for inv in db.scalars(select(Invoice).where(Invoice.project_id == pr.id, Invoice.status.in_(SENT), Invoice.payable > 0)
                              .order_by(Invoice.issued_at.desc())):
            take = min(left, inv.payable)
            parts.append(Part(inv.label, amount=take))
            invoices.append(inv)
            left -= take
            if left <= 0:
                break
        share_out(over, parts)
    fresh = None
    for inv, p in zip(invoices, parts, strict=True):
        c = drafts.pop(inv.id, None)
        if c is None:
            c = fresh = CreditNote(project_id=pr.id, invoice_id=inv.id, reason=reason or "Change to the agreed price")
            db.add(c)
        c.reason = reason or c.reason
        c.net, c.tax = sum((n for _, n, _ in p.lines), ZERO), sum((t for _, _, t in p.lines), ZERO)
        c.total = c.net + c.tax
        c.lines = [{"tax_rate": str(k), "net": str(n), "tax": str(t)} for k, n, t in p.lines if n or t]
    for c in drafts.values():
        db.delete(c)
    db.flush()
    if fresh:
        notify(db, users_with_permission(db, "invoices.manage", pr.id), "credit_note.to_issue", "Credit note to check and issue",
               body=fresh.reason, link=f"/credit-notes/{fresh.id}", project_id=pr.id)


def settle_credit(db: Session, inv: Invoice, amount: Decimal) -> None:
    """Takes a credit off what the client owes. Money already received beyond that is freed from the invoice, so that it
    can be refunded."""
    excess = inv.paid + inv.credited + amount - inv.total
    if excess > 0:
        for a in db.scalars(select(PaymentAllocation).join(Payment, Payment.id == PaymentAllocation.payment_id).where(
                PaymentAllocation.invoice_id == inv.id, Payment.status.in_(["verified", "reversal_pending"]))
                .order_by(Payment.paid_on.desc(), Payment.created_at.desc())):
            cut = min(a.amount, excess)
            excess -= cut
            inv.paid -= cut
            if cut == a.amount:
                db.delete(a)
            else:
                a.amount -= cut
            if excess <= 0:
                break
    inv.credited += amount


# ---------------------------------------------------------------- what goes on the document
def buyer_of_invoice(inv: Invoice, v: QuotationVersion, c: Client) -> dict:
    """As on the quotation, completed from the client's record, unless it was changed on the invoice itself."""
    if inv.status != "draft" or "buyer" in inv.own_fields:
        return inv.buyer
    q = (v.issued_snapshot or {}).get("buyer") or v.buyer or {}
    return {"name": q.get("name") or c.name, "address": q.get("address") or c.billing_address, "gstin": q.get("gstin") or c.gstin}


def date_on_issue(db: Session, inv: Invoice) -> None:
    """A draft may leave its dates open until it is sent."""
    inv.invoice_date = inv.invoice_date or date.today()
    if inv.due_date is None:
        inv.due_date = inv.invoice_date + timedelta(days=int(setting(db, "invoice.default_due_days") or 0))
    if inv.due_date < inv.invoice_date:
        if "due_date" in inv.own_fields:
            raise Validation("The due date is before the invoice date", {"due_date": "before_invoice"}, code="due_before_invoice")
        inv.due_date = inv.invoice_date


def credit_notes_of(db: Session, invoice_ids) -> dict[uuid.UUID, list[CreditNote]]:
    return group(db, CreditNote.invoice_id, invoice_ids, CreditNote.created_at)
