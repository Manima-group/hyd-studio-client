"""Inspections, snag list, handover checklist and package, warranty items and service tickets."""

import uuid
from datetime import date, datetime
from decimal import Decimal

from fastapi import APIRouter, Depends
from fastapi.responses import Response
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from hyd.core.bulk import group
from hyd.core.common import PageParams, next_number, notify, page_params, paginate, project_labels, users_with_permission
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
from hyd.core.errors import Forbidden, Validation
from hyd.core.serialize import dump
from hyd.core.workflow import advance
from hyd.db import get_db, utcnow
from hyd.models import (
    AcceptanceRecord,
    ChangeOrder,
    Client,
    DocumentRecord,
    HandoverChecklist,
    HandoverItem,
    Inspection,
    InspectionItem,
    MediaAsset,
    Payment,
    Project,
    ProjectMember,
    Quotation,
    QuotationVersion,
    Receipt,
    Room,
    ServiceTicket,
    Snag,
    WarrantyItem,
)
from hyd.routers.projects import ensure_checklist
from hyd.routers.quotes import pdf_response
from hyd.services.documents import document_org
from hyd.services.media import store_generated
from hyd.services.pdf import render_handover
from hyd.services.storage import get_storage

router = APIRouter(tags=["quality"])


def _member(db: Session, pid: uuid.UUID, user_id: uuid.UUID | None) -> None:
    if user_id and not db.scalar(select(ProjectMember.id).where(ProjectMember.project_id == pid,
                                                                ProjectMember.user_id == user_id,
                                                                ProjectMember.removed_at.is_(None))):
        raise Validation("The assignee must be a member of this project", {"assignee_id": "not_member"}, code="not_a_member")


def _evidence(db: Session, pid: uuid.UUID, ids: list[uuid.UUID]) -> list[str]:
    for mid in ids:
        m = db.get(MediaAsset, mid)
        if m is None or m.project_id != pid:
            raise Validation("Evidence belongs to another project", {"media_ids": "invalid"}, code="wrong_project")
    return [str(x) for x in ids]


# ---------------------------------------------------------------- inspections
class InspectionIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    kind: str = Field(default="quality", pattern="^(quality|final|stage|walkthrough)$")
    inspected_on: date | None = None
    notes: str | None = Field(default=None, max_length=4000)
    items: list[str] = Field(default_factory=list, max_length=200)


