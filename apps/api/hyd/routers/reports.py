"""Dashboard metrics, the personal approvals queue and permission-filtered reports with CSV export."""

import csv
import io
import uuid
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from sqlalchemy import and_, exists, false, func, or_, select, true
from sqlalchemy.orm import Session, aliased

from hyd.config import get_settings
from hyd.core.bulk import group, once, read_memo
from hyd.core.common import project_labels
from hyd.core.deps import Principal, audit, member_project_ids, principal, visible_project_filter
from hyd.core.errors import NotFound, Validation
from hyd.core.serialize import jsonable
from hyd.db import get_db
from hyd.models import (
    AttendanceEvent,
    AttendanceException,
    AttendanceSession,
    ChangeOrder,
    Client,
    CreditNote,
    DailyReport,
    DecisionRequest,
    DesignVersion,
    Enquiry,
    EstimateVersion,
    ExpenseBill,
    Invoice,
    Material,
    MaterialRequest,
    MaterialRequestLine,
    Payment,
    Project,
    Publication,
    PurchaseOrder,
    QuotationResponse,
    QuotationVersion,
    ServiceTicket,
    SiteVisit,
    Snag,
    StockMovement,
    SurveyRevision,
    Task,
    User,
    Vendor,
    WarrantyItem,
    WorkUpdate,
)
from hyd.routers.finance import finance_summary
from hyd.routers.quotes import client_requests
from hyd.services.documents import document_org
from hyd.services.enquiry_flow import PRIORITY_RANK, TODO_VISIT, approvers, day_bounds, visit_order, visits_out
from hyd.services.lead_quotation import TO_QUOTE
from hyd.services.material_requests import WAITING, request_approvers
from hyd.services.overview import finance_totals, recent_activity, site_totals, verified_progress
from hyd.services.pdf import render_report
from hyd.services.site_location import directions_url

router = APIRouter(tags=["reports"])


def _today_bounds() -> tuple[datetime, datetime]:
    tz = ZoneInfo(get_settings().timezone)
    start = datetime.combine(date.today(), time.min, tzinfo=tz)
    return start, start + timedelta(days=1)


def _scoped_projects(db: Session, p: Principal, perm: str | None = None) -> list[uuid.UUID]:
    """Visible projects where the principal holds ``perm`` (globally or by project grant)."""
    if p.has("projects.all"):
        ids = once(db, "project_ids", lambda: list(db.scalars(select(Project.id))))
    else:
        ids = list(member_project_ids(db, p))
    return [i for i in ids if perm is None or p.has(perm, i)]


def _in_scope(db: Session, p: Principal, perm: str | None, column):
    """``column in (_scoped_projects)``, without listing every project for people who see them all. None: no project."""
    if p.has("projects.all") and not p.project_denies and (perm is None or perm in p.permissions):
        return true()
    ids = _scoped_projects(db, p, perm)
    return column.in_(ids) if ids else None


def scope(db: Session, p: Principal, perm: str) -> Callable:
    """``_in_scope`` for one permission, to hand to totals that read several tables."""
    def within(column):
        found = _in_scope(db, p, perm, column)
        return false() if found is None else found
    return within


# ---------------------------------------------------------------- dashboard
def _my_running_tasks(p: Principal):
    """Tasks of a project that was cancelled, archived or handed over are no longer work for anybody."""
    return and_(Task.assignee_id == p.id, Task.project_id.not_in(
        select(Project.id).where(Project.status.in_(["cancelled", "archived", "handed_over"]))))


def _todo_today(db: Session, p: Principal) -> dict:
    """One priority list for the day: the person's own site visits and tasks, including anything overdue."""
    end = day_bounds()[1]
    today = day_bounds()[0].date()
    mine = select(SiteVisit).where(SiteVisit.assigned_user_id == p.id, SiteVisit.status.in_(TODO_VISIT))
    todo = []
    due_visits = db.scalars(mine.where(or_(SiteVisit.scheduled_at < end, SiteVisit.status == "in_progress"))).all()
    for v, out in zip(due_visits, visits_out(db, due_visits), strict=True):
        todo.append({"kind": "visit", "id": out["id"], "title": out["client_name"], "detail": out["address"],
                     "directions_url": out["directions_url"],
                     "at": v.scheduled_at, "due": None, "priority": v.priority, "status": v.status,
                     "overdue": out["overdue"], "_rank": (PRIORITY_RANK[v.priority], v.scheduled_at.timestamp())})
    due = func.coalesce(Task.revised_due, Task.planned_due)
    tasks = db.execute(select(Task, Project, due).join(Project, Project.id == Task.project_id).where(
        _my_running_tasks(p), Task.status.not_in(["verified", "submitted"]), due <= today))
    for task, project, due_on in tasks:
        late = due_on < today
        todo.append({"kind": "task", "id": task.id, "title": task.title, "detail": project.title,
                     "directions_url": directions_url(project), "at": None, "due": due_on,
                     "priority": "high" if late else "normal", "status": task.status, "overdue": late,
                     "_rank": (PRIORITY_RANK["high" if late else "normal"],
                               datetime.combine(due_on, time.max, tzinfo=end.tzinfo).timestamp())})
    todo.sort(key=lambda x: x.pop("_rank"))
    upcoming = db.scalars(mine.where(SiteVisit.status == "scheduled", SiteVisit.scheduled_at >= end,
                                     SiteVisit.scheduled_at < end + timedelta(days=7)).order_by(SiteVisit.scheduled_at))
    return {"todo": todo, "upcoming_visits": visits_out(db, upcoming.all())}


