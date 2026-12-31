import uuid
from datetime import date, datetime
from decimal import Decimal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from hyd.core.bulk import load, read_memo
from hyd.core.common import PageParams, like, next_number, page_params, paginate
from hyd.core.deps import Principal, audit, get_or_404, principal
from hyd.core.errors import Validation
from hyd.core.serialize import dump
from hyd.core.workflow import advance
from hyd.db import get_db
from hyd.models import Client, CommunicationLog, Enquiry, Project, Property, SiteVisit
from hyd.services.enquiry_flow import cancel_visit, may_approve, notify_stage, open_visits, visits_out
from hyd.services.lead_quotation import (
    add_members,
    buyer_of,
    close_quoting,
    follow_client,
    follow_site,
    project_for_lead,
    quoting_project,
)
from hyd.services.site_location import SiteLocationIn, directions_url, set_location

router = APIRouter(tags=["crm"])


class ClientIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    phone: str | None = Field(default=None, max_length=30)
    alt_phone: str | None = Field(default=None, max_length=30)
    email: EmailStr | None = None
    gstin: str | None = Field(default=None, pattern=r"^[0-9]{2}[A-Z0-9]{13}$")
    billing_address: str | None = None
    preferred_language: str | None = Field(default=None, pattern="^(en|te|hi)$")
    notes: str | None = None


@router.get("/clients")
def list_clients(q: str | None = None, params: PageParams = Depends(page_params), p: Principal = Depends(principal),
                 db: Session = Depends(get_db)):
    p.require("crm.manage")
    stmt = select(Client).order_by(Client.name)
    if q:
        stmt = stmt.where(or_(Client.name.ilike(like(q)), Client.phone.ilike(like(q)), Client.email.ilike(like(q))))
    return paginate(db, stmt, params, dump)


