"""Site visits: schedule, assign, carry out on site (client decision, measurements, photos), submit and approve."""

import uuid
from datetime import date, datetime
from decimal import Decimal

from fastapi import APIRouter, Depends, File, Form, UploadFile
from pydantic import AwareDatetime, BaseModel, Field, field_validator, model_validator
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from hyd.core.bulk import read_memo
from hyd.core.common import PageParams, notify, page_params, paginate
from hyd.core.deps import (
    Principal,
    audit,
    effective_permissions,
    ensure_project,
    get_or_404,
    member_project_ids,
    permissions_of,
    principal,
)
from hyd.core.errors import Conflict, Forbidden, NotFound, Validation
from hyd.core.units import FT_PER_M, Segment, measure
from hyd.core.workflow import advance
from hyd.db import get_db, utcnow
from hyd.models import Enquiry, MediaAsset, Property, SiteVisit, SiteVisitMeasurement, User
from hyd.routers.media import media_out, read_upload
from hyd.routers.surveys import ROOM_TYPES
from hyd.services.enquiry_flow import (
    OPEN_VISIT,
    TODO_VISIT,
    approvers,
    cancel_visit,
    day_bounds,
    may_approve,
    notify_assignee,
    notify_stage,
    notify_visit,
    open_visits,
    return_enquiry,
    visit_client,
    visit_counts,
    visit_order,
    visit_out,
    visits_out,
    when_text,
)
from hyd.services.lead_quotation import tell_quoters
from hyd.services.media import store_upload

router = APIRouter(tags=["site visits"])

VISITOR_PERMISSIONS = {"crm.manage", "survey.edit"}


def _can_manage(db: Session, p: Principal, v: SiteVisit) -> bool:
    if v.enquiry_id:
        return p.has("crm.manage")
    return p.has("projects.manage", v.project_id) and (p.has("projects.all") or v.project_id in member_project_ids(db, p))


def _load(db: Session, p: Principal, vid: uuid.UUID, *, manage: bool = False) -> SiteVisit:
    """The assigned person and enquiry managers can open a visit; anyone else gets a 404."""
    v = get_or_404(db, SiteVisit, vid, "Site visit")
    managed = _can_manage(db, p, v)
    if not managed and v.assigned_user_id != p.id:
        raise NotFound("Site visit")
    if manage and not managed:
        raise Forbidden()
    return v


def _load_as_visitor(db: Session, p: Principal, vid: uuid.UUID) -> SiteVisit:
    """Only the assigned person records a visit, so the report always comes from the person who went."""
    v = _load(db, p, vid)
    if v.assigned_user_id != p.id:
        raise Forbidden("Only the person assigned to this visit can record it", code="not_the_visitor")
    return v


def _load_on_site(db: Session, p: Principal, vid: uuid.UUID) -> SiteVisit:
    """Measurements and photos are added only during a visit that the client agreed to."""
    v = _load_as_visitor(db, p, vid)
    if v.status != "in_progress":
        raise Validation("Start the visit first", code="visit_not_started")
    if v.client_decision != "accepted":
        raise Validation("Record the client's approval before measuring or taking photos", code="visit_needs_approval")
    return v


def _check_assignee(db: Session, user_id: uuid.UUID) -> User:
    u = db.get(User, user_id)
    if u is None or not u.is_active or not effective_permissions(db, u)[0] & VISITOR_PERMISSIONS:
        raise Validation("This person cannot carry out site visits", {"assigned_user_id": "invalid"}, code="cannot_visit")
    return u


class VisitIn(BaseModel):
    enquiry_id: uuid.UUID | None = None
    project_id: uuid.UUID | None = None
    scheduled_at: AwareDatetime
    assigned_user_id: uuid.UUID
    priority: str = Field(default="normal", pattern="^(normal|high|urgent)$")
    address: str | None = Field(default=None, max_length=1000)
    notes: str | None = Field(default=None, max_length=4000)