def _visits_overview(db: Session) -> dict:
    """For enquiry managers: today's visits across the team, and visited leads that need a decision."""
    start, end = day_bounds()
    today = db.scalars(select(SiteVisit).where(
        SiteVisit.enquiry_id.is_not(None), SiteVisit.status != "cancelled",
        or_(and_(SiteVisit.scheduled_at >= start, SiteVisit.scheduled_at < end),
            SiteVisit.status.in_(["in_progress", "submitted"]),
            and_(SiteVisit.status == "scheduled", SiteVisit.scheduled_at < start))).order_by(*visit_order()).limit(50))
    latest = (select(SiteVisit.id).where(SiteVisit.enquiry_id == Enquiry.id, SiteVisit.status == "completed")
              .order_by(SiteVisit.closed_at.desc()).limit(1).correlate(Enquiry).scalar_subquery())
    visited = db.scalars(select(SiteVisit).join(Enquiry, Enquiry.id == SiteVisit.enquiry_id).where(
        Enquiry.status == "site_visit_completed", SiteVisit.id == latest).order_by(SiteVisit.closed_at.desc()).limit(20))
    return {"today": visits_out(db, today.all()), "to_decide": visits_out(db, visited.all())}


RUNNING = ("mobilizing", "active", "quality_inspection", "handover_ready")
DASHBOARD_PROJECTS = 100


def _projects_overview(db: Session, p: Principal, today: date) -> dict:
    """Counts over every project, and the open ones to show: those due first. Handed over projects are on their own page."""
    due = func.coalesce(Project.revised_handover, Project.target_handover)
    late_tasks = (select(Task.project_id, func.count().label("n")).where(
        Task.status != "verified", func.coalesce(Task.revised_due, Task.planned_due) < today)
        .group_by(Task.project_id).subquery())
    overdue = func.coalesce(late_tasks.c.n, 0)
    delayed = func.coalesce(or_(and_(due < today, Project.status != "handed_over"), overdue > 0), false())
    mine = and_(visible_project_filter(db, p, Project.id), Project.status.not_in(["archived", "cancelled", "quoting"]))
    running, behind = db.execute(select(func.count().filter(Project.status.in_(RUNNING)), func.count().filter(delayed))
                                 .select_from(Project).outerjoin(late_tasks, late_tasks.c.project_id == Project.id)
                                 .where(mine)).one()
    rows = db.execute(select(Project, Client.name, due, overdue, delayed)
                      .join(Client, Client.id == Project.client_id)
                      .outerjoin(late_tasks, late_tasks.c.project_id == Project.id)
                      .where(mine, Project.status != "handed_over")
                      .order_by(Project.target_handover.nulls_last(), Project.code).limit(DASHBOARD_PROJECTS)).all()
    done = verified_progress(db, [row[0].id for row in rows])
    return {"projects": [{"id": pr.id, "code": pr.code, "title": pr.title, "status": pr.status,
                          "client_name": client, "progress": done.get(pr.id, 0), "handover": handover, "overdue_tasks": n,
                          "delayed": late} for pr, client, handover, n, late in rows],
            "metrics": {"active_projects": running, "delayed_projects": behind}}


@router.get("/dashboard")
def dashboard(p: Principal = Depends(principal), db: Session = Depends(get_db)):
    with read_memo(db):
        return _dashboard(db, p)


def _dashboard(db: Session, p: Principal) -> dict:
    today = date.today()
    out: dict = _projects_overview(db, p, today)
    if p.has("crm.manage"):
        out["metrics"]["open_enquiries"] = db.scalar(select(func.count()).select_from(Enquiry).where(
            Enquiry.status.not_in(["converted", "lost", "cancelled"])))
        start, end = _today_bounds()
        out["metrics"]["followups_due"] = db.scalar(select(func.count()).select_from(Enquiry).where(
            Enquiry.status.not_in(["converted", "lost", "cancelled"]), Enquiry.next_followup_at < end))
        out["visits"] = _visits_overview(db)
    if _scoped_projects(db, p, "finance.view"):
        recv = db.execute(select(func.coalesce(func.sum(Invoice.payable - Invoice.paid), 0),
                                 func.coalesce(func.sum(Invoice.payable - Invoice.paid).filter(Invoice.due_date < today), 0))
                          .where(_in_scope(db, p, "finance.view", Invoice.project_id),
                                 Invoice.status.in_(["issued", "partially_paid"]))).one()
        month_start = today.replace(day=1)
        collected = db.scalar(select(func.coalesce(func.sum(Payment.amount), 0)).where(
            _in_scope(db, p, "finance.view", Payment.project_id), Payment.kind == "payment", Payment.status == "verified",
            Payment.paid_on >= month_start))
        pending = db.scalar(select(func.count()).select_from(Payment).where(
            _in_scope(db, p, "finance.view", Payment.project_id), Payment.status == "pending"))
        contract = db.scalar(select(func.coalesce(func.sum(Project.contract_value), 0)).where(
            _in_scope(db, p, "finance.view", Project.id), Project.status.not_in(["cancelled", "archived"])))
        out["finance"] = {"outstanding": recv[0], "overdue": recv[1], "collected_this_month": collected,
                          "payments_pending_verification": pending, "contract_value": contract,
                          **finance_totals(db, scope(db, p, "finance.view"))}
    if _scoped_projects(db, p, "attendance.review"):
        start, end = _today_bounds()
        out["attendance"] = {
            "checked_in_now": db.scalar(select(func.count()).select_from(AttendanceSession).where(
                _in_scope(db, p, "attendance.review", AttendanceSession.project_id), AttendanceSession.status == "open")),
            "sessions_today": db.scalar(select(func.count()).select_from(AttendanceSession).where(
                _in_scope(db, p, "attendance.review", AttendanceSession.project_id), AttendanceSession.started_at >= start,
                AttendanceSession.started_at < end)),
            "open_exceptions": db.scalar(select(func.count()).select_from(AttendanceException).where(
                _in_scope(db, p, "attendance.review", AttendanceException.project_id), AttendanceException.status == "open")),
        }
    if _scoped_projects(db, p, "quote.manage") or _scoped_projects(db, p, "quote.issue"):
        out["quotation_requests"] = client_requests(db, p)
    if _scoped_projects(db, p, "materials.request"):
        out["site"] = site_totals(db, scope(db, p, "materials.request"))
    out["activity"] = recent_activity(db, p)
    out["my"] = {
        "tasks_open": db.scalar(select(func.count()).select_from(Task).where(
            _my_running_tasks(p), Task.status.not_in(["verified"]))),
        "tasks_overdue": db.scalar(select(func.count()).select_from(Task).where(
            _my_running_tasks(p), Task.status != "verified",
            func.coalesce(Task.revised_due, Task.planned_due) < today)),
        "approvals": len(approvals_queue(db, p)),
        **_todo_today(db, p),
    }
    return jsonable(out)