@router.post("/clients", status_code=201)
def create_client(body: ClientIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    authority = p.require("crm.manage")
    c = Client(**body.model_dump(), created_by=p.id)
    db.add(c)
    db.flush()
    audit(db, "client.created", "client", c.id, actor=p, authority=authority)
    db.commit()
    return dump(c)


@router.get("/clients/{client_id}")
def get_client(client_id: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    p.require("crm.manage")
    c = get_or_404(db, Client, client_id)
    props = [dump(x) for x in db.scalars(select(Property).where(Property.client_id == c.id))]
    enqs = [dump(x) for x in db.scalars(select(Enquiry).where(Enquiry.client_id == c.id)
                                         .order_by(Enquiry.created_at.desc()))]
    projects = [{"id": str(x.id), "code": x.code, "title": x.title, "status": x.status}
                for x in db.scalars(select(Project).where(Project.client_id == c.id))]
    return dump(c, properties=props, enquiries=enqs, projects=projects)


@router.patch("/clients/{client_id}")
def update_client(client_id: uuid.UUID, body: ClientIn, p: Principal = Depends(principal),
                  db: Session = Depends(get_db)):
    authority = p.require("crm.manage")
    c = get_or_404(db, Client, client_id)
    before = buyer_of(c, None)
    for k, v in body.model_dump().items():
        setattr(c, k, v)
    follow_client(db, c, before)
    audit(db, "client.updated", "client", c.id, actor=p, authority=authority)
    db.commit()
    return dump(c)


class PropertyIn(BaseModel):
    label: str = Field(min_length=1, max_length=200)
    property_type: str | None = Field(default=None, max_length=40)
    address: str | None = None
    floor_area: Decimal | None = Field(default=None, gt=0)
    floor_area_unit: str = Field(default="sq_ft", pattern="^(sq_ft|sq_m)$")
    floors: int | None = Field(default=None, ge=0)
    notes: str | None = None


@router.post("/clients/{client_id}/properties", status_code=201)
def add_property(client_id: uuid.UUID, body: PropertyIn, p: Principal = Depends(principal),
                 db: Session = Depends(get_db)):
    authority = p.require("crm.manage")
    get_or_404(db, Client, client_id)
    pr = Property(client_id=client_id, **body.model_dump())
    db.add(pr)
    db.flush()
    audit(db, "property.created", "property", pr.id, actor=p, authority=authority)
    db.commit()
    return dump(pr)


@router.patch("/properties/{property_id}")
def update_property(property_id: uuid.UUID, body: PropertyIn, p: Principal = Depends(principal),
                    db: Session = Depends(get_db)):
    authority = p.require("crm.manage")
    pr = get_or_404(db, Property, property_id)
    for k, v in body.model_dump().items():
        setattr(pr, k, v)
    audit(db, "property.updated", "property", pr.id, actor=p, authority=authority)
    db.commit()
    return dump(pr)


class EnquiryIn(BaseModel):
    client_id: uuid.UUID
    property_id: uuid.UUID | None = None
    source: str | None = Field(default=None, max_length=60)
    owner_user_id: uuid.UUID | None = None
    budget_min: Decimal | None = Field(default=None, ge=0)
    budget_max: Decimal | None = Field(default=None, ge=0)
    requirements: str | None = None
    preferences: str | None = None
    next_followup_at: datetime | None = None
    site_address: str | None = Field(default=None, max_length=1000)
    site_location: str | None = Field(default=None, max_length=2000)


def _enquiries_out(db: Session, rows: list[Enquiry]) -> list[dict]:
    clients = load(db, Client, (e.client_id for e in rows))
    quoting = {}
    for pr in db.scalars(select(Project).where(Project.enquiry_id.in_([e.id for e in rows]), Project.status == "quoting")
                         .order_by(Project.created_at)):  # the newest one wins
        quoting[pr.enquiry_id] = pr.id
    return [dump(e, client_name=clients[e.client_id].name, client_phone=clients[e.client_id].phone,
                 directions_url=directions_url(e), quoting_project_id=quoting.get(e.id)) for e in rows]


def _enquiry_out(db: Session, e: Enquiry) -> dict:
    return _enquiries_out(db, [e])[0]


@router.get("/enquiries")
def list_enquiries(status: str | None = None, q: str | None = None, params: PageParams = Depends(page_params),
                   p: Principal = Depends(principal), db: Session = Depends(get_db)):
    p.require("crm.manage")
    stmt = select(Enquiry).join(Client, Client.id == Enquiry.client_id).order_by(Enquiry.created_at.desc())
    if status:
        stmt = stmt.where(Enquiry.status == status)
    if q:
        stmt = stmt.where(or_(Client.name.ilike(like(q)), Client.phone.ilike(like(q)), Enquiry.requirements.ilike(like(q))))
    return paginate(db, stmt, params, bulk=lambda rows: _enquiries_out(db, rows))


@router.post("/enquiries", status_code=201)
def create_enquiry(body: EnquiryIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    authority = p.require("crm.manage")
    get_or_404(db, Client, body.client_id)
    if body.budget_min and body.budget_max and body.budget_min > body.budget_max:
        raise Validation("Minimum budget exceeds maximum", {"budget_min": "invalid"}, code="budget_range")
    e = Enquiry(**body.model_dump(exclude={"owner_user_id", "site_location"}), owner_user_id=body.owner_user_id or p.id)
    set_location(e, body.site_location)
    db.add(e)
    db.flush()
    audit(db, "enquiry.created", "enquiry", e.id, actor=p, authority=authority)
    notify_stage(db, e, p, e.requirements)
    db.commit()
    return _enquiry_out(db, e)


@router.get("/enquiries/{eid}")
def get_enquiry(eid: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    p.require("crm.manage")
    e = get_or_404(db, Enquiry, eid)
    logs = [dump(x) for x in db.scalars(select(CommunicationLog).where(CommunicationLog.enquiry_id == e.id)
                                         .order_by(CommunicationLog.created_at.desc()))]
    rows = db.scalars(select(SiteVisit).where(SiteVisit.enquiry_id == e.id).order_by(SiteVisit.scheduled_at.desc())).all()
    with read_memo(db):
        visits = [out | {"can_approve": may_approve(db, p.id, x)} for x, out in
                  zip(rows, visits_out(db, rows, detail=True), strict=True)]
    return _enquiry_out(db, e) | {"communications": logs, "site_visits": visits}


class EnquiryPatch(BaseModel):
    property_id: uuid.UUID | None = None
    source: str | None = None
    owner_user_id: uuid.UUID | None = None
    budget_min: Decimal | None = Field(default=None, ge=0)
    budget_max: Decimal | None = Field(default=None, ge=0)
    requirements: str | None = None
    preferences: str | None = None
    next_followup_at: datetime | None = None


@router.patch("/enquiries/{eid}")
def update_enquiry(eid: uuid.UUID, body: EnquiryPatch, p: Principal = Depends(principal),
                   db: Session = Depends(get_db)):
    authority = p.require("crm.manage")
    e = get_or_404(db, Enquiry, eid)
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(e, k, v)
    audit(db, "enquiry.updated", "enquiry", e.id, actor=p, authority=authority)
    db.commit()
    return _enquiry_out(db, e)


@router.put("/enquiries/{eid}/site-location")
def set_enquiry_location(eid: uuid.UUID, body: SiteLocationIn, p: Principal = Depends(principal),
                         db: Session = Depends(get_db)):
    """The exact place of the lead's site. Everyone who carries out its visits gets directions to it."""
    authority = p.require("crm.manage")
    e = get_or_404(db, Enquiry, eid)
    set_location(e, body.location)
    for v in open_visits(db, e.id):
        if v.address in (None, e.site_address):  # an address typed for one visit is left alone
            v.address = body.address
    e.site_address = body.address
    follow_site(db, e)
    audit(db, "enquiry.site_location_set", "enquiry", e.id, actor=p, authority=authority)
    db.commit()
    return _enquiry_out(db, e)


class TransitionIn(BaseModel):
    to: str
    reason: str | None = None


@router.post("/enquiries/{eid}/transition")
def transition_enquiry(eid: uuid.UUID, body: TransitionIn, p: Principal = Depends(principal),
                       db: Session = Depends(get_db)):
    authority = p.require("crm.manage")
    e = get_or_404(db, Enquiry, eid)
    if body.to == "converted":
        raise Validation("Use the convert action to create a project", code="convert_instead")
    if body.to.startswith("site_visit_") or (e.status.startswith("site_visit_") and body.to == "contacted"):
        raise Validation("This stage is set by the site visit itself", code="stage_set_by_visit")
    if body.to == "won" or body.to.startswith("quotation_"):
        raise Validation("The lead is won when the client approves its quotation", code="stage_set_by_quotation")
    if body.to in ("lost", "cancelled") and not body.reason:
        raise Validation("A reason is required", {"reason": "required"}, code="reason_required")
    old = advance("enquiry", e, body.to)
    if body.reason:
        e.closed_reason = body.reason
    if body.to in ("lost", "cancelled"):
        for v in open_visits(db, e.id):
            cancel_visit(db, v, p, body.reason)
        close_quoting(db, e, p, body.reason)
    notify_stage(db, e, p, body.reason)
    audit(db, "enquiry.transition", "enquiry", e.id, actor=p, authority=authority, frm=old, to=body.to)
    db.commit()
    return _enquiry_out(db, e)


class ConvertIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    manager_user_id: uuid.UUID | None = None
    site_address: str | None = None
    target_handover: date | None = None


@router.post("/enquiries/{eid}/convert", status_code=201)
def convert_enquiry(eid: uuid.UUID, body: ConvertIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    authority = p.require("projects.manage")
    p.require("crm.manage")
    e = get_or_404(db, Enquiry, eid)
    advance("enquiry", e, "converted", "convert")
    code, manager_id = next_number(db, "project"), body.manager_user_id or p.id
    proj = quoting_project(db, e.id)
    if proj:  # priced and agreed already; from here on it is a project
        advance("project", proj, "planned")
        proj.code, proj.title, proj.manager_user_id = code, body.title, manager_id
        proj.site_address = body.site_address or e.site_address or proj.site_address
        proj.site_latitude, proj.site_longitude, proj.site_map_url = e.site_latitude, e.site_longitude, e.site_map_url
        add_members(db, proj, p, {p.id, manager_id})
    else:  # won before quotations came first
        proj = project_for_lead(db, e, p, title=body.title, status="planned", code=code, manager_id=manager_id,
                                site_address=body.site_address)
    proj.target_handover = body.target_handover
    e.converted_project_id = proj.id
    notify_stage(db, e, p, f"{proj.code} · {proj.title}", project_id=proj.id)
    audit(db, "enquiry.converted", "enquiry", e.id, actor=p, authority=authority, project_id=proj.id)
    db.commit()
    return {"project_id": str(proj.id), "code": proj.code}


class CommIn(BaseModel):
    enquiry_id: uuid.UUID | None = None
    project_id: uuid.UUID | None = None
    client_id: uuid.UUID | None = None
    channel: str = Field(pattern="^(call|meeting|whatsapp_manual|email|note|site_visit)$")
    direction: str | None = Field(default=None, pattern="^(in|out)$")
    summary: str = Field(min_length=1, max_length=4000)
    outcome: str | None = Field(default=None, max_length=120)
    next_followup_at: datetime | None = None


@router.post("/communications", status_code=201)
def log_communication(body: CommIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    """Manual call note / follow-up. No recording and no automated calling or messaging."""
    if body.project_id:
        from hyd.core.deps import ensure_project

        authority = ensure_project(db, p, body.project_id, "projects.manage", "crm.manage", "updates.publish")
    else:
        authority = p.require("crm.manage")
    if not (body.enquiry_id or body.project_id or body.client_id):
        raise Validation("Link the note to an enquiry, project or client", code="unknown_choice")
    log = CommunicationLog(**body.model_dump(), actor_id=p.id)
    db.add(log)
    if body.enquiry_id and body.next_followup_at:
        get_or_404(db, Enquiry, body.enquiry_id).next_followup_at = body.next_followup_at
    db.flush()
    audit(db, "communication.logged", "communication", log.id, actor=p, authority=authority,
          project_id=body.project_id, channel=body.channel)
    db.commit()
    return dump(log)


@router.get("/communications")
def list_communications(enquiry_id: uuid.UUID | None = None, project_id: uuid.UUID | None = None,
                        p: Principal = Depends(principal), db: Session = Depends(get_db)):
    stmt = select(CommunicationLog).order_by(CommunicationLog.created_at.desc()).limit(200)
    if project_id:
        from hyd.core.deps import ensure_project

        ensure_project(db, p, project_id)
        stmt = stmt.where(CommunicationLog.project_id == project_id)
    else:
        p.require("crm.manage")
        if enquiry_id:
            stmt = stmt.where(CommunicationLog.enquiry_id == enquiry_id)
    return [dump(x) for x in db.scalars(stmt)]


@router.get("/followups/due")
def due_followups(p: Principal = Depends(principal), db: Session = Depends(get_db)):
    p.require("crm.manage")
    from hyd.db import utcnow

    stmt = (select(Enquiry).where(Enquiry.next_followup_at.is_not(None), Enquiry.next_followup_at <= utcnow(),
                                  Enquiry.status.not_in(["converted", "lost", "cancelled"]))
            .order_by(Enquiry.next_followup_at).limit(200))
    return _enquiries_out(db, db.scalars(stmt).all())
