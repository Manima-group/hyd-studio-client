"""Internal estimates & budgets (cost-sensitive), design revisions and change orders."""

import uuid
from datetime import date, timedelta
from decimal import Decimal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from hyd.core.bulk import group
from hyd.core.common import next_number, notify, users_with_permission
from hyd.core.deps import Principal, audit, ensure_independent, ensure_project, get_or_404, load_scoped, principal
from hyd.core.errors import Validation
from hyd.core.money import HUNDRED, ZERO, r2
from hyd.core.serialize import dump
from hyd.core.workflow import advance
from hyd.db import get_db, utcnow
from hyd.models import (
    Baseline,
    BudgetAllocation,
    BudgetVersion,
    ChangeOrder,
    ChangeOrderLine,
    DecisionRequest,
    Design,
    DesignVersion,
    EstimateLine,
    EstimateVersion,
    MeasurementLine,
    MediaAsset,
    Project,
    SurveyRevision,
    TaxRate,
)
from hyd.services import invoicing

router = APIRouter(tags=["estimates", "design", "change-orders"])


# ---------------------------------------------------------------- estimate math
def estimate_totals(est: EstimateVersion, lines: list[EstimateLine]) -> dict:
    material = sum((r2(ln.quantity * ln.material_cost_rate) for ln in lines), ZERO)
    labour = sum((r2(ln.quantity * ln.labour_cost_rate) for ln in lines), ZERO)
    sales = sum((r2(ln.quantity * ln.selling_rate) for ln in lines), ZERO)
    wastage = r2(material * est.wastage_percent / HUNDRED)
    direct = material + labour + wastage + est.transport_cost
    overhead = r2(direct * est.overhead_percent / HUNDRED)
    contingency = r2(direct * est.contingency_percent / HUNDRED)
    cost = direct + overhead + contingency
    sales_total = sales + est.design_fee
    profit = sales_total - cost
    by_cat: dict[str, Decimal] = {}
    for ln in lines:
        by_cat[ln.category] = by_cat.get(ln.category, ZERO) + r2(ln.quantity * (ln.material_cost_rate +
                                                                                 ln.labour_cost_rate))
    return {
        "material_cost": str(material), "labour_cost": str(labour), "wastage": str(wastage),
        "transport": str(est.transport_cost), "overhead": str(overhead), "contingency": str(contingency),
        "total_cost": str(cost), "sales_pre_tax": str(sales_total), "design_fee": str(est.design_fee),
        "gross_profit": str(profit),
        "markup_percent": str((profit * 100 / cost).quantize(Decimal("0.01"))) if cost else None,
        "margin_percent": str((profit * 100 / sales_total).quantize(Decimal("0.01"))) if sales_total else None,
        "cost_by_category": {k: str(v) for k, v in by_cat.items()},
        "assumptions": "Gross profit = pre-tax sales - estimated allocated cost; markup = profit/cost; "
                       "margin = profit/sales. Taxes excluded.",
    }


def ests_out(db: Session, rows: list[EstimateVersion]) -> list[dict]:
    lines = group(db, EstimateLine.estimate_id, (e.id for e in rows), EstimateLine.sort)
    return [dump(e, lines=[dump(ln) for ln in lines[e.id]], computed=estimate_totals(e, lines[e.id])) for e in rows]


def est_out(db: Session, e: EstimateVersion) -> dict:
    return ests_out(db, [e])[0]


def _est_access(db, p, pid):
    authority = ensure_project(db, p, pid, "estimate.manage", "estimate.approve")
    p.require("costing.view", project_id=pid)
    return authority