# ---------------------------------------------------------------- approvals queue
# Amounts that everybody who is asked to decide on such a record may see.
NO_PROJECT = {"project_code": None, "project_title": None}
WITH_AMOUNT = ("bill", "payment", "payment_reversal", "purchase_order")


@dataclass(frozen=True)
class Queued:
    """One kind of record waiting for a decision, and who may take it."""

    perm: str
    model: type
    waiting: Any
    kind: str
    label: Callable
    link: Callable
    actors: tuple = ()  # segregation of duties: these people are never asked to decide on it
    sender: str | None = None  # who sent it, when that is not the first of ``actors``
    deciders: Callable | None = None  # exactly who may decide, when it depends on the record

    def item(self, obj) -> dict:
        return {"kind": self.kind, "id": str(obj.id), "record": str(obj.id), "project_id": str(obj.project_id),
                "title": self.label(obj), "link": self.link(obj), "since": obj.created_at, "status": getattr(obj, "status", None),
                "amount": getattr(obj, "amount", None) or getattr(obj, "total", None) if self.kind in WITH_AMOUNT else None}


def _request_label(o: QuotationResponse) -> str:
    asked = o.requested_discount_percent
    return f"{asked.normalize():f}% discount" if asked is not None else o.action.replace("_", " ").title()


def _bill_label(o: ExpenseBill) -> str:
    return " · ".join(x for x in (o.bill_number, o.notes or o.vendor_name) if x)[:120] or "Bill"


QUEUES = [
    Queued("tasks.verify", WorkUpdate, WorkUpdate.decision == "pending", "work_update",
           lambda o: "Work update to verify", lambda o: f"/tasks/{o.task_id}", ("submitted_by", "on_behalf_of")),
    Queued("survey.verify", SurveyRevision, SurveyRevision.status == "submitted", "survey",
           lambda o: f"Measurements revision {o.revision}", lambda o: f"/surveys/{o.id}", ("submitted_by",)),
    Queued("estimate.approve", EstimateVersion, EstimateVersion.status == "submitted", "estimate",
           lambda o: f"Estimate v{o.version}", lambda o: f"/estimates/{o.id}", ("submitted_by",)),
    Queued("quote.issue", QuotationVersion, QuotationVersion.status == "review", "quotation",
           lambda o: f"Quotation revision {o.revision}", lambda o: f"/quotations/{o.id}", ("prepared_by",)),
    Queued("quote.manage", QuotationResponse, and_(QuotationResponse.action != "APPROVE",
                                                         QuotationResponse.handled_at.is_(None)),
           "quotation_request", _request_label, lambda o: f"/quotation-requests/{o.id}"),
    Queued("design.publish", DesignVersion, DesignVersion.status == "review", "design",
           lambda o: f"Design v{o.version}", lambda o: f"/designs/{o.id}", ("created_by",)),
    Queued("changeorder.approve", ChangeOrder, ChangeOrder.status == "impact_estimated", "change_order",
           lambda o: f"{o.number} · {o.title}", lambda o: f"/change-orders/{o.id}",
           ("requested_by", "estimated_by")),
    Queued("materials.approve", MaterialRequest, MaterialRequest.status.in_(WAITING),
           "material_request", lambda o: f"{o.number}", lambda o: f"/materials/requests/{o.id}",
           ("requested_by",), deciders=request_approvers),
    Queued("materials.approve", PurchaseOrder, PurchaseOrder.status == "draft", "purchase_order",
           lambda o: f"{o.number}", lambda o: f"/purchase-orders/{o.id}", ("created_by",)),
    Queued("bills.verify", ExpenseBill, ExpenseBill.status == "submitted", "bill",
           _bill_label, lambda o: f"/bills/{o.id}",
           ("submitted_by",)),
    Queued("bills.review", ExpenseBill, ExpenseBill.status == "project_verified", "bill",
           _bill_label, lambda o: f"/bills/{o.id}",
           ("submitted_by", "project_verified_by")),
    Queued("bills.approve", ExpenseBill, ExpenseBill.status == "accounts_reviewed", "bill",
           _bill_label, lambda o: f"/bills/{o.id}",
           ("submitted_by", "accounts_reviewed_by")),
    Queued("payments.verify", Payment, Payment.status == "pending", "payment",
           lambda o: o.reference or o.method.replace("_", " ").capitalize(), lambda o: f"/payments/{o.id}", ("recorded_by",)),
    Queued("payments.verify", Payment, Payment.status == "reversal_pending", "payment_reversal",
           lambda o: o.reference or o.method.replace("_", " ").capitalize(), lambda o: f"/payments/{o.id}",
           ("recorded_by", "reversal_requested_by"), "reversal_requested_by"),
    Queued("attendance.review", AttendanceException, AttendanceException.status == "open",
           "attendance_exception", lambda o: f"Attendance: {o.kind.replace('_', ' ')}",
           lambda o: f"/attendance/exceptions/{o.id}", ("user_id",)),
    Queued("updates.publish", Publication, Publication.status == "pending", "publication",
           lambda o: o.title or "Client update", lambda o: f"/publications/{o.id}", (), "requested_by"),
    Queued("updates.publish", DailyReport, DailyReport.status == "submitted", "daily_report",
           lambda o: f"Daily report {o.report_date}", lambda o: f"/daily-reports/{o.id}",
           ("author_id",)),
    Queued("quality.verify", Snag, Snag.status == "corrected", "snag",
           lambda o: f"Snag: {o.defect_type}", lambda o: f"/snags/{o.id}", ("corrected_by",)),
]


