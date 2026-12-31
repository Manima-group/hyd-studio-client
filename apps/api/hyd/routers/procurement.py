"""Vendors, materials, material requests, purchase orders, deliveries, stock ledger and returns."""

import re
import uuid
from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from hyd.core.bulk import group, load, names_of, read_memo
from hyd.core.common import PageParams, next_number, notify, page_params, paginate, setting, users_with_permission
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
from hyd.core.money import ZERO, r2
from hyd.core.serialize import dump
from hyd.core.workflow import advance
from hyd.db import get_db
from hyd.models import (
    Delivery,
    DeliveryLine,
    Material,
    MaterialRequest,
    MaterialRequestLine,
    Project,
    PurchaseOrder,
    PurchaseOrderLine,
    StockMovement,
    Vendor,
    VendorRate,
)
from hyd.services.material_requests import WAITING, request_approvers

router = APIRouter(tags=["procurement"])


def _norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


# ---------------------------------------------------------------- vendors & materials
class VendorIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    gstin: str | None = Field(default=None, pattern=r"^[0-9]{2}[A-Z0-9]{13}$")
    contact_name: str | None = Field(default=None, max_length=120)
    phone: str | None = Field(default=None, max_length=30)
    email: EmailStr | None = None
    address: str | None = None
    categories: list[str] = []
    active: bool = True


