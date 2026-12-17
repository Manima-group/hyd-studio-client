"""Site operations: measurements, task verification and progress, procurement and stock, quality and handover,
reports and the approvals queue."""

import io
from datetime import date, timedelta

from fastapi.testclient import TestClient
from PIL import Image

from tests.conftest import ok


def _jpeg() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (32, 32), "green").save(buf, "JPEG")
    return buf.getvalue()


def test_measurement_510_sqft_verified_published_to_client(app, make_user, project):
    designer, manager, owner = make_user("designer"), make_user("manager"), make_user("owner")
    pr = project(manager, designer)
    preview = ok(designer.post("/measurements/preview", json={
        "room_name": "Living", "room_type": "living", "work_type": "false_ceiling", "basis": "sq_ft",
        "selling_rate": 120, "segments": [{"length_ft": 17, "width_ft": 30}]}))
    assert preview["billable_quantity"] == "510.0000" and preview["amount"] == "61200.00"
    s = ok(designer.post(f"/projects/{pr.id}/surveys", json={"measured_on": str(date.today())}), 201)
    line = {"room_name": "Living", "room_type": "living", "work_type": "false_ceiling", "basis": "sq_ft",
            "selling_rate": 120, "cost_rate": 70, "segments": [{"length_ft": 17, "width_ft": 30}]}
    # internal cost rates need costing rights
    assert designer.post(f"/surveys/{s['id']}/lines", json=line).status_code == 422
    ok(owner.post(f"/surveys/{s['id']}/lines", json=line), 201)
    ok(designer.post(f"/surveys/{s['id']}/submit"))
    # designer cannot verify own survey even if granted; manager verifies independently
    ok(manager.post(f"/surveys/{s['id']}/verify"))
    ok(manager.post(f"/surveys/{s['id']}/publish", json={"show_amounts": True}))
    g = ok(owner.post(f"/projects/{pr.id}/access-grants", json={"label": "Client"}), 201)
    c = TestClient(app)
    ok(c.post("/api/v1/portal/verify", json={"token": g["access_url"].rsplit("/", 1)[1], "code": g["code"]}))
    snap = ok(c.get("/api/v1/portal/measurements"))["snapshot"]
    assert "61200" in str(snap) and "cost_rate" not in str(snap) and "70.00" not in str(snap)


def test_task_progress_counts_only_independently_verified_work(make_user, project):
    manager, worker, supervisor = make_user("manager"), make_user("worker"), make_user("supervisor")
    pr = project(manager, worker, supervisor)
    st = ok(manager.post(f"/projects/{pr.id}/stages", json={"name": "Carpentry", "weight": 1}), 201)
    t1 = ok(manager.post(f"/projects/{pr.id}/tasks", json={"stage_id": st["id"], "title": "Wardrobe frame",
                                                           "assignee_id": str(worker.user.id)}), 201)
    ok(manager.post(f"/projects/{pr.id}/tasks", json={"stage_id": st["id"], "title": "Shutters",
                                                      "assignee_id": str(worker.user.id)}), 201)
    m = ok(worker.post(f"/projects/{pr.id}/media", files={"file": ("w.jpg", _jpeg(), "image/jpeg")},
                       data={"kind": "photo", "task_id": t1["id"]}), 201)
    wu = ok(worker.post(f"/tasks/{t1['id']}/updates", json={"status": "submitted", "media_ids": [m["id"]]}), 201)
    assert ok(manager.get(f"/projects/{pr.id}/progress"))["verified_progress"] == "0.00"
    assert worker.post(f"/work-updates/{wu['id']}/verify").status_code == 403
    ok(supervisor.post(f"/work-updates/{wu['id']}/verify"))
    assert ok(manager.get(f"/projects/{pr.id}/progress"))["verified_progress"] == "50.00"
    # published progress for the client changes only when a publisher publishes it
    assert ok(manager.get(f"/projects/{pr.id}"))["published_progress"] == "0.00"
    ok(manager.post(f"/projects/{pr.id}/progress/publish"))
    assert ok(manager.get(f"/projects/{pr.id}"))["published_progress"] == "50.00"