def _visit_items(db: Session, visits: list[SiteVisit]) -> list[dict]:
    return [{"kind": "site_visit", "id": v["id"], "project_id": v["project_id"],
             "title": f"{v['client_name']} · {v['assignee_name']}",
             "link": f"/visits/{v['id']}", "since": row.submitted_at, "status": row.status, "amount": None}
            for row, v in zip(visits, visits_out(db, visits), strict=True)]


def _submitted_visits(db: Session) -> list[SiteVisit]:
    return list(db.scalars(select(SiteVisit).where(SiteVisit.status == "submitted").order_by(SiteVisit.submitted_at)))


def approvals_queue(db: Session, p: Principal) -> list[dict]:
    """What waits for this person's decision."""
    items: list[dict] = []
    for q in QUEUES:
        scope = _in_scope(db, p, q.perm, q.model.project_id)
        if scope is not None:
            rows = db.scalars(select(q.model).where(scope, q.waiting).order_by(q.model.created_at).limit(200))
            items += [q.item(o) for o in rows if (
                p.id in q.deciders(db, o) if q.deciders else not any(getattr(o, c, None) == p.id for c in q.actors))]
    if p.has("visits.approve") or p.has("crm.manage") or p.has("projects.manage"):
        items += _visit_items(db, [v for v in _submitted_visits(db) if p.id in approvers(db, v)])
    items.sort(key=lambda x: x["since"])
    return items


def sent_queue(db: Session, p: Principal) -> list[dict]:
    """What this person sent and is still waiting on."""
    items: list[dict] = []
    for q in QUEUES:
        sender = q.sender or (q.actors[0] if q.actors else None)
        scope = _in_scope(db, p, None, q.model.project_id)
        if scope is not None and sender:
            items += [q.item(o) for o in db.scalars(select(q.model).where(
                scope, q.waiting, getattr(q.model, sender) == p.id)
                .order_by(q.model.created_at).limit(200))]
    items += _visit_items(db, [v for v in _submitted_visits(db)
                               if v.assigned_user_id == p.id and p.id not in approvers(db, v)])
    items.sort(key=lambda x: x["since"], reverse=True)
    return items


def _describe(db: Session, items: list[dict]) -> None:
    """Says what a record is about, where its number alone would not: the task, the materials, the person."""
    by_kind: dict[str, dict[uuid.UUID, dict]] = {}
    for i in items:
        if i.get("record"):
            by_kind.setdefault(i["kind"], {})[uuid.UUID(i.pop("record"))] = i

    def about(kind: str) -> dict[uuid.UUID, dict]:
        return by_kind.get(kind, {})

    if about("work_update"):
        for uid, title, name in db.execute(select(WorkUpdate.id, Task.title, User.display_name)
                                           .join(Task, Task.id == WorkUpdate.task_id)
                                           .join(User, User.id == func.coalesce(WorkUpdate.on_behalf_of, WorkUpdate.submitted_by))
                                           .where(WorkUpdate.id.in_(about("work_update")))):
            about("work_update")[uid]["title"] = f"{title} · {name}"
    if about("material_request"):
        for rid, lines in group(db, MaterialRequestLine.request_id, about("material_request"), MaterialRequestLine.id).items():
            first = lines[0]
            more = f" + {len(lines) - 1}" if len(lines) > 1 else ""
            about("material_request")[rid]["title"] = f"{first.description} · {first.quantity.normalize():f} {first.unit}{more}"
    if about("attendance_exception"):
        far = (select(func.max(AttendanceEvent.distance_m)).where(AttendanceEvent.session_id == AttendanceException.session_id)
               .correlate(AttendanceException).scalar_subquery())
        for eid, name, distance in db.execute(select(AttendanceException.id, User.display_name, far)
                                              .join(User, User.id == AttendanceException.user_id)
                                              .where(AttendanceException.id.in_(about("attendance_exception")))):
            about("attendance_exception")[eid]["title"] = f"{name} · {distance:.0f} m" if distance else name


