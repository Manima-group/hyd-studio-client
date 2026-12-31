"""Everything that waits for approval can be opened in full, by the approver and by the person who sent it."""

import uuid
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import select

from tests.conftest import ok
from tests.test_operations import _jpeg


def _photo(api, pid, kind="evidence"):
    return ok(api.post(f"/projects/{pid}/media", files={"file": ("site.jpg", _jpeg(), "image/jpeg")}, data={"kind": kind}),
              201)["id"]


@pytest.fixture
def waiting(db, make_user, project):
    """One record of every kind, sent by ``sender`` and waiting for a decision."""
    from hyd import models as m

    owner, sender = make_user("owner"), make_user("owner")
    pr = project(owner, sender)
    pid, by, photo = pr.id, sender.user.id, _photo(sender, pr.id)
    vendor = m.Vendor(name="Sample Vendor", normalized_name=f"sample {uuid.uuid4().hex[:6]}")
    material = m.Material(name=f"Sample Board {uuid.uuid4().hex[:6]}", unit="sheet")
    stage = m.Stage(project_id=pid, name="Carpentry", weight=100, sort=0)
    design = m.Design(project_id=pid, title="Kitchen", category="plan", created_by=by)
    quote = m.Quotation(project_id=pid, number=f"Q-{uuid.uuid4().hex[:6]}", title="Interiors")
    db.add_all([vendor, material, stage, design, quote])
    db.flush()
    task = m.Task(project_id=pid, stage_id=stage.id, title="Fix shutters", assignee_id=by, status="submitted")
    survey = m.SurveyRevision(project_id=pid, revision=1, status="submitted", submitted_by=by, notes="Damp wall")
    estimate = m.EstimateVersion(project_id=pid, version=1, status="submitted", submitted_by=by)
    version = m.QuotationVersion(quotation_id=quote.id, project_id=pid, revision=1, status="review", prepared_by=by,
                                 terms="Pay on time")
    mr = m.MaterialRequest(project_id=pid, number=f"MR-{uuid.uuid4().hex[:6]}", status="requested", requested_by=by, reason="Short")
    po = m.PurchaseOrder(project_id=pid, vendor_id=vendor.id, number=f"PO-{uuid.uuid4().hex[:6]}", status="draft",
                         total=Decimal("500"), created_by=by)
    db.add_all([task, survey, estimate, version, mr, po])
    db.flush()
    db.add_all([
        m.WorkUpdate(project_id=pid, task_id=task.id, submitted_by=by, reported_status="submitted", note="Done",
                     media_ids=[photo], decision="pending"),
        m.MeasurementLine(survey_id=survey.id, room_name="Hall", work_type="painting", basis="sq_ft", billable_quantity=100,
                          selling_rate=20, cost_rate=11, amount=2000),
        m.EstimateLine(estimate_id=estimate.id, sort=0, category="painting", description="Paint", quantity=100, unit="sq_ft",
                       material_cost_rate=5, labour_cost_rate=6, selling_rate=20),
        m.QuotationLine(version_id=version.id, group_name="Hall", group_sort=0, sort=0, description="Painting", unit="sq_ft",
                        quantity=100, rate=20),
        m.QuotationResponse(version_id=version.id, project_id=pid, action="REQUEST_CORRECTION", note="Change the colour"),
        m.DesignVersion(design_id=design.id, project_id=pid, version=1, status="review", media_ids=[photo], created_by=by),
        m.ChangeOrder(project_id=pid, number=f"CO-{uuid.uuid4().hex[:6]}", title="Extra shelf", kind="addition",
                      status="impact_estimated", net_impact=100, cost_impact=60, requested_by=by, estimated_by=by),
        m.MaterialRequestLine(request_id=mr.id, description="Plywood", quantity=4, unit="sheet"),
        m.PurchaseOrderLine(po_id=po.id, material_id=material.id, description="Plywood", quantity=5, unit="sheet", rate=100),
        m.ExpenseBill(project_id=pid, vendor_name="Sample Vendor", bill_number="B-7", amount=750, status="submitted",
                      original_media_id=uuid.UUID(photo), submitted_by=by),
        m.Payment(project_id=pid, kind="payment", amount=900, method="upi", paid_on=date.today(), status="pending", recorded_by=by),
        m.Payment(project_id=pid, kind="payment", amount=800, method="cash", paid_on=date.today(), status="reversal_pending",
                  recorded_by=by, reversal_requested_by=by, reversal_reason="Entered twice"),
        m.AttendanceException(project_id=pid, user_id=by, kind="policy", reasons=["outside_geofence"], status="open"),
        m.Publication(project_id=pid, kind="photo", media_id=uuid.UUID(photo), title="Progress", status="pending", requested_by=by),
        m.DailyReport(project_id=pid, report_date=date.today(), author_id=by, summary="Painted hall", auto_facts={}, status="submitted"),
        m.Snag(project_id=pid, defect_type="Scratch", description="On door", priority="normal", status="corrected",
               evidence_media_ids=[photo], corrected_by=by),
    ])
    db.commit()
    return owner, sender, pr