@router.get("/projects/{pid}/inspections")
def list_inspections(pid: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    ensure_project(db, p, pid, "quality.manage", "quality.verify", "projects.view")
    rows = db.scalars(select(Inspection).where(Inspection.project_id == pid).order_by(Inspection.created_at.desc())).all()
    items = group(db, InspectionItem.inspection_id, (i.id for i in rows), InspectionItem.created_at)
    return [dump(i, items=[dump(x) for x in items[i.id]]) for i in rows]


@router.post("/projects/{pid}/inspections", status_code=201)
def create_inspection(pid: uuid.UUID, body: InspectionIn, p: Principal = Depends(principal),
                      db: Session = Depends(get_db)):
    authority = ensure_project(db, p, pid, "quality.manage")
    i = Inspection(project_id=pid, title=body.title, kind=body.kind, inspected_on=body.inspected_on or date.today(),
                   notes=body.notes, inspector_id=p.id)
    db.add(i)
    db.flush()
    for label in body.items:
        if label.strip():
            db.add(InspectionItem(inspection_id=i.id, label=label.strip()[:200]))
    audit(db, "inspection.created", "inspection", i.id, actor=p, authority=authority, project_id=pid)
    db.commit()
    return dump(i)


class ItemResult(BaseModel):
    result: str = Field(pattern="^(pending|pass|fail|na)$")
    note: str | None = Field(default=None, max_length=2000)
    create_snag: bool = False


@router.post("/inspection-items/{iid}/result")
def set_item_result(iid: uuid.UUID, body: ItemResult, p: Principal = Depends(principal),
                    db: Session = Depends(get_db)):
    item = get_or_404(db, InspectionItem, iid, "Inspection item")
    insp = db.get(Inspection, item.inspection_id)
    authority = ensure_project(db, p, insp.project_id, "quality.manage")
    if insp.status != "open":
        raise Validation("This inspection is completed", code="invalid_state")
    item.result, item.note = body.result, body.note
    if body.result == "fail" and body.create_snag:
        db.add(Snag(project_id=insp.project_id, inspection_id=insp.id, defect_type=item.label[:80],
                    description=body.note or item.label, created_by=p.id))
    audit(db, "inspection.item_result", "inspection_item", item.id, actor=p, authority=authority,
          project_id=insp.project_id, result=body.result)
    db.commit()
    return dump(item)


@router.post("/inspections/{iid}/complete")
def complete_inspection(iid: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    insp, authority = load_scoped(db, p, Inspection, iid, "quality.manage")
    if db.scalar(select(InspectionItem.id).where(InspectionItem.inspection_id == insp.id,
                                                 InspectionItem.result == "pending").limit(1)):
        raise Validation("Record a result for every item first", code="items_pending")
    insp.status = "completed"
    audit(db, "inspection.completed", "inspection", insp.id, actor=p, authority=authority, project_id=insp.project_id)
    db.commit()
    return dump(insp)


# ---------------------------------------------------------------- snags
class SnagIn(BaseModel):
    defect_type: str = Field(min_length=1, max_length=80)
    description: str = Field(min_length=1, max_length=4000)
    room_id: uuid.UUID | None = None
    trade: str | None = Field(default=None, max_length=60)
    priority: str = Field(default="normal", pattern="^(low|normal|high|critical)$")
    mandatory: bool = True
    assignee_id: uuid.UUID | None = None
    due_date: date | None = None
    inspection_id: uuid.UUID | None = None
    evidence_media_ids: list[uuid.UUID] = Field(default_factory=list, max_length=20)


@router.get("/projects/{pid}/snags")
def list_snags(pid: uuid.UUID, status: str | None = None, p: Principal = Depends(principal),
               db: Session = Depends(get_db)):
    ensure_project(db, p, pid)
    stmt = select(Snag).where(Snag.project_id == pid).order_by(Snag.status == "closed", Snag.due_date.nulls_last())
    if status:
        stmt = stmt.where(Snag.status == status)
    if not (p.has("quality.manage", pid) or p.has("quality.verify", pid)):
        stmt = stmt.where(Snag.assignee_id == p.id)
    today = date.today()
    return [dump(s, age_days=(today - s.created_at.date()).days,
                 overdue=bool(s.due_date and s.due_date < today and s.status != "closed")) for s in db.scalars(stmt)]


@router.post("/projects/{pid}/snags", status_code=201)
def create_snag(pid: uuid.UUID, body: SnagIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    authority = ensure_project(db, p, pid, "quality.manage")
    if body.room_id:
        r = db.get(Room, body.room_id)
        if r is None or r.project_id != pid:
            raise Validation("Room does not belong to this project", {"room_id": "invalid"}, code="wrong_project")
    if body.inspection_id:
        i = db.get(Inspection, body.inspection_id)
        if i is None or i.project_id != pid:
            raise Validation("Inspection does not belong to this project", {"inspection_id": "invalid"}, code="wrong_project")
    _member(db, pid, body.assignee_id)
    data = body.model_dump()
    data["evidence_media_ids"] = _evidence(db, pid, body.evidence_media_ids)
    s = Snag(project_id=pid, created_by=p.id, **data)
    if body.assignee_id:
        s.status = "assigned"
    db.add(s)
    db.flush()
    if s.status == "assigned":
        notify(db, [s.assignee_id], "snag.assigned", f"Snag assigned: {s.defect_type}", link=f"/snags/{s.id}",
               project_id=pid)
    audit(db, "snag.created", "snag", s.id, actor=p, authority=authority, project_id=pid, mandatory=s.mandatory)
    db.commit()
    return dump(s)


class SnagAssign(BaseModel):
    assignee_id: uuid.UUID
    due_date: date | None = None


@router.post("/snags/{sid}/assign")
def assign_snag(sid: uuid.UUID, body: SnagAssign, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    s, authority = load_scoped(db, p, Snag, sid, "quality.manage")
    _member(db, s.project_id, body.assignee_id)
    if s.status != "assigned":
        advance("snag", s, "assigned", "assign")
    s.assignee_id, s.due_date = body.assignee_id, body.due_date or s.due_date
    notify(db, [body.assignee_id], "snag.assigned", f"Snag assigned: {s.defect_type}",
           link=f"/snags/{s.id}", project_id=s.project_id)
    audit(db, "snag.assigned", "snag", s.id, actor=p, authority=authority, project_id=s.project_id)
    db.commit()
    return dump(s)


class SnagCorrect(BaseModel):
    note: str = Field(min_length=1, max_length=4000)
    evidence_media_ids: list[uuid.UUID] = Field(min_length=1, max_length=20)


@router.post("/snags/{sid}/correct")
def correct_snag(sid: uuid.UUID, body: SnagCorrect, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    s, authority = load_scoped(db, p, Snag, sid, "quality.manage", "tasks.submit")
    if s.assignee_id != p.id and not p.has("quality.manage", s.project_id):
        raise Forbidden("Only the assignee can record the correction", code="not_the_assignee")
    advance("snag", s, "corrected", "correct")
    s.correction_note, s.corrected_by = body.note, p.id
    s.evidence_media_ids = list(s.evidence_media_ids) + _evidence(db, s.project_id, body.evidence_media_ids)
    notify(db, users_with_permission(db, "quality.verify", s.project_id), "snag.corrected",
           f"Snag ready for verification: {s.defect_type}", link=f"/snags/{s.id}",
           project_id=s.project_id, exclude=p.id)
    audit(db, "snag.corrected", "snag", s.id, actor=p, authority=authority, project_id=s.project_id)
    db.commit()
    return dump(s)


class SnagVerify(BaseModel):
    accepted: bool
    note: str | None = Field(default=None, max_length=2000)


@router.post("/snags/{sid}/verify")
def verify_snag(sid: uuid.UUID, body: SnagVerify, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    s, authority = load_scoped(db, p, Snag, sid, "quality.verify")
    ensure_independent(p, s.corrected_by, what="this correction")
    if body.accepted:
        advance("snag", s, "verified", "verify")
        advance("snag", s, "closed", "close")
        s.verified_by = p.id
    else:
        if not body.note:
            raise Validation("Explain what is still wrong", {"note": "required"}, code="explain_needed")
        advance("snag", s, "assigned", "reopen")
        s.correction_note = f"{s.correction_note or ''}\nReturned: {body.note}".strip()
        if s.assignee_id:
            notify(db, [s.assignee_id], "snag.returned", f"Snag returned: {s.defect_type}", body=body.note,
                   link=f"/snags/{s.id}", project_id=s.project_id)
    audit(db, "snag.verified" if body.accepted else "snag.returned", "snag", s.id, actor=p, authority=authority,
          project_id=s.project_id)
    db.commit()
    return dump(s)


# ---------------------------------------------------------------- handover checklist
def readiness_blockers(db: Session, pid: uuid.UUID, *, final: bool) -> list[str]:
    """Mandatory incomplete items block readiness. Client acceptance is only required to finalize."""
    blockers = []
    if db.scalar(select(Snag.id).where(Snag.project_id == pid, Snag.mandatory.is_(True),
                                       Snag.status != "closed").limit(1)):
        blockers.append("snags_open")
    cl = ensure_checklist(db, pid)
    for i in db.scalars(select(HandoverItem).where(HandoverItem.checklist_id == cl.id)):
        if not final and i.key == "client_acceptance":
            continue
        if i.mandatory and not (i.done or i.waived):
            blockers.append(i.key)
    return blockers


def checklist_out(db: Session, pid: uuid.UUID) -> dict:
    cl = ensure_checklist(db, pid)
    items = [dump(i) for i in db.scalars(select(HandoverItem).where(HandoverItem.checklist_id == cl.id)
                                         .order_by(HandoverItem.sort))]
    acceptance = db.scalar(select(AcceptanceRecord).where(AcceptanceRecord.project_id == pid,
                                                          AcceptanceRecord.kind == "handover"))
    return dump(cl, items=items, ready_blockers=readiness_blockers(db, pid, final=False),
                finalize_blockers=readiness_blockers(db, pid, final=True),
                acceptance=dump(acceptance) if acceptance else None)


@router.get("/projects/{pid}/handover")
def get_handover(pid: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    ensure_project(db, p, pid)
    out = checklist_out(db, pid)
    db.commit()  # persists a lazily created default checklist
    return out


class ItemUpdate(BaseModel):
    done: bool
    note: str | None = Field(default=None, max_length=2000)


@router.post("/handover-items/{iid}/update")
def update_item(iid: uuid.UUID, body: ItemUpdate, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    item = get_or_404(db, HandoverItem, iid, "Checklist item")
    cl = db.get(HandoverChecklist, item.checklist_id)
    authority = ensure_project(db, p, cl.project_id, "quality.manage", "handover.finalize")
    if cl.status == "finalized":
        raise Validation("The handover is finalized", code="invalid_state")
    if item.key == "snags_resolved" and body.done and readiness_blockers(db, cl.project_id, final=False).count(
            "snags_open"):
        raise Validation("Mandatory snags are still open", code="snags_open")
    item.done, item.note = body.done, body.note
    item.done_by, item.done_at = (p.id, utcnow()) if body.done else (None, None)
    audit(db, "handover.item_updated", "handover_item", item.id, actor=p, authority=authority,
          project_id=cl.project_id, key=item.key, done=body.done)
    db.commit()
    return dump(item)


class WaiveIn(BaseModel):
    reason: str = Field(min_length=5, max_length=2000)


@router.post("/handover-items/{iid}/waive")
def waive_item(iid: uuid.UUID, body: WaiveIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    item = get_or_404(db, HandoverItem, iid, "Checklist item")
    cl = db.get(HandoverChecklist, item.checklist_id)
    authority = ensure_project(db, p, cl.project_id, "quality.verify")
    p.require("handover.finalize", project_id=cl.project_id)
    if item.key == "client_acceptance":
        raise Validation("Client acceptance cannot be waived", code="not_waivable")
    item.waived, item.waiver_reason, item.waived_by = True, body.reason, p.id
    audit(db, "handover.item_waived", "handover_item", item.id, actor=p, authority=authority,
          project_id=cl.project_id, key=item.key, reason=body.reason)
    db.commit()
    return dump(item)


class OfflineAcceptIn(BaseModel):
    evidence_media_id: uuid.UUID
    note: str | None = Field(default=None, max_length=2000)


@router.post("/projects/{pid}/handover/record-acceptance")
def record_offline_acceptance(pid: uuid.UUID, body: OfflineAcceptIn, p: Principal = Depends(principal),
                              db: Session = Depends(get_db)):
    authority = ensure_project(db, p, pid, "handover.finalize")
    pr = db.get(Project, pid)
    if pr.status != "handover_ready":
        raise Validation("Project is not ready for handover", code="handover_not_ready")
    if db.scalar(select(AcceptanceRecord.id).where(AcceptanceRecord.project_id == pid,
                                                   AcceptanceRecord.kind == "handover")):
        raise Validation("Acceptance already recorded", code="already_responded")
    _evidence(db, pid, [body.evidence_media_id])
    db.add(AcceptanceRecord(project_id=pid, kind="handover", recorded_by=p.id, evidence_media_id=body.evidence_media_id,
                            note=body.note, confirmation_text="Offline handover acceptance recorded with evidence"))
    cl = ensure_checklist(db, pid)
    item = db.scalar(select(HandoverItem).where(HandoverItem.checklist_id == cl.id,
                                                HandoverItem.key == "client_acceptance"))
    item.done, item.done_by, item.done_at, item.note = True, p.id, utcnow(), "Offline acceptance with evidence"
    audit(db, "handover.offline_acceptance", "project", pid, actor=p, authority=authority, project_id=pid)
    db.commit()
    return checklist_out(db, pid)


def build_package(db: Session, pr: Project) -> dict:
    client = db.get(Client, pr.client_id)
    accepted = None
    if pr.accepted_quotation_version_id:
        v = db.get(QuotationVersion, pr.accepted_quotation_version_id)
        q = db.get(Quotation, v.quotation_id)
        total = (v.issued_snapshot or {}).get("totals", {}).get("total")
        accepted = f"{q.number} R{v.revision}" + (f" · INR {total}" if total else "")
    cos = [{"number": c.number, "title": c.title, "amount": c.net_impact + c.tax_impact}
           for c in db.scalars(select(ChangeOrder).where(ChangeOrder.project_id == pr.id,
                                                         ChangeOrder.status == "applied"))]
    cl = ensure_checklist(db, pr.id)
    items = [{"label": i.label, "waived": i.waived, "waiver_reason": i.waiver_reason}
             for i in db.scalars(select(HandoverItem).where(HandoverItem.checklist_id == cl.id)
                                 .order_by(HandoverItem.sort))]
    warranty = [dump(w) for w in db.scalars(select(WarrantyItem).where(WarrantyItem.project_id == pr.id))]
    receipts = [{"number": r.number, "date": pay.paid_on, "amount": r.amount}
                for r, pay in db.execute(select(Receipt, Payment).join(Payment, Payment.id == Receipt.payment_id)
                                         .where(Receipt.project_id == pr.id, Receipt.status == "valid")
                                         .order_by(Payment.paid_on))]
    docs = [f"{d.title} (v{d.version})" for d in db.scalars(select(DocumentRecord).where(
        DocumentRecord.project_id == pr.id, DocumentRecord.category.in_(["as_built", "warranty", "manual",
                                                                          "drawing"])))]
    return {"project_code": pr.code, "project_title": pr.title, "client_name": client.name if client else None,
            "date": date.today(), "accepted_quote": accepted, "change_orders": cos, "checklist": items,
            "warranty": warranty, "receipts": receipts, "documents": docs,
            "locale": (client.preferred_language if client else None) or "en"}


@router.post("/projects/{pid}/handover/finalize")
def finalize_handover(pid: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    authority = ensure_project(db, p, pid, "handover.finalize")
    pr = db.scalar(select(Project).where(Project.id == pid).with_for_update())
    if pr.status != "handover_ready":
        raise Validation("Move the project to handover-ready first", code="handover_not_ready")
    blockers = readiness_blockers(db, pid, final=True)
    if blockers:
        raise Validation("Mandatory handover items are incomplete", {"blockers": ",".join(blockers)},
                         code="handover_blocked")
    cl = ensure_checklist(db, pid)
    org = document_org(db)
    pkg = build_package(db, pr)
    pdf = render_handover(pkg, org)
    asset = store_generated(db, data=pdf, filename=f"{pr.code}_handover.pdf", project_id=pid, created_by=p.id)
    cl.status, cl.finalized_by, cl.finalized_at, cl.package_media_id = "finalized", p.id, utcnow(), asset.id
    advance("project", pr, "handed_over", "finalize handover")
    audit(db, "handover.finalized", "project", pid, actor=p, authority=authority, project_id=pid,
          package_sha256=asset.sha256)
    db.commit()
    return checklist_out(db, pid)


@router.get("/projects/{pid}/handover/package")
def handover_package(pid: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    ensure_project(db, p, pid, "handover.finalize", "quality.manage", "projects.manage")
    pr = db.get(Project, pid)
    cl = ensure_checklist(db, pid)
    if cl.package_media_id:
        m = db.get(MediaAsset, cl.package_media_id)
        return pdf_response(get_storage().get(m.storage_key), f"{pr.code}_handover.pdf")
    org = document_org(db)
    data = render_handover(build_package(db, pr), org)
    db.rollback()
    return Response(data, media_type="application/pdf", headers={
        "Content-Disposition": f'attachment; filename="DRAFT_{pr.code}_handover.pdf"',
        "Cache-Control": "private, no-store"})


# ---------------------------------------------------------------- warranty
class WarrantyIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    coverage: str | None = Field(default=None, max_length=4000)
    start_date: date
    end_date: date
    care_instructions: str | None = Field(default=None, max_length=6000)

    @model_validator(mode="after")
    def _dates(self):
        if self.end_date < self.start_date:
            raise ValueError("end_before_start")
        return self


@router.get("/projects/{pid}/warranty")
def list_warranty(pid: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    ensure_project(db, p, pid)
    today = date.today()
    return [dump(w, active=w.start_date <= today <= w.end_date)
            for w in db.scalars(select(WarrantyItem).where(WarrantyItem.project_id == pid)
                                .order_by(WarrantyItem.end_date))]


@router.post("/projects/{pid}/warranty", status_code=201)
def add_warranty(pid: uuid.UUID, body: WarrantyIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    authority = ensure_project(db, p, pid, "warranty.manage", "handover.finalize")
    w = WarrantyItem(project_id=pid, created_by=p.id, **body.model_dump())
    db.add(w)
    db.flush()
    audit(db, "warranty.added", "warranty_item", w.id, actor=p, authority=authority, project_id=pid)
    db.commit()
    return dump(w)


@router.put("/warranty/{wid}")
def update_warranty(wid: uuid.UUID, body: WarrantyIn, p: Principal = Depends(principal),
                    db: Session = Depends(get_db)):
    w, authority = load_scoped(db, p, WarrantyItem, wid, "warranty.manage")
    cl = db.scalar(select(HandoverChecklist).where(HandoverChecklist.project_id == w.project_id))
    if cl and cl.status == "finalized" and body.end_date < w.end_date:
        raise Validation("Warranty coverage in a finalized handover cannot be shortened", code="warranty_locked")
    for k, v in body.model_dump().items():
        setattr(w, k, v)
    audit(db, "warranty.updated", "warranty_item", w.id, actor=p, authority=authority, project_id=w.project_id)
    db.commit()
    return dump(w)


# ---------------------------------------------------------------- service tickets
class TicketIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=4000)
    warranty_item_id: uuid.UUID | None = None


@router.get("/service-tickets")
def all_tickets(status: str | None = None, params: PageParams = Depends(page_params), p: Principal = Depends(principal),
                db: Session = Depends(get_db)):
    p.require("warranty.manage", "projects.view")
    stmt = select(ServiceTicket).where(visible_project_filter(db, p, ServiceTicket.project_id)) \
        .order_by(ServiceTicket.created_at.desc())
    if status:
        stmt = stmt.where(ServiceTicket.status == status)

    def labelled(tickets: list[ServiceTicket]) -> list[dict]:
        labels = project_labels(db, (t.project_id for t in tickets))
        return [dump(t, **labels[t.project_id]) for t in tickets]

    return paginate(db, stmt, params, bulk=labelled)


@router.get("/projects/{pid}/service-tickets")
def list_tickets(pid: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    ensure_project(db, p, pid)
    return [dump(t) for t in db.scalars(select(ServiceTicket).where(ServiceTicket.project_id == pid)
                                        .order_by(ServiceTicket.created_at.desc()))]


@router.post("/projects/{pid}/service-tickets", status_code=201)
def create_ticket(pid: uuid.UUID, body: TicketIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    authority = ensure_project(db, p, pid, "warranty.manage")
    if body.warranty_item_id:
        w = db.get(WarrantyItem, body.warranty_item_id)
        if w is None or w.project_id != pid:
            raise Validation("Unknown warranty item", {"warranty_item_id": "invalid"}, code="unknown_choice")
    t = ServiceTicket(project_id=pid, number=next_number(db, "service_ticket"), raised_by_user=p.id,
                      **body.model_dump())
    db.add(t)
    db.flush()
    audit(db, "service.ticket_created", "service_ticket", t.id, actor=p, authority=authority, project_id=pid)
    db.commit()
    return dump(t)


class TicketAction(BaseModel):
    to: str = Field(pattern="^(assigned|scheduled|in_progress|resolved|verified|closed|reopened)$")
    assignee_id: uuid.UUID | None = None
    scheduled_for: datetime | None = None
    resolution: str | None = Field(default=None, max_length=4000)
    chargeable: bool | None = None
    charge_amount: Decimal | None = Field(default=None, ge=0)
    note: str | None = Field(default=None, max_length=2000)


@router.post("/service-tickets/{tid}/transition")
def ticket_transition(tid: uuid.UUID, body: TicketAction, p: Principal = Depends(principal),
                      db: Session = Depends(get_db)):
    t, authority = load_scoped(db, p, ServiceTicket, tid, "warranty.manage", "tasks.submit")
    manager = p.has("warranty.manage", t.project_id)
    if body.to in ("in_progress", "resolved"):
        if t.assignee_id != p.id and not manager:
            raise Forbidden("Only the assignee can update this request", code="not_the_assignee")
    elif not manager:
        raise Forbidden()
    if body.to == "assigned":
        if not body.assignee_id:
            raise Validation("Choose an assignee", {"assignee_id": "required"}, code="assignee_needed")
        _member(db, t.project_id, body.assignee_id)
        t.assignee_id = body.assignee_id
        notify(db, [body.assignee_id], "service.assigned", f"Service request {t.number}",
               link=f"/service/{t.id}", project_id=t.project_id)
    if body.to == "scheduled":
        if not body.scheduled_for:
            raise Validation("Choose a visit time", {"scheduled_for": "required"}, code="visit_time_needed")
        t.scheduled_for = body.scheduled_for
    if body.to == "resolved":
        if not (body.resolution or "").strip():
            raise Validation("Describe the resolution", {"resolution": "required"}, code="resolution_needed")
        t.resolution = body.resolution
        if body.chargeable is not None:
            t.chargeable = body.chargeable
            t.charge_amount = body.charge_amount if body.chargeable else None
            t.charge_approved_by = None
    if body.to == "verified":
        ensure_independent(p, t.assignee_id, what="this service resolution")
        if t.chargeable:
            if t.charge_amount is None:
                raise Validation("Enter the agreed charge", {"charge_amount": "required"}, code="charge_needed")
            t.charge_approved_by = p.id
        t.verified_by = p.id
    if body.to == "reopened" and not body.note:
        raise Validation("A reason is required to reopen", {"note": "required"}, code="reason_required")
    advance("ticket", t, body.to, body.to)
    audit(db, f"service.{body.to}", "service_ticket", t.id, actor=p, authority=authority, project_id=t.project_id,
          note=body.note)
    db.commit()
    return dump(t)