def _with_codes(db: Session, items: list[dict]) -> list[dict]:
    _describe(db, items)
    labels = project_labels(db, {uuid.UUID(i["project_id"]) for i in items if i["project_id"]})
    for i in items:
        i |= labels.get(uuid.UUID(i["project_id"]), NO_PROJECT) if i["project_id"] else NO_PROJECT
    return jsonable(items)


@router.get("/approvals")
def approvals(p: Principal = Depends(principal), db: Session = Depends(get_db)):
    with read_memo(db):
        return _with_codes(db, approvals_queue(db, p))


@router.get("/approvals/sent")
def approvals_sent(p: Principal = Depends(principal), db: Session = Depends(get_db)):
    with read_memo(db):
        return _with_codes(db, sent_queue(db, p))


# ---------------------------------------------------------------- pending counts on the menu
# Which tab of a project, and which menu item, a waiting record is found under.
PENDING_AT: dict[str, tuple[str, str | None]] = {
    "work_update": ("planning", None), "task": ("planning", "tasks"), "survey": ("measurements", None),
    "estimate": ("estimates", None), "design": ("design", None), "quotation": ("quotations", "quotations"),
    "quotation_request": ("quotations", "quotations"), "change_order": ("change_orders", None),
    "material_request": ("materials", "materials"), "purchase_order": ("materials", "materials"),
    "bill": ("bills", "bills"), "payment": ("finance", "payments"), "payment_reversal": ("finance", "payments"),
    "invoice": ("finance", "invoices"), "credit_note": ("finance", "invoices"),
    "attendance_exception": ("attendance", "attendance"), "publication": ("media", None),
    "daily_report": ("media", None), "snag": ("quality", None), "ticket": ("quality", "service"),
}


def _to_send():
    """Drafts whose time has come: the first one once the quotation is approved, a later one on its due date, and what a
    change order or a person added."""
    other = aliased(Invoice)
    begun = exists().where(other.project_id == Invoice.project_id, other.status.in_(["issued", "partially_paid", "paid"]))
    before = exists().where(other.project_id == Invoice.project_id, other.status == "draft", other.auto,
                            other.part < Invoice.part)
    return and_(
        exists().where(Project.id == Invoice.project_id, Project.accepted_quotation_version_id == Invoice.quotation_version_id,
                       Project.status.not_in(["cancelled", "archived"])),
        or_(Invoice.auto.is_(False), Invoice.kind == "progress", Invoice.due_date <= date.today(), and_(~begun, ~before)))


def _own_work(db: Session, p: Principal) -> list[dict]:
    """Next steps that belong to this person but are not decisions."""
    def rows(kind: str, model: type, title: Callable, link: Callable, *where) -> list[dict]:
        return [{"kind": kind, "title": title(o), "link": link(o), "project_id": str(o.project_id), "record": str(o.id)}
                for o in db.scalars(select(model).where(*where).order_by(model.created_at).limit(200))]

    def held(perm: str):
        return _scoped_projects(db, p, perm)

    return [
        *rows("task", Task, lambda o: o.title, lambda o: f"/tasks/{o.id}",
              _my_running_tasks(p), Task.status.not_in(["verified", "submitted"])),
        *rows("material_request", MaterialRequest, lambda o: o.number, lambda o: f"/materials/requests/{o.id}",
              MaterialRequest.status == "approved", MaterialRequest.project_id.in_(held("procurement.manage"))),
        *rows("quotation", QuotationVersion, lambda o: f"Quotation revision {o.revision}", lambda o: f"/quotations/{o.id}",
              QuotationVersion.status == "draft", QuotationVersion.prepared_by == p.id,
              QuotationVersion.project_id.in_(held("quote.manage"))),
        *rows("bill", ExpenseBill, _bill_label, lambda o: f"/bills/{o.id}", or_(
            and_(ExpenseBill.status == "returned", ExpenseBill.submitted_by == p.id),
            and_(ExpenseBill.status.in_(["approved", "partially_paid"]),
                 ExpenseBill.project_id.in_(held("vendorpayments.manage"))))),
        *rows("invoice", Invoice, lambda o: o.label, lambda o: f"/invoices/{o.id}",
              Invoice.status == "draft", _to_send(), Invoice.project_id.in_(held("invoices.manage"))),
        *rows("credit_note", CreditNote, lambda o: o.reason, lambda o: f"/credit-notes/{o.id}",
              CreditNote.status == "draft", CreditNote.project_id.in_(held("invoices.manage"))),
        *rows("snag", Snag, lambda o: f"Snag: {o.defect_type}", lambda o: f"/snags/{o.id}",
              Snag.assignee_id == p.id, Snag.status == "assigned"),
        *rows("ticket", ServiceTicket, lambda o: f"{o.number} · {o.title}",
              lambda o: f"/projects/{o.project_id}/quality/{o.id}", or_(
                  and_(ServiceTicket.assignee_id == p.id,
                       ServiceTicket.status.in_(["assigned", "scheduled", "in_progress"])),
                  and_(ServiceTicket.status.in_(["open", "reopened", "resolved"]),
                       ServiceTicket.project_id.in_(held("warranty.manage"))))),
    ]