def test_every_kind_waiting_for_approval_opens_in_full(waiting):
    from hyd.routers.reports import QUEUES
    from hyd.routers.review import KINDS

    owner, sender, pr = waiting
    queue = [i for i in ok(owner.get("/approvals")) if i["project_id"] == str(pr.id)]
    assert {i["kind"] for i in queue} == {q.kind for q in QUEUES} <= set(KINDS)
    sheets = {i["kind"]: ok(owner.get(f"/review/{i['kind']}/{i['id']}")) for i in queue}
    for kind, s in sheets.items():
        assert s["facts"] or s["notes"], kind
        if kind != "quotation_request":  # sent by the client
            assert sender.user.display_name in [x["name"] for x in s["people"]], kind
    for kind in ("work_update", "design", "bill", "publication", "snag"):
        assert len(sheets[kind]["media"]) == 1, kind
    for kind in ("survey", "estimate", "quotation", "material_request", "purchase_order"):
        assert len(sheets[kind]["table"]["rows"]) == 1, kind
    assert "no_proof" in sheets["payment"]["warnings"]
    # The cost behind a measurement is not on the sheet, even for the owner: it belongs to the estimate.
    assert "11.00" not in str(sheets["survey"])


def test_sender_sees_what_they_sent_and_it_leaves_the_list_once_decided(waiting):
    owner, sender, pr = waiting
    sent = [i for i in ok(sender.get("/approvals/sent")) if i["project_id"] == str(pr.id)]
    assert {i["kind"] for i in sent} >= {"bill", "work_update", "publication", "payment_reversal", "purchase_order"}
    assert not [i for i in ok(owner.get("/approvals/sent")) if i["project_id"] == str(pr.id)]
    bill = next(i for i in sent if i["kind"] == "bill")
    assert ok(sender.get(f"/review/bill/{bill['id']}")) == ok(owner.get(f"/review/bill/{bill['id']}"))
    ok(owner.post(f"/bills/{bill['id']}/return", json={"reason": "Wrong amount"}))
    assert bill["id"] not in [i["id"] for i in ok(sender.get("/approvals/sent"))]


def test_sheets_keep_role_limits(waiting, db, make_user):
    from hyd.models import MaterialRequest, ProjectMember

    owner, _, pr = waiting
    ids = {i["kind"]: i["id"] for i in ok(owner.get("/approvals")) if i["project_id"] == str(pr.id)}
    outsider, worker, manager = make_user("supervisor"), make_user("worker"), make_user("manager")
    for u in (worker, manager):
        db.add(ProjectMember(project_id=pr.id, user_id=u.user.id, responsibility="test"))
    mine = MaterialRequest(project_id=pr.id, number=f"MR-{uuid.uuid4().hex[:6]}", status="requested", requested_by=worker.user.id)
    db.add(mine)
    db.commit()
    assert outsider.get(f"/review/bill/{ids['bill']}").status_code == 404
    for kind in ("bill", "payment", "estimate", "quotation", "material_request"):
        assert worker.get(f"/review/{kind}/{ids[kind]}").status_code == 403, kind
    assert ok(worker.get(f"/review/material_request/{mine.id}"))["title"] == mine.number
    assert manager.get(f"/review/estimate/{ids['estimate']}").status_code == 403
    change = ok(manager.get(f"/review/change_order/{ids['change_order']}"))
    assert "cost_impact" not in [f["key"] for f in change["facts"]]
    order = ok(manager.get(f"/review/purchase_order/{ids['purchase_order']}"))
    assert "prices_hidden" in order["warnings"] and "500" not in str(order["facts"])
    assert owner.get(f"/review/unknown/{uuid.uuid4()}").status_code == 404