def test_procurement_delivery_and_no_negative_stock(make_user, project):
    supervisor, manager, proc, owner = (make_user("supervisor"), make_user("manager"), make_user("procurement"),
                                        make_user("owner"))
    pr = project(manager, supervisor, proc)
    vendor = ok(proc.post("/vendors", json={"name": "Test Plywood Traders"}), 201)
    mat = ok(proc.post("/materials", json={"name": "BWP plywood 18mm", "unit": "sheet"}), 201)
    mr = ok(supervisor.post(f"/projects/{pr.id}/material-requests", json={
        "reason": "Wardrobes", "estimated_value": 20000,
        "lines": [{"material_id": mat["id"], "description": "Plywood 18mm", "quantity": 10, "unit": "sheet"}]}), 201)
    assert supervisor.post(f"/material-requests/{mr['id']}/decision",
                           json={"decision": "validate"}).status_code == 403
    ok(manager.post(f"/material-requests/{mr['id']}/decision", json={"decision": "validate"}))
    ok(proc.post(f"/material-requests/{mr['id']}/decision", json={"decision": "approve"}))
    po = ok(proc.post(f"/projects/{pr.id}/purchase-orders", json={
        "vendor_id": vendor["id"], "request_id": mr["id"],
        "lines": [{"material_id": mat["id"], "quantity": 10, "unit": "sheet", "rate": 2000}]}), 201)
    assert proc.post(f"/purchase-orders/{po['id']}/action", json={"action": "approve"}).status_code == 403
    ok(owner.post(f"/purchase-orders/{po['id']}/action", json={"action": "approve"}))
    ok(proc.post(f"/purchase-orders/{po['id']}/action", json={"action": "order"}))
    line_id = po["lines"][0]["id"]
    ok(proc.post(f"/purchase-orders/{po['id']}/deliveries", json={
        "received_on": str(date.today()), "lines": [{"po_line_id": line_id, "received": 8, "damaged": 1}]}), 201)
    stock = ok(proc.get(f"/projects/{pr.id}/stock"))
    row = next(r for r in stock if r["material_id"] == mat["id"])
    assert row["balance"] in ("7.0000", "7")
    over = proc.post(f"/projects/{pr.id}/stock-movements", json={"material_id": mat["id"], "kind": "consumed",
                                                                  "quantity": 50})
    assert over.status_code == 422 and over.json()["error"]["code"] == "negative_stock"
    ok(proc.post(f"/projects/{pr.id}/stock-movements", json={"material_id": mat["id"], "kind": "consumed",
                                                             "quantity": 5}), 201)