@router.get("/vendors")
def list_vendors(q: str | None = None, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    p.require("procurement.manage", "bills.submit", "bills.review", "materials.approve", "vendorpayments.manage")
    stmt = select(Vendor).order_by(Vendor.name)
    if q:
        stmt = stmt.where(Vendor.name.ilike(f"%{q}%"))
    full = p.has("procurement.manage") or p.has("bills.review")
    return [dump(v) if full else {"id": str(v.id), "name": v.name} for v in db.scalars(stmt.limit(500))]


@router.post("/vendors", status_code=201)
def create_vendor(body: VendorIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    authority = p.require("procurement.manage")
    if db.scalar(select(Vendor.id).where(Vendor.normalized_name == _norm(body.name))):
        raise Validation("A vendor with this name already exists", code="vendor_exists")
    v = Vendor(normalized_name=_norm(body.name), **body.model_dump())
    db.add(v)
    db.flush()
    audit(db, "vendor.created", "vendor", v.id, actor=p, authority=authority)
    db.commit()
    return dump(v)


@router.patch("/vendors/{vid}")
def update_vendor(vid: uuid.UUID, body: VendorIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    authority = p.require("procurement.manage")
    v = get_or_404(db, Vendor, vid)
    for k, val in body.model_dump().items():
        setattr(v, k, val)
    v.normalized_name = _norm(body.name)
    audit(db, "vendor.updated", "vendor", v.id, actor=p, authority=authority)
    db.commit()
    return dump(v)


class MaterialIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    category: str | None = Field(default=None, max_length=60)
    unit: str = Field(min_length=1, max_length=15)
    specification: str | None = None
    active: bool = True


@router.get("/materials")
def list_materials(q: str | None = None, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    stmt = select(Material).where(Material.active.is_(True)).order_by(Material.name)
    if q:
        stmt = stmt.where(or_(Material.name.ilike(f"%{q}%"), Material.category.ilike(f"%{q}%")))
    return [dump(m) for m in db.scalars(stmt.limit(500))]


@router.post("/materials", status_code=201)
def create_material(body: MaterialIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    authority = p.require("procurement.manage")
    m = Material(**body.model_dump())
    db.add(m)
    db.flush()
    audit(db, "material.created", "material", m.id, actor=p, authority=authority)
    db.commit()
    return dump(m)


class VendorRateIn(BaseModel):
    material_id: uuid.UUID
    rate: Decimal = Field(gt=0)
    valid_from: date
    valid_to: date | None = None
    approved: bool = False


@router.get("/vendors/{vid}/rates")
def vendor_rates(vid: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    p.require("procurement.manage")
    p.require("costing.view")
    return [dump(r) for r in db.scalars(select(VendorRate).where(VendorRate.vendor_id == vid)
                                         .order_by(VendorRate.valid_from.desc()))]


@router.post("/vendors/{vid}/rates", status_code=201)
def add_vendor_rate(vid: uuid.UUID, body: VendorRateIn, p: Principal = Depends(principal),
                    db: Session = Depends(get_db)):
    authority = p.require("procurement.manage")
    p.require("costing.view")
    get_or_404(db, Vendor, vid)
    get_or_404(db, Material, body.material_id)
    if body.approved:
        p.require("materials.approve")
    r = VendorRate(vendor_id=vid, **body.model_dump())
    db.add(r)
    db.flush()
    audit(db, "vendor_rate.added", "vendor", vid, actor=p, authority=authority, rate=body.rate)
    db.commit()
    return dump(r)


# ---------------------------------------------------------------- material requests
class MRLineIn(BaseModel):
    material_id: uuid.UUID | None = None
    description: str = Field(min_length=1, max_length=200)
    quantity: Decimal = Field(gt=0)
    unit: str = Field(min_length=1, max_length=15)


class MRIn(BaseModel):
    room_id: uuid.UUID | None = None
    task_id: uuid.UUID | None = None
    urgency: str = Field(default="normal", pattern="^(low|normal|high|urgent)$")
    need_by: date | None = None
    reason: str = Field(min_length=3, max_length=2000)  # what the client's project needs it for
    estimated_value: Decimal = Field(default=Decimal("0"), ge=0)
    lines: list[MRLineIn] = Field(min_length=1)


def _mr_summary(db: Session, mr: MaterialRequest) -> str:
    lines = db.scalars(select(MaterialRequestLine).where(MaterialRequestLine.request_id == mr.id))
    return ", ".join(f"{ln.description} {float(ln.approved_quantity or ln.quantity):g} {ln.unit}" for ln in lines)[:300]


def mrs_out(db: Session, rows: list[MaterialRequest], p: Principal | None = None) -> list[dict]:
    lines = group(db, MaterialRequestLine.request_id, (mr.id for mr in rows))
    projects = load(db, Project, (mr.project_id for mr in rows))
    names = names_of(db, (mr.requested_by for mr in rows))
    out = []
    for mr in rows:
        can_approve = bool(p and mr.status in WAITING and p.has("materials.approve", mr.project_id)
                           and p.id in request_approvers(db, mr))
        project = projects[mr.project_id]
        out.append(dump(mr, lines=[dump(ln) for ln in lines[mr.id]], can_approve=can_approve, project_code=project.code,
                        project_title=project.title, requester_name=names[mr.requested_by]))
    return out


def mr_out(db: Session, mr: MaterialRequest, p: Principal | None = None) -> dict:
    return mrs_out(db, [mr], p)[0]


@router.get("/projects/{pid}/material-requests")
def list_mrs(pid: uuid.UUID, status: str | None = None, p: Principal = Depends(principal),
             db: Session = Depends(get_db)):
    ensure_project(db, p, pid, "materials.request", "materials.validate", "materials.approve", "procurement.manage")
    stmt = select(MaterialRequest).where(MaterialRequest.project_id == pid).order_by(MaterialRequest.created_at.desc())
    if not any(p.has(x, pid) for x in ("materials.validate", "materials.approve", "procurement.manage")):
        stmt = stmt.where(MaterialRequest.requested_by == p.id)
    if status:
        stmt = stmt.where(MaterialRequest.status.in_(status.split(",")))
    with read_memo(db):
        return mrs_out(db, db.scalars(stmt).all(), p)


@router.get("/material-requests")
def mr_queue(status: str | None = None, params: PageParams = Depends(page_params), p: Principal = Depends(principal),
             db: Session = Depends(get_db)):
    p.require("materials.request", "materials.validate", "materials.approve", "procurement.manage")
    stmt = (select(MaterialRequest).where(visible_project_filter(db, p, MaterialRequest.project_id))
            .order_by(MaterialRequest.need_by.nulls_last(), MaterialRequest.created_at.desc()))
    if not any(p.has(x) for x in ("materials.validate", "materials.approve", "procurement.manage")):
        stmt = stmt.where(MaterialRequest.requested_by == p.id)
    if status:
        stmt = stmt.where(MaterialRequest.status.in_(status.split(",")))
    with read_memo(db):
        return paginate(db, stmt, params, bulk=lambda rows: mrs_out(db, rows, p))


@router.post("/projects/{pid}/material-requests", status_code=201)
def create_mr(pid: uuid.UUID, body: MRIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    authority = ensure_project(db, p, pid, "materials.request")
    mr = MaterialRequest(project_id=pid, number=next_number(db, "material_request"), requested_by=p.id,
                         **body.model_dump(exclude={"lines"}))
    db.add(mr)
    db.flush()
    for ln in body.lines:
        db.add(MaterialRequestLine(request_id=mr.id, **ln.model_dump()))
    db.flush()
    notify(db, request_approvers(db, mr), "material_request.created",
           f"Request to approve: {mr.number}", body=f"{p.user.display_name} · {_mr_summary(db, mr)}",
           link=f"/materials/requests/{mr.id}", project_id=pid, exclude=p.id)
    audit(db, "material_request.created", "material_request", mr.id, actor=p, authority=authority, project_id=pid)
    db.commit()
    return mr_out(db, mr, p)


class MRDecision(BaseModel):
    decision: str = Field(pattern="^(approve|reject|cancel)$")
    note: str | None = Field(default=None, max_length=2000)
    need_verified: bool = False  # the approver confirms having checked that the client's project needs this
    approved_quantities: dict[uuid.UUID, Decimal] = {}


@router.post("/material-requests/{mid}/decision")
def decide_mr(mid: uuid.UUID, body: MRDecision, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    mr, _ = load_scoped(db, p, MaterialRequest, mid)
    pid = mr.project_id
    if body.decision == "approve":
        authority = p.require("materials.approve", project_id=pid)
        deciders = request_approvers(db, mr)
        if p.id not in deciders:
            ensure_independent(p, mr.requested_by, what="this material request")
            raise Forbidden("An administrator approves material requests", code="admin_approves_materials")
        if not body.need_verified:
            raise Validation("Confirm that the client's project needs this", {"need_verified": "required"}, code="confirm_needed")
        advance("material_request", mr, "approved", "approve")
        mr.approved_by = p.id
        for ln in db.scalars(select(MaterialRequestLine).where(MaterialRequestLine.request_id == mr.id)):
            q = body.approved_quantities.get(ln.id, ln.quantity)
            if q <= 0 or q > ln.quantity:
                raise Validation("Approved quantity must be positive and not exceed the request", code="bad_approved_quantity")
            ln.approved_quantity = q
        notify(db, users_with_permission(db, "procurement.manage", pid), "material_request.to_order",
               f"Approved, ready to order: {mr.number}", body=f"{mr.number} · {_mr_summary(db, mr)}",
               link=f"/materials/requests/{mr.id}", project_id=pid, exclude=p.id)
    elif body.decision == "reject":
        authority = p.require("materials.validate", "materials.approve", project_id=pid)
        if not body.note:
            raise Validation("A reason is required", {"note": "required"}, code="reason_required")
        advance("material_request", mr, "rejected", "reject")
    else:
        authority = "requester" if mr.requested_by == p.id else p.require("materials.validate", project_id=pid)
        advance("material_request", mr, "cancelled", "cancel")
    mr.decision_note = body.note
    notify(db, [mr.requested_by], f"material_request.{mr.status}", f"Request {mr.status}: {mr.number}",
           body=" · ".join(x for x in (mr.number, _mr_summary(db, mr), body.note) if x),
           link=f"/materials/requests/{mr.id}", project_id=pid, exclude=p.id)
    audit(db, f"material_request.{body.decision}", "material_request", mr.id, actor=p, authority=authority,
          project_id=pid, **({"need_verified": True} if body.decision == "approve" else {}))
    db.commit()
    return mr_out(db, mr, p)


# ---------------------------------------------------------------- purchase orders
class POLineIn(BaseModel):
    material_id: uuid.UUID
    description: str | None = Field(default=None, max_length=200)
    quantity: Decimal = Field(gt=0)
    unit: str = Field(min_length=1, max_length=15)
    rate: Decimal = Field(ge=0)


class POIn(BaseModel):
    vendor_id: uuid.UUID
    request_id: uuid.UUID | None = None
    expected_delivery: date | None = None
    notes: str | None = None
    lines: list[POLineIn] = Field(min_length=1)


def pos_out(db: Session, rows: list[PurchaseOrder], p: Principal) -> list[dict]:
    lines = group(db, PurchaseOrderLine.po_id, (po.id for po in rows))
    vendors = load(db, Vendor, (po.vendor_id for po in rows))
    out = []
    for po in rows:
        costs = p.has("costing.view", po.project_id) or p.has("procurement.manage", po.project_id)
        out.append(dump(po, exclude=set() if costs else {"total"}, vendor_name=vendors[po.vendor_id].name,
                        lines=[dump(ln, exclude=set() if costs else {"rate"}) for ln in lines[po.id]]))
    return out


def po_out(db: Session, po: PurchaseOrder, p: Principal) -> dict:
    return pos_out(db, [po], p)[0]


@router.get("/projects/{pid}/purchase-orders")
def list_pos(pid: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    ensure_project(db, p, pid, "procurement.manage", "materials.validate", "finance.view")
    return pos_out(db, db.scalars(select(PurchaseOrder).where(PurchaseOrder.project_id == pid)
                                  .order_by(PurchaseOrder.created_at.desc())).all(), p)


@router.post("/projects/{pid}/purchase-orders", status_code=201)
def create_po(pid: uuid.UUID, body: POIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    authority = ensure_project(db, p, pid, "procurement.manage")
    get_or_404(db, Vendor, body.vendor_id)
    if body.request_id:
        mr = get_or_404(db, MaterialRequest, body.request_id)
        if mr.project_id != pid or mr.status != "approved":
            raise Validation("Purchase orders must reference an approved request of this project",
                             code="request_not_approved")
    po = PurchaseOrder(project_id=pid, number=next_number(db, "purchase_order"), created_by=p.id,
                       **body.model_dump(exclude={"lines"}))
    db.add(po)
    db.flush()
    total = ZERO
    for ln in body.lines:
        get_or_404(db, Material, ln.material_id)
        db.add(PurchaseOrderLine(po_id=po.id, **ln.model_dump()))
        total += r2(ln.quantity * ln.rate)
    po.total = total
    audit(db, "po.created", "purchase_order", po.id, actor=p, authority=authority, project_id=pid, total=total)
    db.commit()
    return po_out(db, po, p)


class PODecision(BaseModel):
    action: str = Field(pattern="^(approve|order|cancel|close)$")
    note: str | None = None


@router.post("/purchase-orders/{poid}/action")
def po_action(poid: uuid.UUID, body: PODecision, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    po, _ = load_scoped(db, p, PurchaseOrder, poid)
    pid = po.project_id
    if body.action == "approve":
        authority = p.require("materials.approve", project_id=pid)
        ensure_independent(p, po.created_by, what="this purchase order")
        threshold = Decimal(str(setting(db, "approval.material_request_threshold") or "0"))
        if po.total > threshold:
            authority = p.require("estimate.approve", project_id=pid)
        advance("purchase_order", po, "approved", "approve")
        po.approved_by = p.id
        if po.request_id:
            mr = db.get(MaterialRequest, po.request_id)
            if mr.status == "approved":
                advance("material_request", mr, "ordered", "order")
    elif body.action == "order":
        authority = p.require("procurement.manage", project_id=pid)
        advance("purchase_order", po, "ordered", "order")
    elif body.action == "close":
        authority = p.require("procurement.manage", project_id=pid)
        advance("purchase_order", po, "closed", "close")
    else:
        authority = p.require("procurement.manage", project_id=pid)
        if db.scalar(select(Delivery.id).where(Delivery.po_id == po.id).limit(1)):
            raise Validation("Purchase orders with deliveries cannot be cancelled; record a return", code="po_has_deliveries")
        advance("purchase_order", po, "cancelled", "cancel")
    audit(db, f"po.{body.action}", "purchase_order", po.id, actor=p, authority=authority, project_id=pid,
          note=body.note)
    db.commit()
    return po_out(db, po, p)


# ---------------------------------------------------------------- deliveries & stock
class DeliveryLineIn(BaseModel):
    po_line_id: uuid.UUID
    received: Decimal = Field(ge=0)
    damaged: Decimal = Field(default=Decimal("0"), ge=0)
    shortage_note: str | None = None


class DeliveryIn(BaseModel):
    received_on: date
    vendor_invoice_ref: str | None = Field(default=None, max_length=80)
    notes: str | None = None
    media_ids: list[uuid.UUID] = []
    lines: list[DeliveryLineIn] = Field(min_length=1)


def _move(db, p, pid, material_id, kind, qty, ref_type, ref_id, reason=None, approved_by=None):
    db.add(StockMovement(project_id=pid, material_id=material_id, kind=kind, quantity=qty, reference_type=ref_type,
                         reference_id=ref_id, reason=reason, actor_id=p.id, approved_by=approved_by))


def balance(db: Session, pid: uuid.UUID, material_id: uuid.UUID) -> Decimal:
    return db.scalar(select(func.coalesce(func.sum(StockMovement.quantity), 0)).where(
        StockMovement.project_id == pid, StockMovement.material_id == material_id))


@router.post("/purchase-orders/{poid}/deliveries", status_code=201)
def receive(poid: uuid.UUID, body: DeliveryIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    po, authority = load_scoped(db, p, PurchaseOrder, poid, "procurement.manage", "materials.validate")
    if po.status not in ("ordered", "partially_received"):
        raise Validation("Deliveries can be recorded only for ordered purchase orders", code="invalid_state")
    d = Delivery(po_id=po.id, project_id=po.project_id, received_by=p.id, received_on=body.received_on,
                 vendor_invoice_ref=body.vendor_invoice_ref, notes=body.notes,
                 media_ids=[str(m) for m in body.media_ids])
    db.add(d)
    db.flush()
    for li in body.lines:
        ln = db.scalar(select(PurchaseOrderLine).where(PurchaseOrderLine.id == li.po_line_id).with_for_update())
        if ln is None or ln.po_id != po.id:
            raise Validation("Line does not belong to this purchase order", code="wrong_project")
        if li.damaged > li.received:
            raise Validation("Damaged quantity exceeds received quantity", code="damaged_exceeds_received")
        if ln.received_quantity + li.received > ln.quantity:
            raise Validation("Received quantity exceeds the ordered quantity", code="over_receipt")
        ln.received_quantity += li.received
        ln.damaged_quantity += li.damaged
        db.add(DeliveryLine(delivery_id=d.id, **li.model_dump()))
        if li.received:
            _move(db, p, po.project_id, ln.material_id, "received", li.received, "delivery", d.id)
        if li.damaged:
            _move(db, p, po.project_id, ln.material_id, "damaged", -li.damaged, "delivery", d.id, li.shortage_note)
    db.flush()
    lines = db.scalars(select(PurchaseOrderLine).where(PurchaseOrderLine.po_id == po.id)).all()
    target = "received" if all(ln.received_quantity >= ln.quantity for ln in lines) else "partially_received"
    if po.status != target:
        advance("purchase_order", po, target, "receive")
    if po.request_id:
        mr = db.get(MaterialRequest, po.request_id)
        mr_target = "received" if target == "received" else "partially_received"
        if mr.status != mr_target and mr.status in ("ordered", "partially_received"):
            advance("material_request", mr, mr_target, "receive")
    audit(db, "delivery.recorded", "delivery", d.id, actor=p, authority=authority, project_id=po.project_id)
    db.commit()
    return po_out(db, po, p)


class ReturnIn(BaseModel):
    po_line_id: uuid.UUID
    quantity: Decimal = Field(gt=0)
    reason: str = Field(min_length=1, max_length=1000)


@router.post("/purchase-orders/{poid}/returns", status_code=201)
def return_to_vendor(poid: uuid.UUID, body: ReturnIn, p: Principal = Depends(principal),
                     db: Session = Depends(get_db)):
    po, authority = load_scoped(db, p, PurchaseOrder, poid, "procurement.manage")
    ln = db.scalar(select(PurchaseOrderLine).where(PurchaseOrderLine.id == body.po_line_id).with_for_update())
    if ln is None or ln.po_id != po.id:
        raise Validation("Line does not belong to this purchase order", code="wrong_project")
    if ln.returned_quantity + body.quantity > ln.received_quantity:
        raise Validation("Cannot return more than received", code="over_return")
    if balance(db, po.project_id, ln.material_id) - body.quantity < 0:
        raise Validation("Not enough stock on site to return", code="negative_stock")
    ln.returned_quantity += body.quantity
    _move(db, p, po.project_id, ln.material_id, "returned", -body.quantity, "purchase_order", po.id, body.reason)
    audit(db, "stock.returned", "purchase_order", po.id, actor=p, authority=authority, project_id=po.project_id,
          quantity=body.quantity)
    db.commit()
    return po_out(db, po, p)


class MovementIn(BaseModel):
    material_id: uuid.UUID
    kind: str = Field(pattern="^(consumed|transferred_out|damaged|adjusted)$")
    quantity: Decimal  # positive number; sign derived from kind (adjusted may be +/-)
    reason: str | None = Field(default=None, max_length=1000)
    target_project_id: uuid.UUID | None = None
    task_id: uuid.UUID | None = None


@router.post("/projects/{pid}/stock-movements", status_code=201)
def record_movement(pid: uuid.UUID, body: MovementIn, p: Principal = Depends(principal),
                    db: Session = Depends(get_db)):
    if body.kind == "adjusted":
        authority = ensure_project(db, p, pid, "stock.adjust")
        if not body.reason:
            raise Validation("Adjustments require a documented reason", {"reason": "required"}, code="reason_required")
        qty = body.quantity
    else:
        authority = ensure_project(db, p, pid, "materials.request", "materials.validate", "procurement.manage")
        if body.quantity <= 0:
            raise Validation("Quantity must be positive", {"quantity": "invalid"}, code="quantity_invalid")
        qty = -body.quantity
    if qty == 0:
        raise Validation("Quantity must not be zero", code="quantity_invalid")
    get_or_404(db, Material, body.material_id)
    if body.kind != "adjusted" and balance(db, pid, body.material_id) + qty < 0:
        raise Validation("Not enough stock on site", code="negative_stock")
    _move(db, p, pid, body.material_id, body.kind, qty, "task" if body.task_id else None, body.task_id, body.reason,
          approved_by=p.id if body.kind == "adjusted" else None)
    if body.kind == "transferred_out":
        if not body.target_project_id:
            raise Validation("Choose the destination site", {"target_project_id": "required"}, code="destination_needed")
        ensure_project(db, p, body.target_project_id, "materials.request", "materials.validate", "procurement.manage")
        _move(db, p, body.target_project_id, body.material_id, "transferred_in", body.quantity, "project", pid,
              body.reason)
    audit(db, f"stock.{body.kind}", "material", body.material_id, actor=p, authority=authority, project_id=pid,
          quantity=qty)
    db.commit()
    return {"balance": str(balance(db, pid, body.material_id))}


@router.get("/projects/{pid}/stock")
def stock(pid: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    ensure_project(db, p, pid, "materials.request", "materials.validate", "procurement.manage", "finance.view")
    rows = db.execute(select(StockMovement.material_id, StockMovement.kind, func.sum(StockMovement.quantity))
                      .where(StockMovement.project_id == pid)
                      .group_by(StockMovement.material_id, StockMovement.kind)).all()
    out: dict = {}
    for mid, kind, qty in rows:
        m = out.setdefault(mid, {"material_id": str(mid), "balance": ZERO, "by_kind": {}})
        m["balance"] += qty
        m["by_kind"][kind] = str(qty)
    mats = {m.id: m for m in db.scalars(select(Material).where(Material.id.in_(list(out))))} if out else {}
    return [{**v, "balance": str(v["balance"]), "name": mats[k].name, "unit": mats[k].unit} for k, v in out.items()]


@router.get("/projects/{pid}/stock/{material_id}/ledger")
def ledger(pid: uuid.UUID, material_id: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    ensure_project(db, p, pid, "materials.validate", "procurement.manage", "finance.view")
    return [dump(m) for m in db.scalars(select(StockMovement).where(StockMovement.project_id == pid,
                                                                    StockMovement.material_id == material_id)
                                        .order_by(StockMovement.created_at))]