def _own_leads(db: Session, p: Principal) -> list[dict]:
    """Site visits to make, and for enquiry managers the leads whose next step is theirs. These have no project yet."""
    visits = db.scalars(select(SiteVisit).where(SiteVisit.assigned_user_id == p.id, SiteVisit.status.in_(TODO_VISIT))
                        .order_by(SiteVisit.scheduled_at)).all()
    out = [{"kind": "site_visit", "title": v["client_name"], "link": f"/visits/{v['id']}"}
           for v in visits_out(db, visits)]
    if p.has("quote.manage"):  # the visit is approved, so the quotation is next
        out += [{"kind": "quotation_lead", "title": name, "link": f"/quotation-leads/{eid}"} for eid, name in db.execute(
            select(Enquiry.id, Client.name).join(Client, Client.id == Enquiry.client_id)
            .where(Enquiry.status.in_(TO_QUOTE)).order_by(Enquiry.created_at))]
    if p.has("crm.manage"):  # new leads, won leads to start, and follow-ups that are due
        leads = db.execute(select(Enquiry.id, Client.name).join(Client, Client.id == Enquiry.client_id).where(or_(
            Enquiry.status.in_(["new", "won"]),
            and_(Enquiry.status.not_in(["converted", "lost", "cancelled"]),
                 Enquiry.next_followup_at < _today_bounds()[1]))).order_by(Enquiry.created_at))
        out += [{"kind": "enquiry", "title": name, "link": f"/enquiries/{eid}"} for eid, name in leads]
    return [{**x, "project_id": None} for x in out]


@router.get("/pending")
def pending(p: Principal = Depends(principal), db: Session = Depends(get_db)):
    """What waits for this person, and how much of it is found under each menu item and each tab of a project.
    ``lead`` marks what belongs to a quotation that is not a project yet.

    ``act`` is "check" for a decision on somebody else's work and "do" for the person's own next step. ``id`` is the
    record that carries the mark on the screens, which for a task update is its task."""
    with read_memo(db):
        return _pending(db, p)


def _pending(db: Session, p: Principal) -> dict:
    queue = approvals_queue(db, p)
    items = ([{k: i.get(k) for k in ("kind", "title", "link", "project_id", "record")} | {"act": "check"} for i in queue]
             + [i | {"act": "do"} for i in _own_work(db, p) + _own_leads(db, p)])
    menu: Counter = Counter(approvals=len(queue))
    projects: dict[str, Counter] = {}
    quoting = {str(x) for x in db.scalars(select(Project.id).where(Project.status == "quoting"))}
    for i in items:
        i["id"], i["lead"] = i["link"].rsplit("/", 1)[-1], str(i["project_id"]) in quoting
        if i["kind"] in PENDING_AT:
            tab, item = PENDING_AT[i["kind"]]
            projects.setdefault(str(i["project_id"]), Counter())[tab] += 1
            menu["projects"] += str(i["project_id"]) not in quoting
        else:
            item = {"site_visit": "site_visits", "enquiry": "enquiries", "quotation_lead": "quotations"}[i["kind"]]
        if item:
            menu[item] += 1
    return {"menu": {k: n for k, n in menu.items() if n}, "projects": projects, "items": _with_codes(db, items)}


# ---------------------------------------------------------------- reports
REPORTS: dict[str, dict] = {}


def report(key: str, title: str, perm: str):
    def deco(fn):
        REPORTS[key] = {"title": title, "perm": perm, "fn": fn}
        return fn
    return deco


def _period(start: date | None, end: date | None) -> tuple[date, date]:
    end = end or date.today()
    start = start or end - timedelta(days=30)
    if start > end:
        raise Validation("Start date must be before end date", {"start": "invalid"}, code="end_before_start")
    return start, end


@report("project_status", "Project status and delay", "projects.view")
def r_project_status(db, ids, start, end):
    today = date.today()
    for pr in db.scalars(select(Project).where(Project.id.in_(ids), Project.status != "quoting").order_by(Project.code)):
        due = pr.revised_handover or pr.target_handover
        tasks = db.execute(select(func.count(), func.count().filter(Task.status == "verified"),
                                  func.count().filter(and_(Task.status != "verified",
                                                           func.coalesce(Task.revised_due, Task.planned_due) < today)))
                           .where(Task.project_id == pr.id)).one()
        yield {"project": pr.code, "title": pr.title, "status": pr.status, "progress_pct": pr.published_progress,
               "target_handover": pr.target_handover, "revised_handover": pr.revised_handover,
               "days_late": max((today - due).days, 0) if due and pr.status != "handed_over" else 0,
               "tasks": tasks[0], "verified_tasks": tasks[1], "overdue_tasks": tasks[2]}


@report("tasks", "Task status", "projects.view")
def r_tasks(db, ids, start, end):
    names = dict(db.execute(select(User.id, User.display_name)).all())
    codes = dict(db.execute(select(Project.id, Project.code)).all())
    for t in db.scalars(select(Task).where(Task.project_id.in_(ids)).order_by(Task.project_id, Task.planned_due)):
        yield {"project": codes[t.project_id], "task": t.title, "assignee": names.get(t.assignee_id),
               "status": t.status, "priority": t.priority, "planned_due": t.planned_due, "revised_due": t.revised_due}