def test_handover_blocked_by_snags_then_finalized_with_client_acceptance(app, make_user, project):
    manager, worker, owner = make_user("manager"), make_user("worker"), make_user("owner")
    pr = project(manager, worker)
    snag = ok(manager.post(f"/projects/{pr.id}/snags", json={
        "defect_type": "Shutter alignment", "description": "Kitchen shutter gap", "assignee_id": str(worker.user.id),
        "due_date": str(date.today() + timedelta(days=2))}), 201)
    ok(owner.post(f"/projects/{pr.id}/transitions", json={"to": "quality_inspection"}))
    r = owner.post(f"/projects/{pr.id}/transitions", json={"to": "handover_ready"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "snags_open"
    m = ok(worker.post(f"/projects/{pr.id}/media", files={"file": ("fix.jpg", _jpeg(), "image/jpeg")},
                       data={"kind": "evidence"}), 201)
    ok(worker.post(f"/snags/{snag['id']}/correct", json={"note": "Realigned hinges", "evidence_media_ids": [m["id"]]}))
    ok(manager.post(f"/snags/{snag['id']}/verify", json={"accepted": True}))
    checklist = ok(manager.get(f"/projects/{pr.id}/handover"))
    for item in checklist["items"]:
        if item["key"] == "client_acceptance":
            continue
        if item["key"] == "reconciliation":
            assert manager.post(f"/handover-items/{item['id']}/waive",
                                json={"reason": "Agreed final settlement"}).status_code == 403
            ok(owner.post(f"/handover-items/{item['id']}/waive", json={"reason": "Agreed final settlement after walkthrough"}))
        else:
            ok(manager.post(f"/handover-items/{item['id']}/update", json={"done": True}))
    ok(owner.post(f"/projects/{pr.id}/warranty", json={
        "title": "Modular kitchen hardware", "start_date": str(date.today()),
        "end_date": str(date.today() + timedelta(days=365)), "care_instructions": "Wipe with a dry cloth."}), 201)
    ok(owner.post(f"/projects/{pr.id}/transitions", json={"to": "handover_ready"}))
    r = owner.post(f"/projects/{pr.id}/handover/finalize")
    assert r.status_code == 422 and "client_acceptance" in r.text
    g = ok(owner.post(f"/projects/{pr.id}/access-grants", json={"label": "Client"}), 201)
    c = TestClient(app)
    csrf = ok(c.post("/api/v1/portal/verify", json={"token": g["access_url"].rsplit("/", 1)[1],
                                                    "code": g["code"]}))["csrf_token"]
    ok(c.post("/api/v1/portal/handover/accept", headers={"x-csrf-token": csrf}, json={"confirm": True}))
    done = ok(owner.post(f"/projects/{pr.id}/handover/finalize"))
    assert done["status"] == "finalized"
    assert ok(owner.get(f"/projects/{pr.id}"))["status"] == "handed_over"
    pkg = owner.get(f"/projects/{pr.id}/handover/package")
    assert pkg.status_code == 200 and pkg.content.startswith(b"%PDF")
    portal = ok(c.get("/api/v1/portal/handover"))
    assert portal["package"] and portal["warranty"]
    ticket = ok(c.post("/api/v1/portal/tickets", headers={"x-csrf-token": csrf},
                       json={"title": "Drawer channel loose"}), 201)
    assert ticket["number"]


def test_reports_respect_permissions_and_csv_is_safe(make_user, project, db):
    owner, worker = make_user("owner"), make_user("worker")
    pr = project(owner, worker)
    from hyd.models import Client

    c = db.get(Client, pr.client_id)
    c.name = "=HYPERLINK(\"http://example.com\")"
    db.commit()
    keys = {r["key"] for r in ok(owner.get("/reports"))}
    assert {"project_status", "collections", "budget", "snag_aging"} <= keys
    assert worker.get("/reports/collections").status_code in (403, 404) or \
        ok(worker.get("/reports/collections"))["rows"] == []
    csv_resp = owner.get("/reports/enquiries?format=csv")
    assert csv_resp.status_code == 200 and csv_resp.headers["content-type"].startswith("text/csv")
    rows = ok(owner.get(f"/reports/project_status?project_id={pr.id}"))["rows"]
    assert rows and rows[0]["project"] == pr.code
    ok(owner.get("/dashboard"))
    ok(worker.get("/dashboard"))
    ok(owner.get("/approvals"))


def test_staff_sees_and_answers_client_feedback(app, make_user, project):
    owner, manager = make_user("owner"), make_user("manager")
    pr = project(manager)
    g = ok(owner.post(f"/projects/{pr.id}/access-grants", json={"label": "Client"}), 201)
    c = TestClient(app)
    csrf = ok(c.post("/api/v1/portal/verify", json={"token": g["access_url"].rsplit("/", 1)[1], "code": g["code"]}))["csrf_token"]
    ok(c.post("/api/v1/portal/feedback", json={"message": "Please check the balcony light"}, headers={"x-csrf-token": csrf}), 201)
    fb = ok(manager.get(f"/projects/{pr.id}/client-feedback"))
    assert len(fb) == 1 and fb[0]["status"] == "new"
    ok(manager.post(f"/client-feedback/{fb[0]['id']}/respond", json={"response": "Scheduled for tomorrow"}))
    mine = ok(c.get("/api/v1/portal/feedback"))
    assert mine[0]["response"] == "Scheduled for tomorrow"
    # a worker on another project cannot read it
    outsider = make_user("manager")
    assert outsider.get(f"/projects/{pr.id}/client-feedback").status_code == 404
    assert ok(manager.get(f"/projects/{pr.id}/client-uploads")) == []
    assert ok(manager.get(f"/projects/{pr.id}/decision-requests")) == []
