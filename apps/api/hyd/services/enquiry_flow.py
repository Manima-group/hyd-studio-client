"""Enquiry stages and site visits: who is told what, and what moves from a visit into the project.

Every stage change is announced to the administrators (``admin.users``) and to the person who owns the
enquiry. Administrators are told even about changes they made themselves, so their list is a full record.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from hyd.config import get_settings
from hyd.core.common import notify, users_with_permission
from hyd.core.deps import Principal, audit
from hyd.core.serialize import dump
from hyd.core.workflow import advance
from hyd.db import utcnow
from hyd.models import Client, Enquiry, MediaAsset, Project, Room, SiteVisit, SiteVisitMeasurement, User
from hyd.services.site_location import directions_url

OPEN_VISIT = ("scheduled", "in_progress", "submitted")
TODO_VISIT = ("scheduled", "in_progress")  # still waiting on the visitor
PRIORITY_RANK = {"urgent": 0, "high": 1, "normal": 2}
STAGE_TITLES = {
    "new": "New enquiry", "contacted": "Client contacted", "site_visit_scheduled": "Site visit scheduled",
    "site_visit_in_progress": "Site visit started",
    "site_visit_review": "Site visit awaiting approval", "site_visit_completed": "Site visit completed",
    "requirements_captured": "Requirements captured", "estimate_requested": "Estimate requested",
    "quotation_draft": "Quotation started", "quotation_sent": "Quotation sent to the client",
    "won": "Lead won", "converted": "Project started", "lost": "Lead lost", "cancelled": "Enquiry cancelled",
}


def local_tz() -> ZoneInfo:
    return ZoneInfo(get_settings().timezone)


def day_bounds(day: date | None = None) -> tuple[datetime, datetime]:
    """Start and end of a calendar day in the organization's time zone (today by default)."""
    tz = local_tz()
    start = datetime.combine(day or utcnow().astimezone(tz).date(), time.min, tzinfo=tz)
    return start, start + timedelta(days=1)


def when_text(at: datetime) -> str:
    return at.astimezone(local_tz()).strftime("%d %b, %I:%M %p")


def _name(db: Session, user_id: uuid.UUID | None) -> str | None:
    user = db.get(User, user_id) if user_id else None
    return user.display_name if user else None


def visit_client(db: Session, v: SiteVisit) -> Client | None:
    parent = db.get(Enquiry, v.enquiry_id) if v.enquiry_id else db.get(Project, v.project_id)
    return db.get(Client, parent.client_id)


def _tell_admins(db: Session, e: Enquiry, actor: Principal | None, kind: str, title: str, detail: str | None, link: str,
                 project_id: uuid.UUID | None = None, skip: set[uuid.UUID] | None = None) -> set[uuid.UUID]:
    """``actor`` is None when the client did it. Returns who was told."""
    client = db.get(Client, e.client_id)
    body = " · ".join(x for x in (client.name, detail, actor.user.display_name if actor else None) if x)
    admins = set(users_with_permission(db, "admin.users"))
    others = {e.owner_user_id} - {actor.id if actor else None, None}
    people = (admins | others) - (skip or set())
    notify(db, people, kind, title, body=body, link=link, project_id=project_id)
    return people


def notify_stage(db: Session, e: Enquiry, actor: Principal | None, detail: str | None = None, *, link: str | None = None,
                 project_id: uuid.UUID | None = None, skip: set[uuid.UUID] | None = None) -> set[uuid.UUID]:
    """``skip`` leaves out people who are already being told in another way."""
    if detail and len(detail) > 160:
        detail = detail[:157] + "..."
    return _tell_admins(db, e, actor, f"enquiry.{e.status}", STAGE_TITLES[e.status], detail,
                 link or (f"/projects/{project_id}" if project_id else f"/enquiries/{e.id}"), project_id, skip)


def notify_visit(db: Session, v: SiteVisit, actor: Principal, kind: str, title: str, detail: str | None = None) -> None:
    """A visit event that is not itself an enquiry stage, such as the client's decision."""
    if v.enquiry_id:
        _tell_admins(db, db.get(Enquiry, v.enquiry_id), actor, kind, title, detail, f"/visits/{v.id}")


def notify_assignee(db: Session, v: SiteVisit, actor: Principal, kind: str, title: str,
                    user_id: uuid.UUID | None = None) -> None:
    client = visit_client(db, v)
    body = " · ".join(x for x in (client.name, when_text(v.scheduled_at), v.address) if x)
    notify(db, [user_id or v.assigned_user_id], kind, title, body=body, link=f"/visits/{v.id}", exclude=actor.id)


# ---------------------------------------------------------------- visits
def open_visits(db: Session, enquiry_id: uuid.UUID) -> list[SiteVisit]:
    return list(db.scalars(select(SiteVisit).where(SiteVisit.enquiry_id == enquiry_id,
                                                   SiteVisit.status.in_(OPEN_VISIT))))