@report("attendance", "Attendance", "attendance.review")
def r_attendance(db, ids, start, end):
    tz = ZoneInfo(get_settings().timezone)
    s = datetime.combine(start, time.min, tzinfo=tz)
    e = datetime.combine(end + timedelta(days=1), time.min, tzinfo=tz)
    names = dict(db.execute(select(User.id, User.display_name)).all())
    codes = dict(db.execute(select(Project.id, Project.code)).all())
    for a in db.scalars(select(AttendanceSession).where(AttendanceSession.project_id.in_(ids),
                                                        AttendanceSession.started_at >= s,
                                                        AttendanceSession.started_at < e)
                        .order_by(AttendanceSession.started_at)):
        st, en = a.adjusted_start or a.started_at, a.adjusted_end or a.ended_at
        hours = round(Decimal((en - st).total_seconds()) / 3600, 2) if en else None
        yield {"date": st.astimezone(tz).date(), "person": names.get(a.user_id), "project": codes[a.project_id],
               "check_in": st.astimezone(tz).strftime("%H:%M"),
               "check_out": en.astimezone(tz).strftime("%H:%M") if en else None, "hours": hours,
               "review_status": a.review_status}


@report("materials", "Material consumption and stock", "procurement.manage")
def r_materials(db, ids, start, end):
    codes = dict(db.execute(select(Project.id, Project.code)).all())
    rows = db.execute(select(StockMovement.project_id, Material.name, Material.unit, StockMovement.kind,
                             func.sum(StockMovement.quantity))
                      .join(Material, Material.id == StockMovement.material_id)
                      .where(StockMovement.project_id.in_(ids), func.date(StockMovement.created_at) >= start,
                             func.date(StockMovement.created_at) <= end)
                      .group_by(StockMovement.project_id, Material.name, Material.unit, StockMovement.kind)
                      .order_by(StockMovement.project_id, Material.name)).all()
    for pid, name, unit, kind, qty in rows:
        yield {"project": codes[pid], "material": name, "unit": unit, "movement": kind, "quantity": qty}


@report("purchases", "Purchase orders", "procurement.manage")
def r_purchases(db, ids, start, end):
    vendors = dict(db.execute(select(Vendor.id, Vendor.name)).all())
    codes = dict(db.execute(select(Project.id, Project.code)).all())
    for po in db.scalars(select(PurchaseOrder).where(PurchaseOrder.project_id.in_(ids),
                                                     func.date(PurchaseOrder.created_at).between(start, end))
                         .order_by(PurchaseOrder.created_at)):
        yield {"number": po.number, "project": codes[po.project_id], "vendor": vendors.get(po.vendor_id),
               "status": po.status, "total": po.total, "expected_delivery": po.expected_delivery}


@report("bills", "Bills and expenses", "finance.view")
def r_bills(db, ids, start, end):
    codes = dict(db.execute(select(Project.id, Project.code)).all())
    for b in db.scalars(select(ExpenseBill).where(ExpenseBill.project_id.in_(ids), or_(
            ExpenseBill.bill_date.between(start, end), and_(ExpenseBill.bill_date.is_(None),
                                                            func.date(ExpenseBill.created_at).between(start, end))))
                        .order_by(ExpenseBill.bill_date)):
        yield {"project": codes[b.project_id], "vendor": b.vendor_name, "bill_number": b.bill_number,
               "bill_date": b.bill_date, "category": b.category, "amount": b.amount, "status": b.status,
               "paid": b.paid_amount, "duplicate_flags": ",".join(b.duplicate_flags or [])}


@report("budget", "Budget and cost", "costing.view")
def r_budget(db, ids, start, end):
    for pr in db.scalars(select(Project).where(Project.id.in_(ids)).order_by(Project.code)):
        s = finance_summary(db, pr.id, True)
        yield {"project": pr.code, **{k: s.get(k) for k in (
            "contract_value", "budget", "committed_po", "approved_expenses", "vendor_paid", "budget_remaining",
            "estimated_cost_to_complete", "projected_final_cost", "projected_margin", "overrun")}}


@report("collections", "Collections and receivables", "finance.view")
def r_collections(db, ids, start, end):
    codes = dict(db.execute(select(Project.id, Project.code)).all())
    today = date.today()
    for inv in db.scalars(select(Invoice).where(Invoice.project_id.in_(ids),
                                                Invoice.status.in_(["issued", "partially_paid", "paid"]))
                          .order_by(Invoice.due_date)):
        bal = inv.payable - inv.paid
        yield {"invoice": inv.number, "project": codes[inv.project_id], "invoice_date": inv.invoice_date,
               "due_date": inv.due_date, "total": inv.total, "credited": inv.credited, "paid": inv.paid, "balance": bal,
               "status": inv.status,
               "days_overdue": max((today - inv.due_date).days, 0) if bal > 0 and inv.due_date else 0}


@report("cash_flow", "Cash flow", "finance.view")
def r_cash_flow(db, ids, start, end):
    from hyd.models import VendorPayment

    inflow = db.execute(select(Payment.paid_on, func.sum(Payment.amount)).where(
        Payment.project_id.in_(ids), Payment.status == "verified", Payment.kind == "payment",
        Payment.paid_on.between(start, end)).group_by(Payment.paid_on)).all()
    refunds = db.execute(select(Payment.paid_on, func.sum(Payment.amount)).where(
        Payment.project_id.in_(ids), Payment.status == "verified", Payment.kind == "refund",
        Payment.paid_on.between(start, end)).group_by(Payment.paid_on)).all()
    outflow = db.execute(select(VendorPayment.paid_on, func.sum(VendorPayment.amount)).where(
        VendorPayment.project_id.in_(ids), VendorPayment.status == "recorded",
        VendorPayment.paid_on.between(start, end)).group_by(VendorPayment.paid_on)).all()
    days: dict[date, dict] = {}
    for col, rows in (("client_receipts", inflow), ("refunds", refunds), ("vendor_payments", outflow)):
        for d, amt in rows:
            days.setdefault(d, {"client_receipts": Decimal(0), "refunds": Decimal(0),
                                "vendor_payments": Decimal(0)})[col] = amt
    for d in sorted(days):
        v = days[d]
        yield {"date": d, **v, "net": v["client_receipts"] - v["refunds"] - v["vendor_payments"]}