@router.get("/site-visits/assignees")
def list_assignees(day: date | None = None, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    """People who may carry out a visit, with their roles and how many visits they already have that day."""
    p.require("crm.manage", "projects.manage")
    start, end = day_bounds(day)
    busy = dict(db.execute(select(SiteVisit.assigned_user_id, func.count()).where(
        SiteVisit.status.in_(OPEN_VISIT), SiteVisit.scheduled_at >= start, SiteVisit.scheduled_at < end)
        .group_by(SiteVisit.assigned_user_id)).all())
    users = db.scalars(select(User).where(User.is_active.is_(True)).order_by(User.display_name)).all()
    held = permissions_of(db, users)
    return [{"id": str(u.id), "display_name": u.display_name, "roles": held[u.id][1], "visits_that_day": busy.get(u.id, 0)}
            for u in users if held[u.id][0] & VISITOR_PERMISSIONS]


@router.post("/site-visits", status_code=201)
def schedule_visit(body: VisitIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    if bool(body.enquiry_id) == bool(body.project_id):
        raise Validation("Link the visit to an enquiry or a project", code="unknown_choice")
    if body.enquiry_id:
        authority = p.require("crm.manage")
    else:
        authority = ensure_project(db, p, body.project_id, "projects.manage")
    assignee = _check_assignee(db, body.assigned_user_id)
    v = SiteVisit(**body.model_dump(), created_by=p.id)
    e = None
    if body.enquiry_id:
        # Locked so that two people scheduling at once cannot create two open visits.
        e = db.scalar(select(Enquiry).where(Enquiry.id == body.enquiry_id).with_for_update())
        if e is None:
            raise NotFound("Enquiry")
        if open_visits(db, e.id):
            raise Conflict("visit_already_open", "This enquiry already has an open site visit. Reschedule that one instead.")
        advance("enquiry", e, "site_visit_scheduled", "schedule a site visit")
        if not v.address:
            v.address = e.site_address or (db.get(Property, e.property_id).address if e.property_id else None)
        e.site_address = e.site_address or v.address
    db.add(v)
    db.flush()
    notify_assignee(db, v, p, "site_visit.assigned", "Site visit assigned to you")
    if e:
        notify_stage(db, e, p, f"{when_text(v.scheduled_at)} · {assignee.display_name}", link=f"/visits/{v.id}")
    audit(db, "site_visit.scheduled", "site_visit", v.id, actor=p, authority=authority, project_id=v.project_id,
          assignee=v.assigned_user_id, at=v.scheduled_at)
    db.commit()
    return visit_out(db, v, detail=True)


@router.get("/site-visits")
def list_visits(start: date | None = None, end: date | None = None, status: str | None = None, mine: bool = False,
                params: PageParams = Depends(page_params), p: Principal = Depends(principal), db: Session = Depends(get_db)):
    """``status`` is one status, ``open`` for everything not finished, or ``todo`` for what still has to be done on
    site. Dates are days in the office time zone."""
    stmt = select(SiteVisit)
    visible = [SiteVisit.assigned_user_id == p.id]
    if not mine:
        if p.has("crm.manage"):
            visible.append(SiteVisit.enquiry_id.is_not(None))
        if p.has("projects.manage"):
            visible.append(SiteVisit.project_id.is_not(None) if p.has("projects.all")
                           else SiteVisit.project_id.in_(member_project_ids(db, p)))
    stmt = stmt.where(or_(*visible))
    if start:
        stmt = stmt.where(SiteVisit.scheduled_at >= day_bounds(start)[0])
    if end:
        stmt = stmt.where(SiteVisit.scheduled_at < day_bounds(end)[1])
    if status == "open":
        stmt = stmt.where(SiteVisit.status.in_(OPEN_VISIT))
    elif status == "todo":
        stmt = stmt.where(SiteVisit.status.in_(TODO_VISIT))
    elif status:
        stmt = stmt.where(SiteVisit.status == status)
    day = func.date(func.timezone(str(day_bounds()[0].tzinfo), SiteVisit.scheduled_at))
    past = status not in (None, "open", "todo", *OPEN_VISIT)
    stmt = stmt.order_by(day.desc() if past else day, *visit_order(), SiteVisit.id)

    def out(rows):
        with read_memo(db):
            return [o | {"can_approve": may_approve(db, p.id, v)} for v, o in zip(rows, visits_out(db, rows), strict=True)]

    return paginate(db, stmt, params, bulk=out)


@router.get("/site-visits/{vid}")
def get_visit(vid: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    v = _load(db, p, vid)
    return visit_out(db, v, detail=True) | {
        "can_manage": _can_manage(db, p, v), "can_approve": may_approve(db, p.id, v)}


class VisitPatch(BaseModel):
    scheduled_at: AwareDatetime | None = None
    assigned_user_id: uuid.UUID | None = None
    priority: str | None = Field(default=None, pattern="^(normal|high|urgent)$")
    address: str | None = Field(default=None, max_length=1000)
    notes: str | None = Field(default=None, max_length=4000)


@router.patch("/site-visits/{vid}")
def reschedule_visit(vid: uuid.UUID, body: VisitPatch, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    v = _load(db, p, vid, manage=True)
    if v.status != "scheduled":
        raise Validation("Only a visit that has not started can be changed", code="visit_already_started")
    changes = {k: x for k, x in body.model_dump(exclude_unset=True).items()
               if x is not None or k in ("address", "notes")}
    before_user, before_at = v.assigned_user_id, v.scheduled_at
    if changes.get("assigned_user_id"):
        _check_assignee(db, changes["assigned_user_id"])
    for k, x in changes.items():
        setattr(v, k, x)
    if v.assigned_user_id != before_user:
        if before_user:
            notify_assignee(db, v, p, "site_visit.reassigned", "A site visit was given to someone else", before_user)
        notify_assignee(db, v, p, "site_visit.assigned", "Site visit assigned to you")
    elif v.scheduled_at != before_at:
        notify_assignee(db, v, p, "site_visit.rescheduled", "Your site visit was rescheduled")
    if v.assigned_user_id != before_user or v.scheduled_at != before_at:
        notify_visit(db, v, p, "site_visit.changed", "Site visit changed",
                     f"{when_text(v.scheduled_at)} · {db.get(User, v.assigned_user_id).display_name}")
    audit(db, "site_visit.changed", "site_visit", v.id, actor=p, project_id=v.project_id, **changes)
    db.commit()
    return visit_out(db, v, detail=True)


# ---------------------------------------------------------------- on site
class StartIn(BaseModel):
    """Where the visitor's phone was, if it shared that. The approver sees when it did not."""

    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    accuracy_m: float | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def _pair(self):
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("latitude and longitude go together")
        return self


@router.post("/site-visits/{vid}/start")
def start_visit(vid: uuid.UUID, body: StartIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    v = _load_as_visitor(db, p, vid)
    if v.status != "scheduled":
        raise Validation("This visit has already started", code="visit_already_started")
    advance("site_visit", v, "in_progress", "start")
    v.started_at = utcnow()
    v.start_latitude, v.start_longitude, v.start_accuracy_m = body.latitude, body.longitude, body.accuracy_m
    if v.enquiry_id:
        e = db.get(Enquiry, v.enquiry_id)
        advance("enquiry", e, "site_visit_in_progress")
        notify_stage(db, e, p, link=f"/visits/{v.id}")
    audit(db, "site_visit.started", "site_visit", v.id, actor=p, project_id=v.project_id)
    db.commit()
    return visit_out(db, v, detail=True)


class ClientDecisionIn(BaseModel):
    decision: str = Field(pattern="^(accepted|declined)$")
    reason: str | None = Field(default=None, max_length=2000)


@router.post("/site-visits/{vid}/client-decision")
def client_decision(vid: uuid.UUID, body: ClientDecisionIn, p: Principal = Depends(principal),
                    db: Session = Depends(get_db)):
    """Whether the client agreed, on site, to have measurements and photos taken. Declining ends the visit."""
    v = _load_as_visitor(db, p, vid)
    if v.status != "in_progress":
        raise Validation("Start the visit first", code="visit_not_started")
    if v.client_decision:
        raise Conflict("decision_already_recorded", "The client's decision is already recorded")
    reason = (body.reason or "").strip()
    if body.decision == "declined" and not reason:
        raise Validation("A reason is required", {"reason": "required"}, code="reason_required")
    v.client_decision, v.client_decision_at = body.decision, utcnow()
    if body.decision == "declined":
        advance("site_visit", v, "declined", "decline")
        v.outcome, v.closed_at = reason, utcnow()
        return_enquiry(db, v)
        notify_visit(db, v, p, "site_visit.client_declined", "Client declined the site visit", reason[:160])
    else:
        notify_visit(db, v, p, "site_visit.client_accepted", "Client approved site measurements")
    audit(db, "site_visit.client_decision", "site_visit", v.id, actor=p, project_id=v.project_id, decision=body.decision)
    db.commit()
    return visit_out(db, v, detail=True)


FEET_IN = {"in": 1 / Decimal(12), "yd": Decimal(3), "m": FT_PER_M, "cm": FT_PER_M / 100}
SIDES = ("length", "width", "height")


class MeasurementIn(BaseModel):
    """A room, measured in feet and inches (``length_ft``, ``length_in``) or, in any other unit, as plain numbers
    (``length``, ``width``, ``height``). Sizes are kept in feet; the unit is kept to show them as they were entered."""

    room_name: str = Field(min_length=1, max_length=120)
    room_type: str = "other"
    unit: str = Field(default="ft", pattern="^(ft|in|yd|m|cm)$")
    length: Decimal | None = Field(default=None, ge=0, le=100000)
    width: Decimal | None = Field(default=None, ge=0, le=100000)
    height: Decimal | None = Field(default=None, ge=0, le=100000)
    length_ft: Decimal = Field(default=Decimal(0), ge=0, le=1000)
    length_in: Decimal = Field(default=Decimal(0), ge=0, lt=12)
    width_ft: Decimal = Field(default=Decimal(0), ge=0, le=1000)
    width_in: Decimal = Field(default=Decimal(0), ge=0, lt=12)
    height_ft: Decimal | None = Field(default=None, ge=0, le=100)
    height_in: Decimal | None = Field(default=None, ge=0, lt=12)
    notes: str | None = Field(default=None, max_length=2000)

    @field_validator("room_type")
    @classmethod
    def _room_type(cls, v: str) -> str:
        if v not in ROOM_TYPES:
            raise ValueError("unknown room type")
        return v

    def columns(self) -> dict:
        """The values to store, with every size in feet and the floor area worked out from them."""
        out = self.model_dump(exclude=set(SIDES))
        if self.unit != "ft":
            for side in SIDES:
                v = getattr(self, side)
                out[f"{side}_ft"] = None if v is None else (v * FEET_IN[self.unit]).quantize(Decimal("0.0001"))
                out[f"{side}_in"] = None if v is None and side == "height" else Decimal(0)
        for side, most in (("length", 1000), ("width", 1000), ("height", 100)):
            if (out[f"{side}_ft"] or 0) > most:
                raise Validation("This is too large for a room. Check the unit", {side: "too_large", f"{side}_ft": "too_large"},
                                 code="room_too_large")
        if not all((out[f"{side}_ft"] or 0) + (out[f"{side}_in"] or 0) for side in ("length", "width")):
            raise Validation("Enter a length and a width", {k: "required" for k in ("length", "width", "length_ft", "width_ft")},
                             code="room_size_needed")
        floor = Segment(out["length_ft"], out["length_in"], out["width_ft"], out["width_in"])
        return out | {"area_sqft": measure("sq_ft", [floor]).measured_area_sqft}


def _room(db: Session, v: SiteVisit, mid: uuid.UUID) -> SiteVisitMeasurement:
    m = db.get(SiteVisitMeasurement, mid)
    if m is None or m.visit_id != v.id:
        raise NotFound("Measurement")
    return m


@router.post("/site-visits/{vid}/measurements", status_code=201)
def add_measurement(vid: uuid.UUID, body: MeasurementIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    v = _load_on_site(db, p, vid)
    m = SiteVisitMeasurement(visit_id=v.id, **body.columns(), created_by=p.id)
    db.add(m)
    db.flush()
    audit(db, "site_visit.measured", "site_visit", v.id, actor=p, project_id=v.project_id, room=m.room_name)
    db.commit()
    return visit_out(db, v, detail=True) | {"measurement_id": str(m.id)}


@router.put("/site-visits/{vid}/measurements/{mid}")
def change_measurement(vid: uuid.UUID, mid: uuid.UUID, body: MeasurementIn, p: Principal = Depends(principal),
                       db: Session = Depends(get_db)):
    v = _load_on_site(db, p, vid)
    m = _room(db, v, mid)
    for k, value in body.columns().items():
        setattr(m, k, value)
    audit(db, "site_visit.measurement_changed", "site_visit", v.id, actor=p, project_id=v.project_id, room=m.room_name)
    db.commit()
    return visit_out(db, v, detail=True)


@router.post("/site-visits/{vid}/measurements/{mid}/delete")
def delete_measurement(vid: uuid.UUID, mid: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    v = _load_on_site(db, p, vid)
    m = _room(db, v, mid)
    audit(db, "site_visit.measurement_removed", "site_visit", v.id, actor=p, project_id=v.project_id, room=m.room_name)
    db.delete(m)
    db.commit()
    return visit_out(db, v, detail=True)


@router.post("/site-visits/{vid}/photos", status_code=201)
def add_photo(vid: uuid.UUID, file: UploadFile = File(...), caption: str | None = Form(None, max_length=2000),
              taken_at: datetime | None = Form(None), measurement_id: uuid.UUID | None = Form(None),
              p: Principal = Depends(principal), db: Session = Depends(get_db)):
    """A photo of one measured room when ``measurement_id`` is given, otherwise of the site in general."""
    v = _load_on_site(db, p, vid)
    room = _room(db, v, measurement_id) if measurement_id else None
    m = store_upload(db, data=read_upload(file), filename=file.filename, kind="photo", project_id=v.project_id,
                     uploaded_by=p.id, caption=caption, site_visit_id=v.id, visit_room_id=room.id if room else None)
    m.taken_at = taken_at
    audit(db, "media.uploaded", "media", m.id, actor=p, project_id=v.project_id, kind="photo", site_visit=v.id)
    db.commit()
    return media_out(db, m)


def _photo(db: Session, v: SiteVisit, mid: uuid.UUID) -> MediaAsset:
    m = db.get(MediaAsset, mid)
    if m is None or m.site_visit_id != v.id or m.status != "active":
        raise NotFound("Photo")
    return m


class PhotoIn(BaseModel):
    caption: str | None = Field(default=None, max_length=2000)
    measurement_id: uuid.UUID | None = None


@router.put("/site-visits/{vid}/photos/{mid}")
def change_photo(vid: uuid.UUID, mid: uuid.UUID, body: PhotoIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    """Changes the caption, or moves the photo to another room."""
    v = _load_on_site(db, p, vid)
    m = _photo(db, v, mid)
    m.caption = body.caption
    m.visit_room_id = _room(db, v, body.measurement_id).id if body.measurement_id else None
    audit(db, "media.updated", "media", m.id, actor=p, project_id=v.project_id, site_visit=v.id)
    db.commit()
    return visit_out(db, v, detail=True)


@router.post("/site-visits/{vid}/photos/{mid}/delete")
def remove_photo(vid: uuid.UUID, mid: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    v = _load_on_site(db, p, vid)
    m = _photo(db, v, mid)
    m.status = "withdrawn"
    audit(db, "media.withdrawn", "media", m.id, actor=p, project_id=v.project_id, site_visit=v.id)
    db.commit()
    return visit_out(db, v, detail=True)


class SubmitIn(BaseModel):
    summary: str | None = Field(default=None, max_length=4000)


@router.post("/site-visits/{vid}/submit")
def submit_visit(vid: uuid.UUID, body: SubmitIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    """The visitor reports the visit as done. It counts, and the lead moves on, only once it is approved."""
    v = _load_on_site(db, p, vid)
    photos, rooms = visit_counts(db, [v])[v.id]
    if not photos or not rooms:
        raise Validation("Add at least one photo and one room measurement before submitting the visit",
                         code="visit_incomplete")
    advance("site_visit", v, "submitted", "submit")
    v.outcome, v.submitted_at, v.review_note = body.summary, utcnow(), None
    link = f"/visits/{v.id}"
    detail = f"{photos} photo{'s' if photos != 1 else ''}, {rooms} room{'s' if rooms != 1 else ''} measured"
    if v.start_latitude is None:
        detail += ", location not shared"
    notify(db, approvers(db, v), "site_visit.to_approve", "Site visit to approve", link=link, project_id=v.project_id,
           body=" · ".join((visit_client(db, v).name, detail, p.user.display_name)))
    if v.enquiry_id:
        e = db.get(Enquiry, v.enquiry_id)
        advance("enquiry", e, "site_visit_review")
        notify_stage(db, e, p, detail, link=link, skip=approvers(db, v))
    audit(db, "site_visit.submitted", "site_visit", v.id, actor=p, project_id=v.project_id, photos=photos, rooms=rooms,
          location_shared=v.start_latitude is not None)
    db.commit()
    return visit_out(db, v, detail=True)


def _load_for_review(db: Session, p: Principal, vid: uuid.UUID) -> SiteVisit:
    v = _load(db, p, vid)
    if v.status != "submitted":
        raise Validation("This visit is not waiting for approval", code="visit_not_submitted")
    if p.id not in approvers(db, v):
        if v.assigned_user_id == p.id:
            raise Forbidden("An independent person must approve this visit", code="self_approval_forbidden")
        raise Forbidden()
    v.reviewed_by, v.reviewed_at = p.id, utcnow()
    return v


@router.post("/site-visits/{vid}/approve")
def approve_visit(vid: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    v = _load_for_review(db, p, vid)
    advance("site_visit", v, "completed", "approve")
    v.closed_at = utcnow()
    if v.enquiry_id:
        e = db.get(Enquiry, v.enquiry_id)
        advance("enquiry", e, "site_visit_completed")
        visitor = db.get(User, v.assigned_user_id).display_name
        told = tell_quoters(db, e, visitor)
        notify_stage(db, e, p, f"visited by {visitor}", link=f"/visits/{v.id}", skip=told)
    notify_assignee(db, v, p, "site_visit.approved", "Your site visit was approved")
    audit(db, "site_visit.approved", "site_visit", v.id, actor=p, project_id=v.project_id,
          self_approved=v.assigned_user_id == p.id)
    db.commit()
    return visit_out(db, v, detail=True)


class ReturnIn(BaseModel):
    reason: str = Field(min_length=1, max_length=2000)


@router.post("/site-visits/{vid}/return")
def return_visit(vid: uuid.UUID, body: ReturnIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    """Sends the visit back to the visitor, who can add what is missing and submit again."""
    v = _load_for_review(db, p, vid)
    advance("site_visit", v, "in_progress", "return")
    v.review_note = body.reason
    if v.enquiry_id:
        advance("enquiry", db.get(Enquiry, v.enquiry_id), "site_visit_in_progress")
    notify_visit(db, v, p, "site_visit.sent_back", "Site visit sent back", body.reason[:160])
    notify(db, [v.assigned_user_id], "site_visit.returned", "Your site visit was not approved yet", link=f"/visits/{v.id}",
           body=f"{visit_client(db, v).name} · {body.reason[:160]}", project_id=v.project_id, exclude=p.id)
    audit(db, "site_visit.returned", "site_visit", v.id, actor=p, project_id=v.project_id, reason=body.reason)
    db.commit()
    return visit_out(db, v, detail=True)


class CancelIn(BaseModel):
    reason: str = Field(min_length=1, max_length=2000)


@router.post("/site-visits/{vid}/cancel")
def cancel(vid: uuid.UUID, body: CancelIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    v = _load(db, p, vid)
    cancel_visit(db, v, p, body.reason)
    return_enquiry(db, v)
    notify_visit(db, v, p, "site_visit.called_off", "Site visit cancelled", body.reason[:160])
    db.commit()
    return visit_out(db, v, detail=True)
