"""Totals across projects for the dashboard, finance and report screens. Each figure is one grouped query.

``within`` limits a project column to the projects whose figures the person may see."""

import uuid
from collections import defaultdict
from collections.abc import Callable
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from hyd.core.bulk import names_of
from hyd.core.common import project_labels
from hyd.core.deps import Principal
from hyd.core.money import ZERO
from hyd.core.workflow import weighted_progress
from hyd.models import AuditEvent, ExpenseBill, Invoice, Payment, Publication, PurchaseOrder, Stage, Task, VendorPayment

ISSUED = ("issued", "partially_paid", "paid")
BILLS_OPEN = ("submitted", "project_verified", "accounts_reviewed", "approved", "partially_paid")
BILL_STAGES = ("submitted", "project_verified", "accounts_reviewed", "approved", "partially_paid", "paid")


def verified_progress(db: Session, ids) -> dict[uuid.UUID, Decimal]:
    """Progress from verified work for many projects at once, as ``compute_progress`` works it out for one."""
    data: dict[uuid.UUID, list] = defaultdict(list)
    verified = func.coalesce(func.sum(Task.weight).filter(Task.status == "verified"), 0)
    for pid, weight, total, done in db.execute(
            select(Stage.project_id, Stage.weight, func.coalesce(func.sum(Task.weight), 0), verified)
            .outerjoin(Task, Task.stage_id == Stage.id).where(Stage.project_id.in_(ids)).group_by(Stage.id)):
        data[pid].append((weight, [(done, True), (total - done, False)] if total else []))
    return {pid: weighted_progress(stages) for pid, stages in data.items()}


def finance_totals(db: Session, within: Callable) -> dict:
    invoiced, paid = db.execute(select(func.coalesce(func.sum(Invoice.payable), 0), func.coalesce(func.sum(Invoice.paid), 0))
                                .where(within(Invoice.project_id), Invoice.status.in_(ISSUED))).one()
    money_in = dict(db.execute(select(Payment.kind, func.sum(Payment.amount)).where(
        within(Payment.project_id), Payment.status == "verified").group_by(Payment.kind)).tuples().all())
    bills = {s: (n, total) for s, n, total in db.execute(
        select(ExpenseBill.status, func.count(), func.coalesce(func.sum(ExpenseBill.amount - ExpenseBill.paid_amount), 0))
        .where(within(ExpenseBill.project_id), ExpenseBill.status.in_(BILLS_OPEN)).group_by(ExpenseBill.status))}
    vendor_paid = db.scalar(select(func.coalesce(func.sum(VendorPayment.amount), 0)).where(
        within(VendorPayment.project_id), VendorPayment.status == "recorded"))
    return {
        "invoiced": invoiced, "received": money_in.get("payment", ZERO) - money_in.get("refund", ZERO),
        "outstanding": invoiced - paid, "vendor_paid": vendor_paid,
        "vendor_to_pay": sum((bills[s][1] for s in ("approved", "partially_paid") if s in bills), ZERO),
        "bills_open": sum(n for n, _ in bills.values()), "bills_open_amount": sum((t for _, t in bills.values()), ZERO),
    }


def bills_by_stage(db: Session, within: Callable) -> list[dict]:
    totals = dict(db.execute(select(ExpenseBill.status, func.sum(ExpenseBill.amount)).where(
        within(ExpenseBill.project_id), ExpenseBill.status.in_(BILL_STAGES)).group_by(ExpenseBill.status)).tuples().all())
    return [{"status": s, "amount": totals[s]} for s in BILL_STAGES if totals.get(s)]


def site_totals(db: Session, within: Callable) -> dict:
    return {
        "materials_on_the_way": db.scalar(select(func.count()).select_from(PurchaseOrder).where(
            within(PurchaseOrder.project_id), PurchaseOrder.status.in_(["ordered", "partially_received"]))),
        "photos_shared_week": db.scalar(select(func.count()).select_from(Publication).where(
            within(Publication.project_id), Publication.kind == "photo", Publication.status == "published",
            Publication.published_at >= date.today() - timedelta(days=7))),
    }


def recent_activity(db: Session, p: Principal, limit: int = 6) -> list[dict]:
    """The latest entries of the audit trail: all of them for those who may read it, their own for everyone else."""
    stmt = select(AuditEvent).where(AuditEvent.action.not_like("auth.%"), AuditEvent.action.not_in(["report.run"]))
    if not p.has("admin.audit"):
        stmt = stmt.where(AuditEvent.actor_user_id == p.id)
    events = db.scalars(stmt.order_by(AuditEvent.id.desc()).limit(limit)).all()
    names = names_of(db, (e.actor_user_id for e in events))
    labels = project_labels(db, (e.project_id for e in events if e.project_id))
    return [{"id": e.id, "at": e.at, "action": e.action, "actor_name": names.get(e.actor_user_id),
             "by_client": e.actor_grant_id is not None, "project_id": e.project_id,
             **labels.get(e.project_id, {"project_code": None, "project_title": None})} for e in events]
