"""Site survey, room measurements, BOQ and client-safe publication."""

import uuid
from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from hyd.core.bulk import group
from hyd.core.deps import Principal, audit, ensure_project, load_scoped, principal
from hyd.core.errors import Validation
from hyd.core.money import r2
from hyd.core.serialize import dump
from hyd.core.units import BASES, MeasurementError, Segment, measure, sqft_to_sqm
from hyd.core.workflow import advance
from hyd.db import get_db, utcnow
from hyd.models import MeasurementLine, MeasurementSegment, SurveyPublication, SurveyRevision, User

router = APIRouter(tags=["surveys"])

WORK_TYPES = {"false_ceiling", "wall_paneling", "painting", "flooring", "wardrobes", "modular_kitchen", "electrical",
              "plumbing", "civil", "furniture", "doors_windows", "finish_work", "custom"}
ROOM_TYPES = {"living", "bedroom", "kitchen", "washroom", "balcony", "foyer", "utility", "dining", "study", "other"}


class SegmentIn(BaseModel):
    label: str | None = Field(default=None, max_length=80)
    length_ft: Decimal | None = Field(default=None, ge=0)
    length_in: Decimal | None = Field(default=None, ge=0, lt=12)
    width_ft: Decimal | None = Field(default=None, ge=0)
    width_in: Decimal | None = Field(default=None, ge=0, lt=12)
    count: Decimal = Field(default=Decimal("1"), gt=0)
    deduct: bool = False


class LineIn(BaseModel):
    floor: str | None = Field(default=None, max_length=40)
    room_name: str = Field(min_length=1, max_length=120)
    room_type: str = "other"
    work_type: str
    description: str | None = Field(default=None, max_length=2000)
    location: str | None = Field(default=None, max_length=120)
    specification: str | None = Field(default=None, max_length=2000)
    basis: str
    repeat: Decimal = Field(default=Decimal("1"), gt=0)
    manual_quantity: Decimal | None = Field(default=None, gt=0)
    manual_reason: str | None = None
    selling_rate: Decimal = Field(ge=0)
    cost_rate: Decimal | None = Field(default=None, ge=0)
    planned_workers: int = Field(default=0, ge=0)
    trade: str | None = Field(default=None, max_length=60)
    segments: list[SegmentIn] = []
    sort: int = 0

    @model_validator(mode="after")
    def _check(self):
        if self.work_type not in WORK_TYPES:
            raise ValueError("unknown work type")
        if self.room_type not in ROOM_TYPES:
            raise ValueError("unknown room type")
        if self.basis not in BASES:
            raise ValueError("unknown unit basis")
        return self


def _compute(body: LineIn):
    try:
        return measure(body.basis, [Segment(**s.model_dump(exclude={"label"})) for s in body.segments],
                       repeat=body.repeat, manual_quantity=body.manual_quantity, manual_reason=body.manual_reason)
    except MeasurementError as e:
        raise Validation("Measurement is incomplete or invalid", {e.field: e.code}, code="invalid_measurement") from e


def lines_out(db: Session, lines: list[MeasurementLine], costs: bool) -> list[dict]:
    segs = group(db, MeasurementSegment.line_id, (ln.id for ln in lines), MeasurementSegment.created_at)
    return [dump(ln, include_costs=costs, segments=[dump(s) for s in segs[ln.id]],
                 measured_area_sqm=str(sqft_to_sqm(ln.measured_area_sqft).quantize(Decimal("0.0001")))
                 if ln.measured_area_sqft is not None else None) for ln in lines]


def line_out(db: Session, ln: MeasurementLine, costs: bool) -> dict:
    return lines_out(db, [ln], costs)[0]


def survey_out(db: Session, s: SurveyRevision, p: Principal) -> dict:
    costs = p.has("costing.view", s.project_id)
    lines = lines_out(db, db.scalars(select(MeasurementLine).where(MeasurementLine.survey_id == s.id)
                                     .order_by(MeasurementLine.sort, MeasurementLine.room_name)).all(), costs)
    visitor = db.get(User, s.site_visitor_id) if s.site_visitor_id else None
    return dump(s, lines=lines, summary=summarize(lines), site_visitor_name=visitor.display_name if visitor else None)


