"""GPS-assisted, user-initiated attendance. Point-in-time readings only; no background tracking."""

import uuid
from datetime import date, datetime, time

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from hyd.core.common import notify, users_with_permission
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
from hyd.core.errors import Validation
from hyd.core.geo import Policy, Reading, evaluate
from hyd.core.serialize import dump
from hyd.core.workflow import advance
from hyd.db import get_db, utcnow
from hyd.models import (
    AttendanceEvent,
    AttendanceException,
    AttendanceSession,
    MediaAsset,
    Project,
    ProjectMember,
    SiteGeofence,
    User,
)

router = APIRouter(tags=["attendance"])


class GeofenceIn(BaseModel):
    label: str = Field(min_length=1, max_length=120)
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    radius_m: float = Field(gt=0, le=5000)
    max_accuracy_m: float = Field(gt=0, le=1000)
    max_age_seconds: int = Field(gt=0, le=3600)
    window_start: time | None = None
    window_end: time | None = None
    active_from: date | None = None
    active_to: date | None = None
    active: bool = True


@router.get("/projects/{pid}/geofences")
def list_geofences(pid: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    ensure_project(db, p, pid, "attendance.configure", "attendance.review", "attendance.self")
    rows = db.scalars(select(SiteGeofence).where(SiteGeofence.project_id == pid))
    if p.has("attendance.configure", pid) or p.has("attendance.review", pid):
        return [dump(g) for g in rows]
    # Workers only need the label and whether attendance is enabled.
    return [{"id": str(g.id), "label": g.label, "active": g.active} for g in rows]


@router.post("/projects/{pid}/geofences", status_code=201)
def create_geofence(pid: uuid.UUID, body: GeofenceIn, p: Principal = Depends(principal),
                    db: Session = Depends(get_db)):
    authority = ensure_project(db, p, pid, "attendance.configure")
    g = SiteGeofence(project_id=pid, configured_by=p.id, **body.model_dump())
    db.add(g)
    db.flush()
    audit(db, "geofence.created", "geofence", g.id, actor=p, authority=authority, project_id=pid,
          radius=body.radius_m)
    db.commit()
    return dump(g)


@router.put("/geofences/{gid}")
def update_geofence(gid: uuid.UUID, body: GeofenceIn, p: Principal = Depends(principal),
                    db: Session = Depends(get_db)):
    g, authority = load_scoped(db, p, SiteGeofence, gid, "attendance.configure")
    for k, v in body.model_dump().items():
        setattr(g, k, v)
    audit(db, "geofence.updated", "geofence", g.id, actor=p, authority=authority, project_id=g.project_id)
    db.commit()
    return dump(g)


class CheckIn(BaseModel):
    idempotency_key: str = Field(min_length=8, max_length=80)
    permission: str = Field(pattern="^(granted|denied|unavailable)$")
    latitude: float | None = None
    longitude: float | None = None
    accuracy_m: float | None = None
    captured_at: datetime | None = None
    offline: bool = False

    @model_validator(mode="after")
    def _coords(self):
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("latitude and longitude go together")
        return self


def _event_out(ev: AttendanceEvent, session: AttendanceSession | None) -> dict:
    return {"event_id": str(ev.id), "kind": ev.kind, "passed": ev.passed, "reasons": ev.reasons,
            "distance_m": round(ev.distance_m, 1) if ev.distance_m is not None else None,
            "session": dump(session) if session else None}


def _record(db: Session, p: Principal, pid: uuid.UUID, kind: str, body: CheckIn) -> dict:
    existing = db.scalar(select(AttendanceEvent).where(AttendanceEvent.user_id == p.id,
                                                       AttendanceEvent.idempotency_key == body.idempotency_key))
    if existing:  # retry of the same tap: return the original outcome
        return _event_out(existing, db.get(AttendanceSession, existing.session_id) if existing.session_id else None)
    authority = ensure_project(db, p, pid, "attendance.self")
    pr = db.get(Project, pid)
    if pr.status in ("archived", "cancelled", "handed_over"):
        raise Validation("Attendance is closed for this project", code="project_closed")
    if not db.scalar(select(ProjectMember.id).where(ProjectMember.project_id == pid, ProjectMember.user_id == p.id,
                                                    ProjectMember.removed_at.is_(None))):
        raise Validation("You are not assigned to this site", code="not_assigned")
    now = utcnow()
    fence = db.scalar(select(SiteGeofence).where(SiteGeofence.project_id == pid, SiteGeofence.active.is_(True)))
    if fence is None:
        reasons, passed, distance = ["no_geofence_configured"], False, None
    else:
        pol = Policy(fence.latitude, fence.longitude, fence.radius_m, fence.max_accuracy_m, fence.max_age_seconds,
                     fence.window_start, fence.window_end,
                     datetime.combine(fence.active_from, time.min, now.tzinfo) if fence.active_from else None,
                     datetime.combine(fence.active_to, time.min, now.tzinfo) if fence.active_to else None)
        ev = evaluate(pol, Reading(body.latitude, body.longitude, body.accuracy_m, body.captured_at, body.permission,
                                   body.offline), now)
        reasons, passed, distance = ev.reasons, ev.passed, ev.distance_m
    open_session = db.scalar(select(AttendanceSession).where(AttendanceSession.user_id == p.id,
                                                             AttendanceSession.status == "open"))
    if kind == "check_in":
        if open_session:
            raise Validation("You are already checked in; check out first", code="already_checked_in")
        session = AttendanceSession(project_id=pid, user_id=p.id, started_at=body.captured_at or now,
                                    review_status="accepted" if passed else "exception")
        db.add(session)
        db.flush()
    else:
        if open_session is None or open_session.project_id != pid:
            raise Validation("No open check-in on this site", code="not_checked_in")
        session = open_session
        session.status, session.ended_at = "closed", body.captured_at or now
        if session.ended_at < session.started_at:
            reasons.append("check_out_before_check_in")
            passed = False
            session.ended_at = now
        if not passed:
            session.review_status = "exception"
    event = AttendanceEvent(project_id=pid, user_id=p.id, session_id=session.id, kind=kind,
                            geofence_id=fence.id if fence else None, latitude=body.latitude, longitude=body.longitude,
                            accuracy_m=body.accuracy_m, permission=body.permission, captured_at=body.captured_at,
                            received_at=now, offline=body.offline, distance_m=distance, passed=passed,
                            reasons=reasons, idempotency_key=body.idempotency_key)
    db.add(event)
    db.flush()
    if not passed:
        ex = AttendanceException(project_id=pid, user_id=p.id, session_id=session.id, event_id=event.id,
                                 kind="policy", reasons=reasons)
        db.add(ex)
        db.flush()
        notify(db, users_with_permission(db, "attendance.review", pid), "attendance.exception",
               "Attendance needs review", link=f"/attendance/exceptions/{ex.id}", project_id=pid, exclude=p.id)
    audit(db, f"attendance.{kind}", "attendance_session", session.id, actor=p, authority=authority, project_id=pid,
          passed=passed, reasons=reasons)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise Validation("Duplicate attendance event", code="duplicate_attendance") from None
    return _event_out(event, session)


@router.post("/projects/{pid}/attendance/check-in")
def check_in(pid: uuid.UUID, body: CheckIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    return _record(db, p, pid, "check_in", body)


@router.post("/projects/{pid}/attendance/check-out")
def check_out(pid: uuid.UUID, body: CheckIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    return _record(db, p, pid, "check_out", body)


@router.get("/my/attendance")
def my_attendance(p: Principal = Depends(principal), db: Session = Depends(get_db)):
    sessions = db.scalars(select(AttendanceSession).where(AttendanceSession.user_id == p.id)
                          .order_by(AttendanceSession.started_at.desc()).limit(90)).all()
    excs = db.scalars(select(AttendanceException).where(AttendanceException.user_id == p.id)
                      .order_by(AttendanceException.created_at.desc()).limit(90)).all()
    titles = {pr.id: pr.title for pr in db.scalars(select(Project).where(
        Project.id.in_({s.project_id for s in sessions} | {e.project_id for e in excs})))}
    open_s = next((s for s in sessions if s.status == "open"), None)
    return {"open_session": dump(open_s) if open_s else None,
            "sessions": [dump(s, project_title=titles.get(s.project_id)) for s in sessions],
            "exceptions": [dump(e) for e in excs]}


class CorrectionIn(BaseModel):
    session_id: uuid.UUID | None = None
    project_id: uuid.UUID
    requested_start: datetime | None = None
    requested_end: datetime | None = None
    note: str = Field(min_length=3, max_length=2000)
    evidence_media_id: uuid.UUID | None = None


@router.post("/attendance/corrections", status_code=201)
def request_correction(body: CorrectionIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    """Worker asks for a manual correction / exception review. Never changes the record by itself."""
    authority = ensure_project(db, p, body.project_id, "attendance.self")
    if body.session_id:
        s = get_or_404(db, AttendanceSession, body.session_id)
        if s.user_id != p.id or s.project_id != body.project_id:
            raise Validation("This attendance record is not yours", code="not_yours")
    if body.requested_start and body.requested_end and body.requested_end <= body.requested_start:
        raise Validation("End must be after start", {"requested_end": "invalid"}, code="end_before_start")
    if body.evidence_media_id and get_or_404(db, MediaAsset, body.evidence_media_id).project_id != body.project_id:
        raise Validation("Evidence belongs to another project", code="wrong_project")
    ex = AttendanceException(project_id=body.project_id, user_id=p.id, session_id=body.session_id,
                             kind="correction_request", reasons=["correction_requested"], note=body.note,
                             requested_start=body.requested_start, requested_end=body.requested_end,
                             evidence_media_id=body.evidence_media_id)
    db.add(ex)
    db.flush()
    notify(db, users_with_permission(db, "attendance.review", body.project_id), "attendance.correction",
           "Attendance correction requested", link=f"/attendance/exceptions/{ex.id}",
           project_id=body.project_id, exclude=p.id)
    audit(db, "attendance.correction_requested", "attendance_exception", ex.id, actor=p, authority=authority,
          project_id=body.project_id)
    db.commit()
    return dump(ex)


@router.get("/attendance/exceptions")
def list_exceptions(status: str = "open", project_id: uuid.UUID | None = None, p: Principal = Depends(principal),
                    db: Session = Depends(get_db)):
    p.require("attendance.review", "attendance.adjust")
    stmt = (select(AttendanceException).where(visible_project_filter(db, p, AttendanceException.project_id),
                                              AttendanceException.status == status)
            .order_by(AttendanceException.created_at.desc()).limit(300))
    if project_id:
        stmt = stmt.where(AttendanceException.project_id == project_id)
    names = {u.id: u.display_name for u in db.scalars(select(User))}
    out = []
    for e in db.scalars(stmt):
        ev = db.get(AttendanceEvent, e.event_id) if e.event_id else None
        out.append(dump(e, user_name=names.get(e.user_id),
                        event={"kind": ev.kind, "distance_m": ev.distance_m, "accuracy_m": ev.accuracy_m,
                               "captured_at": ev.captured_at, "received_at": ev.received_at,
                               "permission": ev.permission} if ev else None))
    return out


@router.get("/projects/{pid}/attendance")
def project_attendance(pid: uuid.UUID, day: date | None = None, p: Principal = Depends(principal),
                       db: Session = Depends(get_db)):
    ensure_project(db, p, pid, "attendance.review")
    stmt = select(AttendanceSession).where(AttendanceSession.project_id == pid).order_by(
        AttendanceSession.started_at.desc()).limit(500)
    if day:
        from zoneinfo import ZoneInfo

        tz = ZoneInfo("Asia/Kolkata")
        start = datetime.combine(day, time.min, tz)
        stmt = stmt.where(AttendanceSession.started_at >= start,
                          AttendanceSession.started_at < datetime.combine(day, time.max, tz))
    names = {u.id: u.display_name for u in db.scalars(select(User))}
    return [dump(s, user_name=names.get(s.user_id)) for s in db.scalars(stmt)]


class ReviewIn(BaseModel):
    decision: str = Field(pattern="^(approved|rejected)$")
    note: str = Field(min_length=1, max_length=2000)
    adjusted_start: datetime | None = None
    adjusted_end: datetime | None = None


@router.post("/attendance-exceptions/{eid}/review")
def review_exception(eid: uuid.UUID, body: ReviewIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    """Supervisor/PM review. Time adjustments require the independent ``attendance.adjust`` authority."""
    ex, authority = load_scoped(db, p, AttendanceException, eid, "attendance.review", "attendance.adjust")
    ensure_independent(p, ex.user_id, what="your own attendance")
    adjusting = body.adjusted_start is not None or body.adjusted_end is not None
    if adjusting:
        authority = p.require("attendance.adjust", project_id=ex.project_id)
    advance("attendance_exception", ex, body.decision, "review")
    ex.reviewed_by, ex.reviewed_at, ex.review_note = p.id, utcnow(), body.note
    if ex.session_id:
        s = db.get(AttendanceSession, ex.session_id)
        if body.decision == "approved":
            if adjusting:
                s.adjusted_start, s.adjusted_end = body.adjusted_start, body.adjusted_end
                s.review_status = "adjusted"
            else:
                s.review_status = "accepted"
        else:
            s.review_status = "rejected"
    notify(db, [ex.user_id], "attendance.reviewed", f"Attendance review: {body.decision}", body=body.note,
           link=f"/my/attendance/{ex.id}", project_id=ex.project_id)
    audit(db, "attendance.exception_reviewed", "attendance_exception", ex.id, actor=p, authority=authority,
          project_id=ex.project_id, decision=body.decision, adjusted=adjusting)
    db.commit()
    return dump(ex)
