"""The quotation of a lead. It is priced and agreed before there is a project: the client's approval wins the lead.

Quotations, client access and the visit's rooms all hang on a project record, so the lead gets one early, in the status
``quoting``. It stays out of the project lists and counts, carries the quotation's number instead of a project code, and
becomes a planned project when the team starts it. Lead stages follow the quotation, nobody sets them by hand.
"""

from __future__ import annotations

import uuid

from sqlalchemy import case, select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.orm import Session

from hyd.core.common import next_number, notify, users_with_permission
from hyd.core.deps import Principal, audit
from hyd.core.errors import Validation
from hyd.core.workflow import advance
from hyd.models import (
    AccessGrant,
    Client,
    Enquiry,
    Project,
    ProjectMember,
    Property,
    QuotationLine,
    QuotationVersion,
    SiteVisit,
    SiteVisitMeasurement,
)
from hyd.services import invoicing
from hyd.services.enquiry_flow import carry_into_project, notify_stage, room_size
from hyd.services.office_team import join_project

TO_QUOTE = ("site_visit_completed", "requirements_captured", "estimate_requested")
OPEN = ("new", "contacted", "site_visit_scheduled", "site_visit_in_progress", "site_visit_review", *TO_QUOTE)
QUOTING = ("quotation_draft", "quotation_sent")
WITH_CLIENT = ("issued", "correction_requested", "new_requested")


def quoting_project(db: Session, enquiry_id: uuid.UUID) -> Project | None:
    return db.scalar(select(Project).where(Project.enquiry_id == enquiry_id, Project.status == "quoting")
                     .order_by(Project.created_at.desc()).limit(1))


def last_visit(db: Session, enquiry_id: uuid.UUID) -> SiteVisit | None:
    return db.scalar(select(SiteVisit).where(SiteVisit.enquiry_id == enquiry_id, SiteVisit.status == "completed")
                     .order_by(SiteVisit.closed_at.desc()).limit(1))


def latest_visit(db: Session, enquiry_id: uuid.UUID) -> SiteVisit | None:
    """What is known of the site so far: the approved visit, or else the one that is planned or under way."""
    return last_visit(db, enquiry_id) or db.scalar(
        select(SiteVisit).where(SiteVisit.enquiry_id == enquiry_id, SiteVisit.status != "cancelled")
        .order_by(SiteVisit.created_at.desc()).limit(1))


def latest_visits(db: Session, enquiry_ids: list[uuid.UUID]) -> dict[uuid.UUID, SiteVisit]:
    """``latest_visit`` for many leads in one query. Leads without a visit are left out."""
    rows = db.scalars(
        select(SiteVisit).where(SiteVisit.enquiry_id.in_(enquiry_ids), SiteVisit.status != "cancelled")
        .ext(distinct_on(SiteVisit.enquiry_id))
        .order_by(SiteVisit.enquiry_id, (SiteVisit.status == "completed").desc(),
                  case((SiteVisit.status == "completed", SiteVisit.closed_at)).desc().nulls_last(),
                  SiteVisit.created_at.desc()))
    return {v.enquiry_id: v for v in rows}


def buyer_of(c: Client, address: str | None) -> dict:
    return {"name": c.name, "address": c.billing_address or address, "gstin": c.gstin, "phone": c.phone,
            "email": c.email}


def follow_client(db: Session, c: Client, before: dict) -> None:
    """Drafts keep up with the client's details. What was changed on the draft itself is left alone, and a quotation
    that was sent stays as the client saw it."""
    after = buyer_of(c, None)
    for v in db.scalars(select(QuotationVersion).join(Project, Project.id == QuotationVersion.project_id)
                        .where(Project.client_id == c.id, QuotationVersion.status == "draft")):
        v.buyer = v.buyer | {k: after[k] for k in after if after[k] != before[k] and v.buyer.get(k) == before[k]}
    for pr in db.scalars(select(Project).where(Project.client_id == c.id, Project.status == "quoting",
                                               Project.title == before["name"])):
        old, pr.title = site_label(pr), c.name
        _relabel(db, pr, old)


def follow_site(db: Session, e: Enquiry) -> None:
    """The lead's quotation keeps up with the place of its site."""
    pr = quoting_project(db, e.id)
    if pr is None:
        return
    old = site_label(pr)
    pr.site_address = e.site_address
    pr.site_latitude, pr.site_longitude, pr.site_map_url = e.site_latitude, e.site_longitude, e.site_map_url
    _relabel(db, pr, old)


def site_label(pr: Project) -> str:
    return pr.title + (f" · {pr.site_address}" if pr.site_address else "")


def _relabel(db: Session, pr: Project, old: str) -> None:
    for v in db.scalars(select(QuotationVersion).where(QuotationVersion.project_id == pr.id,
                                                       QuotationVersion.status == "draft")):
        if v.site_label == old:
            v.site_label = site_label(pr)


def tell_quoters(db: Session, e: Enquiry, visitor: str) -> set[uuid.UUID]:
    """The visit is approved, so whoever prepares quotations has the next step."""
    people = set(users_with_permission(db, "quote.manage"))
    notify(db, people, "quotation.to_prepare", "Site visit approved: prepare the quotation",
           body=f"{db.get(Client, e.client_id).name} · visited by {visitor}", link=f"/quotation-leads/{e.id}")
    return people