def summarize(lines: list[dict]) -> dict:
    rooms: dict[str, dict] = {}
    cats: dict[str, dict] = {}
    area_priced = Decimal(0)
    total = Decimal(0)
    for ln in lines:
        amt = Decimal(ln["amount"])
        total += amt
        if ln["basis"] in ("sq_ft", "sq_m") and ln["measured_area_sqft"]:
            area_priced += Decimal(ln["measured_area_sqft"])
        r = rooms.setdefault(ln["room_name"], {"room": ln["room_name"], "lines": 0, "amount": Decimal(0),
                                               "planned_workers": 0})
        r["lines"] += 1
        r["amount"] += amt
        r["planned_workers"] += ln["planned_workers"]
        c = cats.setdefault(ln["work_type"], {"work_type": ln["work_type"], "amount": Decimal(0), "lines": 0})
        c["amount"] += amt
        c["lines"] += 1
    return {
        "rooms": [{**v, "amount": str(v["amount"])} for v in rooms.values()],
        "categories": [{**v, "amount": str(v["amount"])} for v in cats.values()],
        "area_priced_work_sqft": str(area_priced),
        "selling_total": str(r2(total)),
        "note": "Work-surface areas can overlap and are not the property floor area.",
    }


@router.get("/projects/{pid}/surveys")
def list_surveys(pid: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    ensure_project(db, p, pid, "survey.edit", "survey.verify", "survey.publish", "quote.manage", "estimate.manage")
    rows = db.scalars(select(SurveyRevision).where(SurveyRevision.project_id == pid)
                      .order_by(SurveyRevision.revision.desc()))
    return [dump(s) for s in rows]


class SurveyIn(BaseModel):
    measured_on: date | None = None
    property_area: Decimal | None = Field(default=None, gt=0)
    property_area_unit: str = Field(default="sq_ft", pattern="^(sq_ft|sq_m)$")
    existing_conditions: str | None = None
    access_notes: str | None = None
    client_preferences: str | None = None
    budget_note: str | None = None
    notes: str | None = None
    copy_from_survey_id: uuid.UUID | None = None


@router.post("/projects/{pid}/surveys", status_code=201)
def create_survey(pid: uuid.UUID, body: SurveyIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    """New survey revision. Copying a previous revision keeps that revision unchanged (history preserved)."""
    authority = ensure_project(db, p, pid, "survey.edit")
    n = (db.scalar(select(func.max(SurveyRevision.revision)).where(SurveyRevision.project_id == pid)) or 0) + 1
    data = body.model_dump(exclude={"copy_from_survey_id"})
    s = SurveyRevision(project_id=pid, revision=n, site_visitor_id=p.id, **data)
    if body.copy_from_survey_id:
        src, _ = load_scoped(db, p, SurveyRevision, body.copy_from_survey_id)
        if src.project_id != pid:
            raise Validation("Source survey belongs to another project", code="wrong_project")
        s.supersedes_id = src.id
    db.add(s)
    db.flush()
    if body.copy_from_survey_id:
        for ln in db.scalars(select(MeasurementLine).where(MeasurementLine.survey_id == body.copy_from_survey_id)):
            new = MeasurementLine(**{k: getattr(ln, k) for k in dump(ln) if k not in (
                "id", "survey_id", "created_at", "updated_at", "row_version")}, survey_id=s.id)
            db.add(new)
            db.flush()
            for sg in db.scalars(select(MeasurementSegment).where(MeasurementSegment.line_id == ln.id)):
                db.add(MeasurementSegment(line_id=new.id, label=sg.label, length_ft=sg.length_ft,
                                          length_in=sg.length_in, width_ft=sg.width_ft, width_in=sg.width_in,
                                          count=sg.count, deduct=sg.deduct))
    audit(db, "survey.created", "survey", s.id, actor=p, authority=authority, project_id=pid, revision=n)
    db.commit()
    return survey_out(db, s, p)


@router.get("/surveys/{sid}")
def get_survey(sid: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    s, _ = load_scoped(db, p, SurveyRevision, sid, "survey.edit", "survey.verify", "survey.publish", "quote.manage",
                       "estimate.manage")
    return survey_out(db, s, p)


def _editable(s: SurveyRevision) -> None:
    if s.status not in ("draft", "returned"):
        raise Validation("Only draft or returned survey revisions can be edited; create a new revision",
                         code="survey_locked")


@router.patch("/surveys/{sid}")
def update_survey(sid: uuid.UUID, body: SurveyIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    s, authority = load_scoped(db, p, SurveyRevision, sid, "survey.edit")
    _editable(s)
    for k, v in body.model_dump(exclude={"copy_from_survey_id"}, exclude_unset=True).items():
        setattr(s, k, v)
    audit(db, "survey.updated", "survey", s.id, actor=p, authority=authority, project_id=s.project_id)
    db.commit()
    return survey_out(db, s, p)


def _apply_line(db: Session, ln: MeasurementLine, body: LineIn) -> None:
    res = _compute(body)
    data = body.model_dump(exclude={"segments"})
    for k, v in data.items():
        setattr(ln, k, v)
    ln.measured_area_sqft = res.measured_area_sqft
    ln.billable_quantity = res.billable_quantity
    ln.amount = r2(res.billable_quantity * body.selling_rate)
    db.flush()
    for sg in db.scalars(select(MeasurementSegment).where(MeasurementSegment.line_id == ln.id)):
        db.delete(sg)
    db.flush()
    for sg in body.segments:
        db.add(MeasurementSegment(line_id=ln.id, **sg.model_dump()))


@router.post("/surveys/{sid}/lines", status_code=201)
def add_line(sid: uuid.UUID, body: LineIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    s, authority = load_scoped(db, p, SurveyRevision, sid, "survey.edit")
    _editable(s)
    if body.cost_rate is not None and not p.has("costing.view", s.project_id):
        raise Validation("You cannot set internal cost rates", {"cost_rate": "not_allowed"}, code="cost_not_allowed")
    ln = MeasurementLine(survey_id=s.id, room_name=body.room_name, work_type=body.work_type, basis=body.basis,
                         billable_quantity=Decimal("1"))
    db.add(ln)
    db.flush()
    _apply_line(db, ln, body)
    audit(db, "survey.line_added", "survey", s.id, actor=p, authority=authority, project_id=s.project_id)
    db.commit()
    return line_out(db, ln, p.has("costing.view", s.project_id))


@router.put("/measurement-lines/{lid}")
def update_line(lid: uuid.UUID, body: LineIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    from hyd.core.deps import get_or_404

    ln = get_or_404(db, MeasurementLine, lid)
    s, authority = load_scoped(db, p, SurveyRevision, ln.survey_id, "survey.edit")
    _editable(s)
    costs = p.has("costing.view", s.project_id)
    if not costs:
        body.cost_rate = ln.cost_rate  # preserve internal value the user cannot see
    _apply_line(db, ln, body)
    audit(db, "survey.line_updated", "survey", s.id, actor=p, authority=authority, project_id=s.project_id)
    db.commit()
    return line_out(db, ln, costs)


@router.post("/measurement-lines/{lid}/delete")
def delete_line(lid: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    from hyd.core.deps import get_or_404

    ln = get_or_404(db, MeasurementLine, lid)
    s, authority = load_scoped(db, p, SurveyRevision, ln.survey_id, "survey.edit")
    _editable(s)  # only draft lines can be removed; published revisions are immutable
    db.delete(ln)
    audit(db, "survey.line_removed", "survey", s.id, actor=p, authority=authority, project_id=s.project_id)
    db.commit()
    return {"ok": True}


@router.post("/measurements/preview")
def preview(body: LineIn, p: Principal = Depends(principal)):
    """Stateless calculation preview; server values remain authoritative on save."""
    res = _compute(body)
    return {"measured_area_sqft": str(res.measured_area_sqft) if res.measured_area_sqft is not None else None,
            "billable_quantity": str(res.billable_quantity), "amount": str(r2(res.billable_quantity * body.selling_rate))}


@router.post("/surveys/{sid}/submit")
def submit_survey(sid: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    s, authority = load_scoped(db, p, SurveyRevision, sid, "survey.edit")
    if not db.scalar(select(MeasurementLine.id).where(MeasurementLine.survey_id == s.id).limit(1)):
        raise Validation("Add at least one measurement line", code="survey_empty")
    advance("survey", s, "submitted", "submit")
    s.submitted_by = p.id
    audit(db, "survey.submitted", "survey", s.id, actor=p, authority=authority, project_id=s.project_id)
    db.commit()
    return survey_out(db, s, p)


class ReturnIn(BaseModel):
    reason: str = Field(min_length=1, max_length=2000)


@router.post("/surveys/{sid}/verify")
def verify_survey(sid: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    s, authority = load_scoped(db, p, SurveyRevision, sid, "survey.verify")
    advance("survey", s, "verified", "verify")
    s.verified_by = p.id
    audit(db, "survey.verified", "survey", s.id, actor=p, authority=authority, project_id=s.project_id)
    db.commit()
    return survey_out(db, s, p)


@router.post("/surveys/{sid}/return")
def return_survey(sid: uuid.UUID, body: ReturnIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    s, authority = load_scoped(db, p, SurveyRevision, sid, "survey.verify")
    advance("survey", s, "returned", "return")
    s.return_reason = body.reason
    audit(db, "survey.returned", "survey", s.id, actor=p, authority=authority, project_id=s.project_id,
          reason=body.reason)
    db.commit()
    return survey_out(db, s, p)


def client_snapshot(db: Session, s: SurveyRevision) -> dict:
    """Client-safe snapshot: dimensions, conversions, quantities and selling amounts only."""
    lines = []
    for ln in db.scalars(select(MeasurementLine).where(MeasurementLine.survey_id == s.id)
                         .order_by(MeasurementLine.sort, MeasurementLine.room_name)):
        segs = [{k: str(v) if v is not None else None for k, v in {
            "label": sg.label, "length_ft": sg.length_ft, "length_in": sg.length_in, "width_ft": sg.width_ft,
            "width_in": sg.width_in, "count": sg.count, "deduct": sg.deduct}.items()}
            for sg in db.scalars(select(MeasurementSegment).where(MeasurementSegment.line_id == ln.id))]
        lines.append({
            "floor": ln.floor, "room_name": ln.room_name, "room_type": ln.room_type, "work_type": ln.work_type,
            "description": ln.description, "specification": ln.specification, "basis": ln.basis,
            "repeat": str(ln.repeat), "segments": segs,
            "measured_area_sqft": str(ln.measured_area_sqft) if ln.measured_area_sqft is not None else None,
            "measured_area_sqm": str(sqft_to_sqm(ln.measured_area_sqft).quantize(Decimal("0.01")))
            if ln.measured_area_sqft is not None else None,
            "billable_quantity": str(ln.billable_quantity), "selling_rate": str(ln.selling_rate),
            "amount": str(ln.amount),
        })
    return {"revision": s.revision, "measured_on": s.measured_on.isoformat() if s.measured_on else None,
            "property_area": str(s.property_area) if s.property_area is not None else None,
            "property_area_unit": s.property_area_unit, "lines": lines,
            "published_at": utcnow().isoformat()}


class PublishIn(BaseModel):
    show_amounts: bool = True


@router.post("/surveys/{sid}/publish")
def publish_survey(sid: uuid.UUID, body: PublishIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    s, authority = load_scoped(db, p, SurveyRevision, sid, "survey.publish")
    advance("survey", s, "published", "publish")
    snap = client_snapshot(db, s)
    if not body.show_amounts:
        for ln in snap["lines"]:
            ln.pop("selling_rate"), ln.pop("amount")
    for old in db.scalars(select(SurveyPublication).where(SurveyPublication.project_id == s.project_id,
                                                          SurveyPublication.withdrawn_at.is_(None))):
        old.withdrawn_at = utcnow()
    for older in db.scalars(select(SurveyRevision).where(SurveyRevision.project_id == s.project_id,
                                                         SurveyRevision.id != s.id,
                                                         SurveyRevision.status == "published")):
        older.status = "superseded"
    pub = SurveyPublication(project_id=s.project_id, survey_id=s.id, snapshot=snap, published_by=p.id)
    db.add(pub)
    audit(db, "survey.published", "survey", s.id, actor=p, authority=authority, project_id=s.project_id)
    db.commit()
    return {"publication_id": str(pub.id), "snapshot": snap}