def test_every_label_on_a_sheet_is_translated():
    import json
    import re
    from pathlib import Path

    root = Path(__file__).resolve().parents[3]
    source = (root / "apps/api/hyd/routers/review.py").read_text()
    keys = set(re.findall(r's\.(?:fact|note|person)\("(\w+)"', source)) | set(re.findall(r'\("(\w+)", "(?:text|money|qty|percent|date|unit|status)"\)', source))
    keys |= {w for group in re.findall(r"for key in \(([^)]*)\)", source) for w in re.findall(r'"(\w+)"', group)}
    warnings = set(re.findall(r'warnings\.append\("(\w+)"\)', source))
    text = (root / "apps/web/src/lib/i18n/en.ts").read_text()
    known = {json.loads(k) for k in re.findall(r'^  ("[^"]+"):', text, re.M)}
    missing = {f"review.{k}" for k in keys} | {f"review.warn_{w}" for w in warnings}
    assert not missing - known, sorted(missing - known)


def test_visit_without_a_project_does_not_break_the_approvals_report(make_user, db):
    from hyd.models import SiteVisit
    from tests.test_enquiry_flow import _visited

    owner, manager, visitor = make_user("owner"), make_user("manager"), make_user("supervisor")
    _, v, _ = _visited(manager, visitor)
    assert db.scalar(select(SiteVisit.project_id).where(SiteVisit.id == uuid.UUID(v["id"]))) is None
    ok(owner.get("/reports/approvals"))
    sheet = ok(owner.get(f"/review/site_visit/{v['id']}"))
    assert sheet["table"]["rows"][0][:3] == ["Living room", "12' 6\"", "10'"] and len(sheet["media"]) == 1
    assert v["id"] in [i["id"] for i in ok(visitor.get("/approvals/sent"))]
    assert ok(visitor.get(f"/review/site_visit/{v['id']}"))["title"] == sheet["title"]
    assert make_user("worker").get(f"/review/site_visit/{v['id']}").status_code == 404


def test_site_request_goes_to_the_administrator_who_checks_the_need(make_user, project):
    supervisor, manager, proc, owner = (make_user(r) for r in ("supervisor", "manager", "procurement", "owner"))
    pr = project(manager, supervisor, proc)
    item = {"lines": [{"description": "Fevicol drum", "quantity": 10, "unit": "drum"}]}
    assert manager.post(f"/projects/{pr.id}/material-requests", json=item).status_code == 422  # must say what it is for
    first = ok(supervisor.post(f"/projects/{pr.id}/material-requests", json={**item, "reason": "Kitchen shutters"}), 201)
    mine = ok(manager.post(f"/projects/{pr.id}/material-requests", json={**item, "reason": "Wardrobes"}), 201)
    path = f"/material-requests/{mine['id']}/decision"

    # Only the administrator is asked: not the manager who raised it, nor procurement, who will buy it.
    waiting = lambda api: {i["id"] for i in ok(api.get("/approvals")) if i["kind"] == "material_request"}  # noqa: E731
    assert {first["id"], mine["id"]} <= waiting(owner)
    assert not {first["id"], mine["id"]} & (waiting(manager) | waiting(proc) | waiting(supervisor))
    note = next(n for n in ok(owner.get("/notifications"))["items"] if n["kind"] == "material_request.created")
    assert "Fevicol drum 10 drum" in note["body"]
    flags = {m["id"]: m["can_approve"] for m in ok(owner.get("/material-requests?limit=200"))["items"]}
    assert flags[first["id"]] and flags[mine["id"]]
    assert not any(m["can_approve"] for m in ok(manager.get("/material-requests?limit=200"))["items"])

    sheet = ok(owner.get(f"/review/material_request/{mine['id']}"))
    assert "requested_before" in sheet["warnings"] and "Wardrobes" in str(sheet["notes"])
    assert "client" in {f["key"] for f in sheet["facts"]}
    assert owner.post(path, json={"decision": "approve"}).status_code == 422
    ok(owner.post(path, json={"decision": "approve", "need_verified": True}))
    ok(owner.post(f"/material-requests/{first['id']}/decision", json={"decision": "reject", "note": "Already covered"}))
    assert "material_request.approved" in {n["kind"] for n in ok(manager.get("/notifications"))["items"]}
    assert "material_request.rejected" in {n["kind"] for n in ok(supervisor.get("/notifications"))["items"]}
    assert "material_request.to_order" in {n["kind"] for n in ok(proc.get("/notifications"))["items"]}


def test_an_administrators_own_request_goes_to_someone_else(monkeypatch):
    from types import SimpleNamespace

    from hyd.services import material_requests as mr

    me, admin, buyer = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    who = {}
    monkeypatch.setattr(mr, "users_with_permission", lambda db, perm, pid: who[perm])
    for buyers, admins, expected in (([me, admin, buyer], [me, admin], {admin}), ([me, buyer], [me], {buyer}), ([me], [me], {me})):
        who.update({"materials.approve": buyers, "estimate.approve": admins})
        assert mr.request_approvers(None, SimpleNamespace(project_id=None, requested_by=me)) == expected