def cancel_visit(db: Session, v: SiteVisit, actor: Principal, reason: str | None) -> None:
    old = advance("site_visit", v, "cancelled", "cancel")
    v.outcome, v.closed_at = reason, utcnow()
    notify_assignee(db, v, actor, "site_visit.cancelled", "Your site visit was cancelled")
    audit(db, "site_visit.cancelled", "site_visit", v.id, actor=actor, project_id=v.project_id, frm=old, reason=reason)


def return_enquiry(db: Session, v: SiteVisit) -> Enquiry | None:
    """After a declined or cancelled visit the lead goes back to where it was before the visit."""
    if not v.enquiry_id:
        return None
    e = db.get(Enquiry, v.enquiry_id)
    visited = db.scalar(select(SiteVisit.id).where(SiteVisit.enquiry_id == e.id, SiteVisit.status == "completed").limit(1))
    advance("enquiry", e, "site_visit_completed" if visited else "contacted")
    return e


def approvers(db: Session, v: SiteVisit) -> set[uuid.UUID]:
    """Who may approve this visit: everyone with ``visits.approve`` (administrators), also for a visit they made themselves.

    Only if the office has no such person does it go to an enquiry or project manager, and then never to the visitor."""
    def active(perm: str) -> set[uuid.UUID]:
        return {u for u in users_with_permission(db, perm, v.project_id) if db.get(User, u).is_active}

    return active("visits.approve") or active("crm.manage" if v.enquiry_id else "projects.manage") - {v.assigned_user_id}


def may_approve(db: Session, user_id: uuid.UUID, v: SiteVisit) -> bool:
    return v.status == "submitted" and user_id in approvers(db, v)


def visit_counts(db: Session, v: SiteVisit) -> tuple[int, int]:
    photos = db.scalar(select(func.count()).select_from(MediaAsset).where(
        MediaAsset.site_visit_id == v.id, MediaAsset.status == "active"))
    rooms = db.scalar(select(func.count()).select_from(SiteVisitMeasurement).where(SiteVisitMeasurement.visit_id == v.id))
    return photos, rooms


def visit_out(db: Session, v: SiteVisit, *, detail: bool = False) -> dict:
    client = visit_client(db, v)
    e = db.get(Enquiry, v.enquiry_id) if v.enquiry_id else None
    photos, rooms = visit_counts(db, v)
    site = e or db.get(Project, v.project_id)
    out = dump(v, directions_url=directions_url(site, v.address),
               client_name=client.name, client_phone=client.phone, assignee_name=_name(db, v.assigned_user_id),
               reviewer_name=_name(db, v.reviewed_by),
               requirements=e.requirements if e else None, enquiry_status=e.status if e else None,
               photo_count=photos, measurement_count=rooms,
               overdue=v.status == "scheduled" and v.scheduled_at < utcnow())
    if detail:
        from hyd.routers.media import media_out

        out["measurements"] = [dump(m) for m in db.scalars(select(SiteVisitMeasurement).where(
            SiteVisitMeasurement.visit_id == v.id).order_by(SiteVisitMeasurement.created_at))]
        out["photos"] = [media_out(db, m) for m in db.scalars(select(MediaAsset).where(
            MediaAsset.site_visit_id == v.id, MediaAsset.status == "active").order_by(MediaAsset.created_at))]
    return out


def visit_order():
    """Day-list order: the most urgent first, then by time."""
    return case(PRIORITY_RANK, value=SiteVisit.priority, else_=2), SiteVisit.scheduled_at


def carry_into_project(db: Session, v: SiteVisit, project_id: uuid.UUID) -> None:
    """The project starts with the rooms and photos from the visit, so nobody enters them twice."""
    rows = db.scalars(select(SiteVisitMeasurement).where(SiteVisitMeasurement.visit_id == v.id)
                      .order_by(SiteVisitMeasurement.created_at))
    rooms: dict[uuid.UUID, uuid.UUID] = {}
    for i, m in enumerate(rows):
        size = room_size(m)
        if m.height_ft is not None:
            size += f", height {_ft(m.height_ft, m.height_in)}"
        room = Room(project_id=project_id, name=m.room_name, room_type=m.room_type, sort=i,
                    notes="\n".join(x for x in (size, m.notes) if x))
        db.add(room)
        db.flush()
        rooms[m.id] = room.id
    for photo in db.scalars(select(MediaAsset).where(MediaAsset.site_visit_id == v.id)):
        photo.project_id = project_id
        photo.room_id = rooms.get(photo.visit_room_id)


PER_FOOT = {"yd": 1 / 3, "m": 0.3048, "cm": 30.48, "in": 12}


def room_size(m: SiteVisitMeasurement) -> str:
    """The size in the unit it was measured in."""
    if m.unit in PER_FOOT:
        length, width = (round(float(x) * PER_FOOT[m.unit], 2) for x in
                         (m.length_ft + m.length_in / 12, m.width_ft + m.width_in / 12))
        return f"{length:g} x {width:g} {m.unit}"
    return f"{_ft(m.length_ft, m.length_in)} x {_ft(m.width_ft, m.width_in)}"


def _ft(ft, inches) -> str:
    return f"{float(ft):g}'" + (f" {float(inches):g}\"" if inches else "")