@report("client_decisions", "Client decisions", "projects.view")
def r_decisions(db, ids, start, end):
    codes = dict(db.execute(select(Project.id, Project.code)).all())
    for d in db.scalars(select(DecisionRequest).where(DecisionRequest.project_id.in_(ids))
                        .order_by(DecisionRequest.due_date.nulls_last())):
        yield {"project": codes[d.project_id], "kind": d.kind, "title": d.title, "due_date": d.due_date,
               "status": d.status, "responded_at": d.responded_at}


@report("snag_aging", "Snag aging", "quality.manage")
def r_snags(db, ids, start, end):
    today = date.today()
    codes = dict(db.execute(select(Project.id, Project.code)).all())
    for s in db.scalars(select(Snag).where(Snag.project_id.in_(ids), Snag.status != "closed")
                        .order_by(Snag.created_at)):
        yield {"project": codes[s.project_id], "defect": s.defect_type, "trade": s.trade, "priority": s.priority,
               "status": s.status, "mandatory": s.mandatory, "age_days": (today - s.created_at.date()).days,
               "due_date": s.due_date}


@report("warranty", "Warranty and service", "warranty.manage")
def r_warranty(db, ids, start, end):
    today = date.today()
    codes = dict(db.execute(select(Project.id, Project.code)).all())
    for w in db.scalars(select(WarrantyItem).where(WarrantyItem.project_id.in_(ids)).order_by(WarrantyItem.end_date)):
        open_tickets = db.scalar(select(func.count()).select_from(ServiceTicket).where(
            ServiceTicket.warranty_item_id == w.id, ServiceTicket.status.not_in(["closed", "verified"])))
        yield {"project": codes[w.project_id], "item": w.title, "start_date": w.start_date, "end_date": w.end_date,
               "active": w.start_date <= today <= w.end_date, "open_tickets": open_tickets}


@report("approvals", "Pending approvals (mine)", "projects.view")
def r_approvals(db, ids, start, end, p=None):
    for i in approvals_queue(db, p):
        if i["project_id"] is None or uuid.UUID(i["project_id"]) in ids:
            yield {"kind": i["kind"], "title": i["title"], "since": i["since"]}


@report("enquiries", "Enquiry pipeline", "crm.manage")
def r_enquiries(db, ids, start, end):
    names = dict(db.execute(select(Client.id, Client.name)).all())
    for e in db.scalars(select(Enquiry).where(func.date(Enquiry.created_at).between(start, end))
                        .order_by(Enquiry.created_at)):
        yield {"created": e.created_at.date(), "client": names.get(e.client_id), "source": e.source,
               "status": e.status, "next_followup": e.next_followup_at}


@router.get("/reports")
def list_reports(p: Principal = Depends(principal)):
    p.require("reports.view", "projects.view")
    return [{"key": k, "title": v["title"]} for k, v in REPORTS.items() if p.has(v["perm"]) or p.has("projects.all")
            and v["perm"] == "projects.view"]


@router.get("/reports/{key}")
def run_report(key: str, project_id: uuid.UUID | None = None, start: date | None = None, end: date | None = None,
               format: str = Query("json", pattern="^(json|csv|pdf)$"), p: Principal = Depends(principal),
               db: Session = Depends(get_db)):
    spec = REPORTS.get(key)
    if spec is None:
        raise NotFound("Report")
    p.require("reports.view", "projects.view")
    ids = set(_scoped_projects(db, p, spec["perm"]))
    if spec["perm"] == "crm.manage":
        p.require("crm.manage")
    if project_id is not None:
        if project_id not in ids:
            raise NotFound("Project")
        ids = {project_id}
    s, e = _period(start, end)
    fn = spec["fn"]
    rows = list(fn(db, ids, s, e, p=p) if key == "approvals" else fn(db, ids, s, e))
    rows = jsonable(rows)
    audit(db, "report.run", "report", key, actor=p, authority=spec["perm"], format=format, rows=len(rows))
    db.commit()
    if format == "pdf":
        pdf = render_report(spec["title"], f"{s:%d %b %Y} to {e:%d %b %Y}", rows, document_org(db))
        return Response(pdf, media_type="application/pdf", headers={
            "Content-Disposition": f'attachment; filename="{key}_{s}_{e}.pdf"', "Cache-Control": "private, no-store"})
    if format == "csv":
        buf = io.StringIO()
        cols = list(rows[0].keys()) if rows else ["no_rows"]
        w = csv.DictWriter(buf, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            # Neutralize spreadsheet formula injection in text cells.
            w.writerow({k: (f"'{v}" if isinstance(v, str) and v[:1] in "=+-@\t\r" else v) for k, v in r.items()})
        return Response("\ufeff" + buf.getvalue(), media_type="text/csv; charset=utf-8", headers={
            "Content-Disposition": f'attachment; filename="{key}_{s}_{e}.csv"', "Cache-Control": "private, no-store"})
    return {"key": key, "title": spec["title"], "start": s, "end": e, "rows": rows}