def project_for_lead(db: Session, e: Enquiry, p: Principal, *, title: str, status: str, code: str,
                     manager_id: uuid.UUID, site_address: str | None = None) -> Project:
    prop = db.get(Property, e.property_id) if e.property_id else None
    visit = last_visit(db, e.id)
    pr = Project(code=code, title=title, status=status, client_id=e.client_id, property_id=e.property_id,
                 enquiry_id=e.id, manager_user_id=manager_id,
                 site_address=(site_address or e.site_address or (prop.address if prop else None)
                               or (visit.address if visit else None)),
                 site_latitude=e.site_latitude, site_longitude=e.site_longitude, site_map_url=e.site_map_url)
    db.add(pr)
    db.flush()
    add_members(db, pr, p, {p.id, manager_id})
    join_project(db, pr, p)
    if visit:
        carry_into_project(db, visit, pr.id)
    return pr


def add_members(db: Session, pr: Project, p: Principal, users: set[uuid.UUID]) -> None:
    have = set(db.scalars(select(ProjectMember.user_id).where(ProjectMember.project_id == pr.id,
                                                              ProjectMember.removed_at.is_(None))))
    for uid in users - have:
        db.add(ProjectMember(project_id=pr.id, user_id=uid, responsibility="management", added_by=p.id))


def open_quoting(db: Session, e: Enquiry, p: Principal) -> tuple[Project, str]:
    """The record the lead's quotation is prepared on, and the number of that quotation."""
    if e.status not in TO_QUOTE:
        raise Validation("The quotation follows an approved site visit", code="quote_needs_visit")
    number = next_number(db, "quotation")
    pr = project_for_lead(db, e, p, title=db.get(Client, e.client_id).name, status="quoting", code=number,
                          manager_id=e.owner_user_id or p.id)
    advance("enquiry", e, "quotation_draft")
    notify_stage(db, e, p, number)
    return pr, number


def visited_rooms(db: Session, enquiry_id: uuid.UUID, version_id: uuid.UUID) -> list[QuotationLine]:
    """One line for each measured room, with its size and floor area. Only the work and the rate are left to fill in."""
    visit = last_visit(db, enquiry_id)
    rooms = db.scalars(select(SiteVisitMeasurement).where(SiteVisitMeasurement.visit_id == visit.id)
                       .order_by(SiteVisitMeasurement.created_at)) if visit else []
    return [QuotationLine(version_id=version_id, group_name=m.room_name, group_sort=i, sort=i,
                          description=f"Interior work: {m.room_name}", dimensions=room_size(m), unit="sq_ft",
                          quantity=round(m.area_sqft, 2), rate=0) for i, m in enumerate(rooms)]


def follow_quotation(db: Session, project_id: uuid.UUID, actor: Principal, detail: str | None = None) -> None:
    """Moves the lead between "in preparation" and "with the client" after its quotation changed."""
    pr = db.get(Project, project_id)
    e = db.get(Enquiry, pr.enquiry_id) if pr.status == "quoting" and pr.enquiry_id else None
    if e is None or e.status not in QUOTING:
        return
    latest: dict[uuid.UUID, str] = {}
    for v in db.scalars(select(QuotationVersion).where(QuotationVersion.project_id == pr.id)
                        .order_by(QuotationVersion.revision)):
        latest[v.quotation_id] = v.status
    to = "quotation_sent" if any(s in WITH_CLIENT for s in latest.values()) else "quotation_draft"
    if to != e.status:
        advance("enquiry", e, to)
        if to == "quotation_sent":
            notify_stage(db, e, actor, detail)


def win_lead(db: Session, pr: Project, detail: str) -> set[uuid.UUID]:
    """The client approved the quotation, which is what wins the lead. Returns who was told."""
    e = db.get(Enquiry, pr.enquiry_id) if pr.status == "quoting" and pr.enquiry_id else None
    if e is None or e.status not in QUOTING:
        return set()
    if e.status == "quotation_draft":  # another revision was being prepared when the client approved this one
        advance("enquiry", e, "quotation_sent")
    advance("enquiry", e, "won")
    told = notify_stage(db, e, None, detail)
    audit(db, "enquiry.won", "enquiry", e.id, project_id=pr.id)
    return told


def close_quoting(db: Session, e: Enquiry, p: Principal, reason: str | None) -> None:
    """A lost or cancelled lead takes its quotation back, so the client can no longer approve it."""
    from hyd.routers.client_access import revoke_sessions

    pr = quoting_project(db, e.id)
    if pr is None:
        return
    for v in db.scalars(select(QuotationVersion).where(QuotationVersion.project_id == pr.id, QuotationVersion.status.in_(
            ["draft", "review", *WITH_CLIENT]))):
        advance("quotation", v, "withdrawn", "withdraw")
        v.status_reason = reason
        invoicing.drop_drafts(db, v.quotation_id)
    for g in db.scalars(select(AccessGrant).where(AccessGrant.project_id == pr.id, AccessGrant.status == "active")):
        g.status, g.revoked_by, g.revoked_reason = "revoked", p.id, reason
        revoke_sessions(db, g.id)
    advance("project", pr, "cancelled")
    pr.closed_reason = reason
    audit(db, "quotation.closed_with_lead", "project", pr.id, actor=p, project_id=pr.id, reason=reason)