@router.get("/projects/{pid}/estimates")
def list_estimates(pid: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    _est_access(db, p, pid)
    return ests_out(db, db.scalars(select(EstimateVersion).where(EstimateVersion.project_id == pid)
                                 .order_by(EstimateVersion.version.desc())).all())


class EstimateIn(BaseModel):
    source_survey_id: uuid.UUID | None = None
    wastage_percent: Decimal = Field(default=Decimal("0"), ge=0, le=100)
    overhead_percent: Decimal = Field(default=Decimal("0"), ge=0, le=100)
    contingency_percent: Decimal = Field(default=Decimal("0"), ge=0, le=100)
    design_fee: Decimal = Field(default=Decimal("0"), ge=0)
    transport_cost: Decimal = Field(default=Decimal("0"), ge=0)
    assumptions: str | None = None
    price_override_reason: str | None = None


@router.post("/projects/{pid}/estimates", status_code=201)
def create_estimate(pid: uuid.UUID, body: EstimateIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    authority = _est_access(db, p, pid)
    p.require("estimate.manage", project_id=pid)
    n = (db.scalar(select(func.max(EstimateVersion.version)).where(EstimateVersion.project_id == pid)) or 0) + 1
    e = EstimateVersion(project_id=pid, version=n, **body.model_dump())
    db.add(e)
    db.flush()
    if body.source_survey_id:
        s = get_or_404(db, SurveyRevision, body.source_survey_id)
        if s.project_id != pid or s.status not in ("verified", "published"):
            raise Validation("Use a verified survey of this project", {"source_survey_id": "invalid"}, code="wrong_project")
        for i, ln in enumerate(db.scalars(select(MeasurementLine).where(MeasurementLine.survey_id == s.id))):
            db.add(EstimateLine(estimate_id=e.id, sort=i, room=ln.room_name, category=ln.work_type,
                                description=ln.description or ln.work_type.replace("_", " "),
                                quantity=ln.billable_quantity, unit=ln.basis,
                                material_cost_rate=ln.cost_rate or ZERO, selling_rate=ln.selling_rate,
                                source_measurement_line_id=ln.id))
    db.flush()
    e.totals = estimate_totals(e, db.scalars(select(EstimateLine).where(EstimateLine.estimate_id == e.id)).all())
    audit(db, "estimate.created", "estimate", e.id, actor=p, authority=authority, project_id=pid, version=n)
    db.commit()
    return est_out(db, e)


def _est_editable(e: EstimateVersion):
    if e.status not in ("draft", "returned"):
        raise Validation("Approved or submitted estimates are frozen; create a revision", code="estimate_locked")


@router.patch("/estimates/{eid}")
def update_estimate(eid: uuid.UUID, body: EstimateIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    e, authority = load_scoped(db, p, EstimateVersion, eid, "estimate.manage")
    p.require("costing.view", project_id=e.project_id)
    _est_editable(e)
    for k, v in body.model_dump(exclude={"source_survey_id"}, exclude_unset=True).items():
        setattr(e, k, v)
    db.flush()
    e.totals = estimate_totals(e, db.scalars(select(EstimateLine).where(EstimateLine.estimate_id == e.id)).all())
    audit(db, "estimate.updated", "estimate", e.id, actor=p, authority=authority, project_id=e.project_id)
    db.commit()
    return est_out(db, e)


class EstLineIn(BaseModel):
    room: str | None = Field(default=None, max_length=120)
    category: str = Field(min_length=1, max_length=60)
    description: str = Field(min_length=1, max_length=2000)
    quantity: Decimal = Field(gt=0)
    unit: str = Field(min_length=1, max_length=15)
    material_cost_rate: Decimal = Field(default=Decimal("0"), ge=0)
    labour_cost_rate: Decimal = Field(default=Decimal("0"), ge=0)
    selling_rate: Decimal = Field(default=Decimal("0"), ge=0)
    vendor_id: uuid.UUID | None = None
    sort: int = 0


@router.post("/estimates/{eid}/lines", status_code=201)
def add_est_line(eid: uuid.UUID, body: EstLineIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    e, authority = load_scoped(db, p, EstimateVersion, eid, "estimate.manage")
    p.require("costing.view", project_id=e.project_id)
    _est_editable(e)
    db.add(EstimateLine(estimate_id=e.id, **body.model_dump()))
    db.flush()
    e.totals = estimate_totals(e, db.scalars(select(EstimateLine).where(EstimateLine.estimate_id == e.id)).all())
    audit(db, "estimate.line_added", "estimate", e.id, actor=p, authority=authority, project_id=e.project_id)
    db.commit()
    return est_out(db, e)


@router.put("/estimate-lines/{lid}")
def update_est_line(lid: uuid.UUID, body: EstLineIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    ln = get_or_404(db, EstimateLine, lid)
    e, authority = load_scoped(db, p, EstimateVersion, ln.estimate_id, "estimate.manage")
    p.require("costing.view", project_id=e.project_id)
    _est_editable(e)
    for k, v in body.model_dump().items():
        setattr(ln, k, v)
    db.flush()
    e.totals = estimate_totals(e, db.scalars(select(EstimateLine).where(EstimateLine.estimate_id == e.id)).all())
    audit(db, "estimate.line_updated", "estimate", e.id, actor=p, authority=authority, project_id=e.project_id)
    db.commit()
    return est_out(db, e)


@router.post("/estimate-lines/{lid}/delete")
def delete_est_line(lid: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    ln = get_or_404(db, EstimateLine, lid)
    e, authority = load_scoped(db, p, EstimateVersion, ln.estimate_id, "estimate.manage")
    _est_editable(e)
    db.delete(ln)
    db.flush()
    e.totals = estimate_totals(e, db.scalars(select(EstimateLine).where(EstimateLine.estimate_id == e.id)).all())
    audit(db, "estimate.line_removed", "estimate", e.id, actor=p, authority=authority, project_id=e.project_id)
    db.commit()
    return est_out(db, e)


@router.post("/estimates/{eid}/submit")
def submit_estimate(eid: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    e, authority = load_scoped(db, p, EstimateVersion, eid, "estimate.manage")
    if not db.scalar(select(EstimateLine.id).where(EstimateLine.estimate_id == e.id).limit(1)):
        raise Validation("Add at least one line", code="estimate_empty")
    advance("estimate", e, "submitted", "submit")
    e.submitted_by = p.id
    notify(db, users_with_permission(db, "estimate.approve", e.project_id), "estimate.submitted",
           f"Estimate v{e.version} awaiting approval", link=f"/estimates/{e.id}",
           project_id=e.project_id, exclude=p.id)
    audit(db, "estimate.submitted", "estimate", e.id, actor=p, authority=authority, project_id=e.project_id)
    db.commit()
    return est_out(db, e)


class Decision(BaseModel):
    reason: str | None = Field(default=None, max_length=2000)


@router.post("/estimates/{eid}/approve")
def approve_estimate(eid: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    """Owner approval freezes the estimate and creates the approved project budget baseline."""
    e, authority = load_scoped(db, p, EstimateVersion, eid, "estimate.approve")
    advance("estimate", e, "approved", "approve")
    lines = db.scalars(select(EstimateLine).where(EstimateLine.estimate_id == e.id)).all()
    e.totals = estimate_totals(e, lines)
    e.approved_by, e.approved_at = p.id, utcnow()
    for old in db.scalars(select(EstimateVersion).where(EstimateVersion.project_id == e.project_id,
                                                        EstimateVersion.id != e.id,
                                                        EstimateVersion.status == "approved")):
        old.status = "superseded"
    _create_budget(db, p, e.project_id, Decimal(e.totals["total_cost"]), e.totals["cost_by_category"],
                   kind="baseline", estimate_id=e.id, approved=True,
                   reason=f"Approved estimate v{e.version}")
    audit(db, "estimate.approved", "estimate", e.id, actor=p, authority=authority, project_id=e.project_id,
          self_prepared=e.submitted_by == p.id, totals=e.totals)
    db.commit()
    return est_out(db, e)


@router.post("/estimates/{eid}/return")
def return_estimate(eid: uuid.UUID, body: Decision, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    e, authority = load_scoped(db, p, EstimateVersion, eid, "estimate.approve")
    if not body.reason:
        raise Validation("A reason is required", {"reason": "required"}, code="reason_required")
    advance("estimate", e, "returned", "return")
    e.return_reason = body.reason
    audit(db, "estimate.returned", "estimate", e.id, actor=p, authority=authority, project_id=e.project_id)
    db.commit()
    return est_out(db, e)


@router.post("/estimates/{eid}/revise", status_code=201)
def revise_estimate(eid: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    src, authority = load_scoped(db, p, EstimateVersion, eid, "estimate.manage")
    p.require("costing.view", project_id=src.project_id)
    n = (db.scalar(select(func.max(EstimateVersion.version)).where(EstimateVersion.project_id == src.project_id)) or 0)
    e = EstimateVersion(project_id=src.project_id, version=n + 1, source_survey_id=src.source_survey_id,
                        wastage_percent=src.wastage_percent, overhead_percent=src.overhead_percent,
                        contingency_percent=src.contingency_percent, design_fee=src.design_fee,
                        transport_cost=src.transport_cost, assumptions=src.assumptions)
    db.add(e)
    db.flush()
    for ln in db.scalars(select(EstimateLine).where(EstimateLine.estimate_id == src.id)):
        db.add(EstimateLine(estimate_id=e.id, sort=ln.sort, room=ln.room, category=ln.category,
                            description=ln.description, quantity=ln.quantity, unit=ln.unit,
                            material_cost_rate=ln.material_cost_rate, labour_cost_rate=ln.labour_cost_rate,
                            selling_rate=ln.selling_rate, vendor_id=ln.vendor_id,
                            source_measurement_line_id=ln.source_measurement_line_id))
    if src.status == "returned":
        src.status = "superseded"
    db.flush()
    e.totals = estimate_totals(e, db.scalars(select(EstimateLine).where(EstimateLine.estimate_id == e.id)).all())
    audit(db, "estimate.revised", "estimate", e.id, actor=p, authority=authority, project_id=e.project_id,
          source=str(src.id))
    db.commit()
    return est_out(db, e)


# ---------------------------------------------------------------- budgets
def _create_budget(db, p, pid, total, allocations: dict, *, kind, estimate_id=None, approved=False, reason=None):
    n = (db.scalar(select(func.max(BudgetVersion.version)).where(BudgetVersion.project_id == pid)) or 0) + 1
    b = BudgetVersion(project_id=pid, version=n, kind=kind, total=r2(total), estimate_id=estimate_id, reason=reason,
                      prepared_by=p.id, status="draft")
    db.add(b)
    db.flush()
    alloc_sum = ZERO
    for cat, amt in allocations.items():
        a = r2(Decimal(str(amt)))
        alloc_sum += a
        db.add(BudgetAllocation(budget_id=b.id, category=cat, amount=a))
    if alloc_sum > b.total:
        raise Validation("Allocations exceed the budget total", code="allocation_exceeds_total")
    if approved:
        _approve_budget(db, p, b)
    return b


def _approve_budget(db, p, b: BudgetVersion):
    for old in db.scalars(select(BudgetVersion).where(BudgetVersion.project_id == b.project_id,
                                                      BudgetVersion.status == "approved", BudgetVersion.id != b.id)):
        old.status = "superseded"
    b.status, b.approved_by, b.approved_at = "approved", p.id, utcnow()


def budgets_out(db: Session, rows: list[BudgetVersion]) -> list[dict]:
    allocs = group(db, BudgetAllocation.budget_id, (b.id for b in rows))
    return [dump(b, allocations=[dump(a) for a in allocs[b.id]]) for b in rows]


def budget_out(db: Session, b: BudgetVersion) -> dict:
    return budgets_out(db, [b])[0]


@router.get("/projects/{pid}/budgets")
def list_budgets(pid: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    ensure_project(db, p, pid, "finance.view", "estimate.approve")
    p.require("costing.view", project_id=pid)
    return budgets_out(db, db.scalars(select(BudgetVersion).where(BudgetVersion.project_id == pid)
                                 .order_by(BudgetVersion.version.desc())).all())


class BudgetIn(BaseModel):
    total: Decimal = Field(gt=0)
    allocations: dict[str, Decimal] = {}
    reason: str = Field(min_length=1, max_length=2000)


@router.post("/projects/{pid}/budgets", status_code=201)
def propose_budget(pid: uuid.UUID, body: BudgetIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    authority = ensure_project(db, p, pid, "estimate.manage")
    p.require("costing.view", project_id=pid)
    b = _create_budget(db, p, pid, body.total, body.allocations, kind="revised", reason=body.reason)
    notify(db, users_with_permission(db, "estimate.approve", pid), "budget.proposed", "Revised budget proposed",
           link=f"/budgets/{b.id}", project_id=pid, exclude=p.id)
    audit(db, "budget.proposed", "budget", b.id, actor=p, authority=authority, project_id=pid, total=body.total)
    db.commit()
    return budget_out(db, b)


@router.post("/budgets/{bid}/approve")
def approve_budget(bid: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    b, authority = load_scoped(db, p, BudgetVersion, bid, "estimate.approve")
    if b.status != "draft":
        raise Validation("Only draft budgets can be approved", code="invalid_state")
    _approve_budget(db, p, b)
    audit(db, "budget.approved", "budget", b.id, actor=p, authority=authority, project_id=b.project_id,
          self_prepared=b.prepared_by == p.id)
    db.commit()
    return budget_out(db, b)


# ---------------------------------------------------------------- design
class DesignIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    category: str = Field(default="plan", pattern="^(plan|rendering|material|elevation|electrical|other)$")
    room_id: uuid.UUID | None = None


@router.get("/projects/{pid}/designs")
def list_designs(pid: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    ensure_project(db, p, pid)
    rows = db.scalars(select(Design).where(Design.project_id == pid).order_by(Design.created_at)).all()
    versions = group(db, DesignVersion.design_id, (d.id for d in rows), DesignVersion.version.desc())
    return [dump(d, versions=[dump(v) for v in versions[d.id]]) for d in rows]


@router.post("/projects/{pid}/designs", status_code=201)
def create_design(pid: uuid.UUID, body: DesignIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    authority = ensure_project(db, p, pid, "design.manage")
    d = Design(project_id=pid, created_by=p.id, **body.model_dump())
    db.add(d)
    db.flush()
    audit(db, "design.created", "design", d.id, actor=p, authority=authority, project_id=pid)
    db.commit()
    return dump(d, versions=[])


class DesignVersionIn(BaseModel):
    notes: str | None = Field(default=None, max_length=4000)
    internal_notes: str | None = Field(default=None, max_length=4000)
    media_ids: list[uuid.UUID] = Field(min_length=1)
    decision_due: date | None = None


@router.post("/designs/{did}/versions", status_code=201)
def add_design_version(did: uuid.UUID, body: DesignVersionIn, p: Principal = Depends(principal),
                       db: Session = Depends(get_db)):
    d, authority = load_scoped(db, p, Design, did, "design.manage")
    for mid in body.media_ids:
        if get_or_404(db, MediaAsset, mid).project_id != d.project_id:
            raise Validation("File belongs to another project", code="wrong_project")
    n = (db.scalar(select(func.max(DesignVersion.version)).where(DesignVersion.design_id == d.id)) or 0) + 1
    v = DesignVersion(design_id=d.id, project_id=d.project_id, version=n, notes=body.notes,
                      internal_notes=body.internal_notes, media_ids=[str(m) for m in body.media_ids],
                      decision_due=body.decision_due, created_by=p.id)
    db.add(v)
    db.flush()
    audit(db, "design.version_added", "design", d.id, actor=p, authority=authority, project_id=d.project_id, version=n)
    db.commit()
    return dump(v)


@router.post("/design-versions/{vid}/submit-review")
def design_review(vid: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    v, authority = load_scoped(db, p, DesignVersion, vid, "design.manage")
    advance("design", v, "review", "submit for review")
    audit(db, "design.review_requested", "design_version", v.id, actor=p, authority=authority, project_id=v.project_id)
    db.commit()
    return dump(v)


@router.post("/design-versions/{vid}/return-to-draft")
def design_back(vid: uuid.UUID, body: Decision, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    v, authority = load_scoped(db, p, DesignVersion, vid, "design.publish")
    advance("design", v, "draft", "return")
    v.internal_notes = (v.internal_notes or "") + (f"\nReturned: {body.reason}" if body.reason else "")
    audit(db, "design.returned", "design_version", v.id, actor=p, authority=authority, project_id=v.project_id)
    db.commit()
    return dump(v)


@router.post("/design-versions/{vid}/send-to-client")
def design_to_client(vid: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    v, authority = load_scoped(db, p, DesignVersion, vid, "design.publish")
    advance("design", v, "awaiting_client", "send to client")
    v.reviewed_by = p.id
    d = db.get(Design, v.design_id)
    for older in db.scalars(select(DesignVersion).where(DesignVersion.design_id == d.id, DesignVersion.id != v.id,
                                                        DesignVersion.status.in_(["approved", "changes_requested"]))):
        older.status = "superseded"
    db.add(DecisionRequest(project_id=v.project_id, kind="design", title=f"{d.title} · v{v.version}",
                           description=v.notes, due_date=v.decision_due, design_version_id=v.id, created_by=p.id))
    audit(db, "design.sent_to_client", "design_version", v.id, actor=p, authority=authority, project_id=v.project_id)
    db.commit()
    return dump(v)


# ---------------------------------------------------------------- change orders
class COLineIn(BaseModel):
    description: str = Field(min_length=1, max_length=2000)
    unit: str = Field(min_length=1, max_length=15)
    quantity: Decimal = Field(gt=0)
    rate: Decimal = Field(ge=0)
    cost_rate: Decimal = Field(default=Decimal("0"), ge=0)
    tax_rate_id: uuid.UUID | None = None


class ChangeOrderIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=4000)
    kind: str = Field(default="addition", pattern="^(addition|reduction)$")
    schedule_impact_days: int = 0
    lines: list[COLineIn] = []
    media_ids: list[uuid.UUID] = []


def _co_amounts(db: Session, co: ChangeOrder) -> None:
    lines = db.scalars(select(ChangeOrderLine).where(ChangeOrderLine.change_order_id == co.id)).all()
    net = tax = cost = ZERO
    for ln in lines:
        amount = r2(ln.quantity * ln.rate)
        rate = ZERO
        if ln.tax_rate_id:
            tr = db.get(TaxRate, ln.tax_rate_id)
            if tr is None or tr.status != "approved":
                raise Validation("Only accountant-approved tax rates can be used", code="tax_not_approved")
            rate = tr.rate
        net += amount
        tax += r2(amount * rate / HUNDRED)
        cost += r2(ln.quantity * ln.cost_rate)
    sign = Decimal(-1) if co.kind == "reduction" else Decimal(1)
    co.net_impact, co.tax_impact, co.cost_impact = sign * net, sign * tax, sign * cost


def cos_out(db: Session, rows: list[ChangeOrder], p: Principal) -> list[dict]:
    lines = group(db, ChangeOrderLine.change_order_id, (co.id for co in rows))
    out = []
    for co in rows:
        costs = p.has("costing.view", co.project_id)
        out.append(dump(co, include_costs=costs, lines=[dump(ln, include_costs=costs) for ln in lines[co.id]],
                        total_impact=str(co.net_impact + co.tax_impact)))
    return out


def co_out(db: Session, co: ChangeOrder, p: Principal) -> dict:
    return cos_out(db, [co], p)[0]


@router.get("/projects/{pid}/change-orders")
def list_cos(pid: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    ensure_project(db, p, pid, "changeorder.request", "changeorder.approve", "finance.view", "tasks.verify")
    return cos_out(db, db.scalars(select(ChangeOrder).where(ChangeOrder.project_id == pid)
                                  .order_by(ChangeOrder.created_at.desc())).all(), p)


def _replace_lines(db, co, lines: list[COLineIn]):
    for ln in db.scalars(select(ChangeOrderLine).where(ChangeOrderLine.change_order_id == co.id)):
        db.delete(ln)
    db.flush()
    for ln in lines:
        db.add(ChangeOrderLine(change_order_id=co.id, **ln.model_dump()))
    db.flush()
    _co_amounts(db, co)


@router.post("/projects/{pid}/change-orders", status_code=201)
def create_co(pid: uuid.UUID, body: ChangeOrderIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    authority = ensure_project(db, p, pid, "changeorder.request")
    pr = db.get(Project, pid)
    if not pr.accepted_quotation_version_id:
        raise Validation("Change orders apply after a quotation is accepted; revise the quotation instead",
                         code="no_contract")
    co = ChangeOrder(project_id=pid, number=next_number(db, "change_order"), title=body.title,
                     description=body.description, kind=body.kind, schedule_impact_days=body.schedule_impact_days,
                     requested_by=p.id, media_ids=[str(m) for m in body.media_ids])
    db.add(co)
    db.flush()
    _replace_lines(db, co, body.lines)
    audit(db, "change_order.requested", "change_order", co.id, actor=p, authority=authority, project_id=pid)
    db.commit()
    return co_out(db, co, p)


@router.post("/change-orders/{cid}/estimate")
def estimate_co(cid: uuid.UUID, body: ChangeOrderIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    co, authority = load_scoped(db, p, ChangeOrder, cid, "changeorder.request")
    if co.status not in ("requested", "owner_returned"):
        raise Validation("Impact can only be estimated before owner approval", code="co_already_approved")
    if not body.lines:
        raise Validation("Add at least one priced line", {"lines": "required"}, code="no_priced_lines")
    co.title, co.description, co.kind = body.title, body.description, body.kind
    co.schedule_impact_days = body.schedule_impact_days
    _replace_lines(db, co, body.lines)
    advance("change_order", co, "impact_estimated", "estimate")
    co.estimated_by = p.id
    notify(db, users_with_permission(db, "changeorder.approve", co.project_id), "change_order.review",
           f"{co.number} awaiting owner review", link=f"/change-orders/{co.id}",
           project_id=co.project_id, exclude=p.id)
    audit(db, "change_order.estimated", "change_order", co.id, actor=p, authority=authority, project_id=co.project_id,
          net=co.net_impact, days=co.schedule_impact_days)
    db.commit()
    return co_out(db, co, p)


class OwnerDecision(BaseModel):
    decision: str = Field(pattern="^(approve|return)$")
    note: str | None = Field(default=None, max_length=2000)


@router.post("/change-orders/{cid}/owner-decision")
def owner_decide_co(cid: uuid.UUID, body: OwnerDecision, p: Principal = Depends(principal),
                    db: Session = Depends(get_db)):
    co, authority = load_scoped(db, p, ChangeOrder, cid, "changeorder.approve")
    ensure_independent(p, co.requested_by, co.estimated_by, what="this change order")
    if body.decision == "return" and not body.note:
        raise Validation("A note is required", {"note": "required"}, code="reason_required")
    advance("change_order", co, "owner_approved" if body.decision == "approve" else "owner_returned", body.decision)
    co.owner_decided_by, co.owner_note = p.id, body.note
    if body.decision == "approve":
        db.add(DecisionRequest(project_id=co.project_id, kind="change_order", title=f"{co.number} · {co.title}",
                               description=co.description, change_order_id=co.id, created_by=p.id,
                               due_date=date.today() + timedelta(days=7)))
    audit(db, "change_order.owner_decision", "change_order", co.id, actor=p, authority=authority,
          project_id=co.project_id, decision=body.decision)
    db.commit()
    return co_out(db, co, p)


class OfflineClientDecision(BaseModel):
    decision: str = Field(pattern="^(approve|decline)$")
    note: str | None = None
    evidence_media_id: uuid.UUID


@router.post("/change-orders/{cid}/record-client-decision")
def record_client_co(cid: uuid.UUID, body: OfflineClientDecision, p: Principal = Depends(principal),
                     db: Session = Depends(get_db)):
    co, authority = load_scoped(db, p, ChangeOrder, cid, "quote.issue")
    if get_or_404(db, MediaAsset, body.evidence_media_id).project_id != co.project_id:
        raise Validation("Evidence belongs to another project", code="wrong_project")
    apply_client_co_decision(db, co, body.decision, body.note, grant_id=None)
    audit(db, "change_order.client_decision_recorded", "change_order", co.id, actor=p, authority=authority,
          project_id=co.project_id, decision=body.decision, evidence=str(body.evidence_media_id))
    db.commit()
    return co_out(db, co, p)


def apply_client_co_decision(db: Session, co: ChangeOrder, decision: str, note: str | None, grant_id) -> None:
    advance("change_order", co, "client_approved" if decision == "approve" else "client_declined", decision)
    co.client_decided_at, co.client_note, co.client_grant_id = utcnow(), note, grant_id
    dr = db.scalar(select(DecisionRequest).where(DecisionRequest.change_order_id == co.id,
                                                 DecisionRequest.status == "pending"))
    if dr:
        dr.status = "approved" if decision == "approve" else "declined"
        dr.response_note, dr.responded_at, dr.grant_id = note, utcnow(), grant_id


@router.post("/change-orders/{cid}/apply")
def apply_co(cid: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    """Records the amended contract value, budget and schedule as a new baseline (prior baselines kept)."""
    co, authority = load_scoped(db, p, ChangeOrder, cid, "changeorder.approve")
    advance("change_order", co, "applied", "apply")
    co.applied_at = utcnow()
    pr = db.scalar(select(Project).where(Project.id == co.project_id).with_for_update())
    pr.contract_net += co.net_impact
    pr.contract_tax += co.tax_impact
    pr.contract_value = pr.contract_net + pr.contract_tax
    base_due = pr.revised_handover or pr.target_handover
    if base_due and co.schedule_impact_days:
        pr.revised_handover = base_due + timedelta(days=co.schedule_impact_days)
    budget = db.scalar(select(BudgetVersion).where(BudgetVersion.project_id == pr.id, BudgetVersion.status == "approved"))
    new_budget_total = (budget.total if budget else ZERO) + co.cost_impact
    if budget is not None and co.cost_impact:
        allocs = {a.category: a.amount for a in db.scalars(select(BudgetAllocation)
                                                           .where(BudgetAllocation.budget_id == budget.id))}
        allocs[f"change_order:{co.number}"] = max(co.cost_impact, ZERO)
        _create_budget(db, p, pr.id, new_budget_total, allocs if co.cost_impact > 0 else {}, kind="revised",
                       approved=True, reason=f"Change order {co.number}")
    n = (db.scalar(select(func.max(Baseline.version)).where(Baseline.project_id == pr.id)) or 0) + 1
    db.add(Baseline(project_id=pr.id, version=n, reason=f"Change order {co.number}", contract_value=pr.contract_value,
                    budget_total=new_budget_total if budget else None,
                    target_handover=pr.revised_handover or pr.target_handover, source_type="change_order",
                    source_id=co.id, created_by=p.id))
    db.flush()
    invoicing.follow_contract(db, pr, f"Change order {co.number}")
    audit(db, "change_order.applied", "change_order", co.id, actor=p, authority=authority, project_id=pr.id,
          contract_value=pr.contract_value)
    db.commit()
    return co_out(db, co, p)
