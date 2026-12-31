"""Screens that look across projects: money totals, the attendance register and the report charts."""

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from hyd.config import get_settings
from hyd.core.bulk import names_of
from hyd.core.common import PageParams, page_params, paginate, project_labels
from hyd.core.deps import Principal, principal, visible_project_filter
from hyd.core.serialize import jsonable
from hyd.db import get_db
from hyd.models import AttendanceEvent, AttendanceException, AttendanceSession, Client, Project
from hyd.routers.reports import _scoped_projects, scope
from hyd.services.overview import bills_by_stage, finance_totals, verified_progress

router = APIRouter(tags=["overview"])
MONEY = ("finance.view", "invoices.manage", "payments.record", "payments.verify")


@router.get("/finance/overview")
def finance_overview(p: Principal = Depends(principal), db: Session = Depends(get_db)):
    p.require(*MONEY)
    return jsonable(finance_totals(db, scope(db, p, "finance.view")))


@router.get("/overview/reports")
def report_charts(p: Principal = Depends(principal), db: Session = Depends(get_db)):
    """Progress of every running project; contract values and bills only for those who may see money."""
    p.require("reports.view")
    rows = db.execute(select(Project.id, Project.code, Project.title, Project.contract_value, Client.name)
                      .join(Client, Client.id == Project.client_id)
                      .where(visible_project_filter(db, p, Project.id),
                             Project.status.not_in(["quoting", "cancelled", "archived"]))
                      .order_by(Project.created_at.desc()).limit(30)).all()
    progress = verified_progress(db, [r.id for r in rows])
    money = _scoped_projects(db, p, "finance.view")
    bills = scope(db, p, "finance.view" if money else "bills.verify")
    return jsonable({
        "projects": [{"id": r.id, "code": r.code, "title": r.title, "client_name": r.name, "progress": progress.get(r.id, 0),
                      "contract_value": r.contract_value if r.id in money else None} for r in rows],
        "bills": bills_by_stage(db, bills), "money": bool(money)})


@router.get("/attendance/register")
def register(day: date | None = None, params: PageParams = Depends(page_params), p: Principal = Depends(principal),
             db: Session = Depends(get_db)):
    """Who was on which site, and how far from it they checked in. Site staff who do not review see their own days."""
    p.require("attendance.review", "attendance.adjust", "attendance.self")
    stmt = select(AttendanceSession).order_by(AttendanceSession.started_at.desc())
    if p.has("attendance.review") or p.has("attendance.adjust"):
        stmt = stmt.where(visible_project_filter(db, p, AttendanceSession.project_id))
    else:
        stmt = stmt.where(AttendanceSession.user_id == p.id)
    if day:
        start = datetime.combine(day, time.min, ZoneInfo(get_settings().timezone))
        stmt = stmt.where(AttendanceSession.started_at >= start, AttendanceSession.started_at < start + timedelta(days=1))
    page = paginate(db, stmt, params, lambda s: s)
    sessions = page["items"]
    ids = [s.id for s in sessions]
    names, labels = names_of(db, (s.user_id for s in sessions)), project_labels(db, (s.project_id for s in sessions))
    distance = dict(db.execute(select(AttendanceEvent.session_id, func.max(AttendanceEvent.distance_m)).where(
        AttendanceEvent.session_id.in_(ids), AttendanceEvent.kind == "check_in")
        .group_by(AttendanceEvent.session_id)).tuples().all())
    exceptions = {e.session_id: e for e in db.scalars(select(AttendanceException).where(
        AttendanceException.session_id.in_(ids)).order_by(AttendanceException.created_at))}
    page["items"] = [{
        "id": s.id, "project_id": s.project_id, **labels[s.project_id], "user_id": s.user_id, "user_name": names.get(s.user_id),
        "started_at": s.adjusted_start or s.started_at, "ended_at": s.adjusted_end or s.ended_at, "status": s.status,
        "review_status": s.review_status, "distance_m": distance.get(s.id),
        "exception": {"id": e.id, "status": e.status, "reasons": e.reasons} if (e := exceptions.get(s.id)) else None,
    } for s in sessions]
    return jsonable(page)
