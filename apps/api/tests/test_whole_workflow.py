"""One client from the first call to after-sales service, with every step done by the role it belongs to.

``Team.step`` first lets everybody who should not be able to do a step try it, with the same request, and only then the right
person. So a permission that is too wide fails here, and so does one that is too narrow.
"""

import uuid
from datetime import date, timedelta

import pytest

from tests.conftest import ok
from tests.test_auto_invoices import text_of
from tests.test_enquiry_flow import _png
from tests.test_operations import _jpeg
from tests.test_quote_to_cash import client_session, setup_tax_and_terms

ROLES = ("owner", "admin", "manager", "designer", "supervisor", "worker", "accounts", "procurement")
TOP = ("owner", "admin")
TODAY = str(date.today())


class Team:
    def __init__(self, make_user):
        self.who = {r: make_user(r) for r in ROLES}
        self.second_owner = make_user("owner")

    def __getattr__(self, role):
        return self.who[role]

    def id(self, role):
        return str(self.who[role].user.id)

    def step(self, path, by, may=(), method="post", status=200, **kw):
        """``by`` does it, ``may`` could have as well, and everybody else is refused."""
        for role in ROLES:
            if role != by and role not in may:
                r = getattr(self.who[role], method)(path, **kw)
                assert r.status_code in (403, 404), f"{role} got {r.status_code} for {path}: {r.text[:300]}"
        return ok(getattr(self.who[by], method)(path, **kw), status)


@pytest.fixture
def team(make_user):
    return Team(make_user)


def waits(api, record) -> bool:
    return any(i["id"] == record for i in ok(api.get("/approvals")))


def told(api, kind) -> bool:
    return any(n["kind"] == kind for n in ok(api.get("/notifications?limit=100"))["items"])


def test_from_the_first_call_to_after_sales_service(app, team):
    t = team
    # ---- the first call, and the visit
    c = t.step("/clients", by="manager", may=TOP, status=201, json={"name": "Workflow client", "phone": "+91 00000 77777"})
    e = t.step("/enquiries", by="manager", may=TOP, status=201, json={
        "client_id": c["id"], "requirements": "Kitchen", "site_address": "Plot 1, Test City"})
    eid = e["id"]
    v = t.step("/site-visits", by="manager", may=TOP, status=201, json={
        "enquiry_id": eid, "assigned_user_id": t.id("supervisor"), "scheduled_at": f"{TODAY}T05:00:00Z"})
    visit = f"/site-visits/{v['id']}"
    t.step(f"{visit}/start", by="supervisor", json={})
    t.step(f"{visit}/client-decision", by="supervisor", json={"decision": "accepted"})
    room = t.step(f"{visit}/measurements", by="supervisor", status=201, json={
        "room_name": "Kitchen", "room_type": "kitchen", "length_ft": 12, "width_ft": 10})["measurements"][0]
    ok(t.supervisor.post(f"{visit}/photos", files={"file": ("a.png", _png(), "image/png")},
                         data={"measurement_id": room["measurement_id"] if "measurement_id" in room else room["id"]}), 201)
    t.step(f"{visit}/submit", by="supervisor", json={"summary": "Measured"})
    assert waits(t.owner, v["id"]) and waits(t.admin, v["id"]) and waits(t.second_owner, v["id"])
    t.step(f"{visit}/approve", by="admin", may=("owner",))
    assert not waits(t.owner, v["id"]) and told(t.supervisor, "site_visit.approved")

    # ---- the quotation, and the invoices that come with it
    tax, _ = setup_tax_and_terms(t.owner)
    split = [{"label": "Advance", "percent": 20}, {"label": "Handover", "percent": 80}]
    q = t.step(f"/enquiries/{eid}/quotation", by="manager", may=(*TOP, "accounts"), status=201, json={
        "billing": {"gst": True, "tax_rate_id": tax, "milestones": split}})
    pid, version = q["project_id"], f"/quotation-versions/{q['id']}"
    lines = [{k: ln[k] for k in ("group_name", "description", "dimensions", "unit", "quantity")} | {"rate": 1000, "tax_rate_id": tax}
             for ln in q["snapshot"]["lines"]]
    t.step(f"{version}/lines", by="manager", may=(*TOP, "accounts"), method="put", json={"lines": lines})
    drafts = ok(t.accounts.get(f"{version}/invoices"))
    assert [d["total"] for d in drafts] == ["28320.00", "113280.00"]  # 120 sq ft at 1,000 with 18% GST, split 20/80
    t.step(f"{version}/submit-review", by="manager", may=(*TOP, "accounts"))
    t.step(f"{version}/issue", by="owner", may=("admin", "manager", "accounts"))
    client, csrf, _, _ = client_session(app, t.manager, pid)
    seen = next(x for x in ok(client.get("/api/v1/portal/quotations")) if x["id"] == q["id"])
    assert "photo" not in str(seen["snapshot"]).lower()
    assert t.accounts.post(f"/invoices/{drafts[0]['id']}/issue").status_code == 422  # the client has not approved yet

    def portal(path, body, status=200):
        return ok(client.post(f"/api/v1/portal{path}", headers={"x-csrf-token": csrf}, json=body), status)

    portal(f"/quotations/{q['id']}/respond", {"action": "APPROVE", "row_version": seen["row_version"], "confirm": True})
    assert ok(t.manager.get(f"/enquiries/{eid}"))["status"] == "won"

    # ---- the project and its people
    t.step(f"/enquiries/{eid}/convert", by="manager", may=TOP, status=201, json={"title": "Workflow kitchen"})
    project = f"/projects/{pid}"
    t.step(f"{project}/members", by="manager", may=TOP, status=201, json={"user_id": t.id("designer")})
    for role in ("supervisor", "worker"):
        ok(t.manager.post(f"{project}/members", json={"user_id": t.id(role)}), 201)
    for role in ROLES:  # everybody on it, accounts and procurement without being added by hand
        assert ok(t.who[role].get(project))["id"] == pid, role
    for to in ("mobilizing", "active"):
        t.step(f"{project}/transitions", by="manager", may=TOP, json={"to": to})

    # ---- the advance is sent, paid and checked by a second person
    advance = f"/invoices/{drafts[0]['id']}"
    sent = t.step(f"{advance}/issue", by="accounts", may=TOP)
    assert "PAID" not in text_of(t.accounts.get(f"{advance}/pdf"))
    pay = t.step(f"{project}/payments", by="accounts", may=TOP, status=201, json={
        "amount": sent["total"], "method": "upi", "reference": uuid.uuid4().hex, "paid_on": TODAY,
        "allocations": [{"invoice_id": sent["id"], "amount": sent["total"]}]})
    assert waits(t.owner, pay["id"]) and waits(t.second_owner, pay["id"]) and not waits(t.accounts, pay["id"])
    t.step(f"/payments/{pay['id']}/verify", by="admin", may=("owner",))
    assert not waits(t.second_owner, pay["id"])
    assert "PAID" in text_of(t.accounts.get(f"{advance}/pdf"))
    mine = ok(client.get("/api/v1/portal/invoices"))
    assert [(i["status"], i["balance"]) for i in mine["invoices"]] == [("paid", "0.00")]
    assert mine["summary"]["outstanding"] in ("0", "0.00")

    # ---- the work on site
    st = t.step(f"{project}/stages", by="manager", may=TOP, status=201, json={"name": "Carpentry", "weight": 1})
    task = t.step(f"{project}/tasks", by="manager", may=TOP, status=201, json={
        "stage_id": st["id"], "title": "Cabinets", "assignee_id": t.id("worker")})
    assert told(t.worker, "task.assigned")
    wu = t.step(f"/tasks/{task['id']}/updates", by="worker", may=(*TOP, "supervisor"), status=201, json={"status": "submitted"})
    t.step(f"/work-updates/{wu['id']}/verify", by="supervisor", may=(*TOP, "manager"))
    t.step(f"{project}/progress/publish", by="manager", may=TOP)
    assert ok(client.get("/api/v1/portal/project"))["project"]["progress"] in (100, "100.00", 100.0, "100")
    ok(t.worker.post(f"{project}/attendance/check-in", json={"idempotency_key": uuid.uuid4().hex, "permission": "denied"}))
    odd = next(i for i in ok(t.manager.get("/approvals")) if i["kind"] == "attendance_exception" and i["project_id"] == pid)
    t.step(f"/attendance-exceptions/{odd['id']}/review", by="supervisor", may=(*TOP, "manager"),
           json={"decision": "approved", "note": "Seen on site"})
    report = t.step(f"{project}/daily-reports", by="supervisor", may=(*TOP, "manager"), status=201, json={
        "report_date": TODAY, "summary": "Cabinets done", "tomorrow_plan": "Clean"})
    t.step(f"/daily-reports/{report['id']}/review", by="manager", may=TOP, json={"decision": "approved"})

    # ---- materials: asked for on site, approved by the owner or admin, ordered by procurement
    mr = t.step(f"{project}/material-requests", by="supervisor", may=(*TOP, "manager", "worker"), status=201, json={
        "reason": "Shutters", "lines": [{"description": "Hinges", "quantity": 10, "unit": "nos"}]})
    assert waits(t.owner, mr["id"]) and waits(t.admin, mr["id"]) and not waits(t.manager, mr["id"])
    t.step(f"/material-requests/{mr['id']}/decision", by="owner", may=("admin",), json={"decision": "approve", "need_verified": True})
    assert told(t.supervisor, "material_request.approved") and told(t.procurement, "material_request.to_order")
    vendor = t.step("/vendors", by="procurement", may=TOP, status=201, json={"name": f"Vendor {uuid.uuid4().hex[:6]}"})
    item = ok(t.procurement.post("/materials", json={"name": f"Hinge {uuid.uuid4().hex[:6]}", "unit": "nos"}), 201)
    po = t.step(f"{project}/purchase-orders", by="procurement", may=TOP, status=201, json={
        "vendor_id": vendor["id"], "request_id": mr["id"], "lines": [
            {"material_id": item["id"], "quantity": 10, "unit": "nos", "rate": 50}]})
    order = f"/purchase-orders/{po['id']}"
    t.step(f"{order}/action", by="admin", may=("owner",), json={"action": "approve"})
    ok(t.procurement.post(f"{order}/action", json={"action": "order"}))
    ok(t.supervisor.post(f"{order}/deliveries", json={"received_on": TODAY, "lines": [
        {"po_line_id": po["lines"][0]["id"], "received": 10, "damaged": 0}]}), 201)

    # ---- a bill: site, project manager, accounts, owner or admin, and then it is paid
    bill = t.step(f"{project}/bills", by="supervisor", may=(*TOP, "manager", "worker", "procurement"), status=201, json={
        "vendor_id": vendor["id"], "vendor_name": vendor["name"], "bill_number": uuid.uuid4().hex[:8], "bill_date": TODAY,
        "amount": 500, "category": "material"})
    b = f"/bills/{bill['id']}"
    ok(t.supervisor.post(f"{b}/original", files={"file": ("b.jpg", _jpeg(), "image/jpeg")}))
    ok(t.supervisor.post(f"{b}/submit"))
    t.step(f"{b}/verify", by="manager", may=TOP)
    t.step(f"{b}/review", by="accounts", may=TOP)
    t.step(f"{b}/approve", by="admin", may=("owner",))
    t.step(f"{project}/vendor-payments", by="accounts", may=TOP, status=201, json={
        "bill_id": bill["id"], "amount": 500, "method": "upi", "paid_on": TODAY})

    # ---- the last invoice, the handover and after-sales service
    rest = t.step(f"/invoices/{drafts[1]['id']}/issue", by="accounts", may=TOP)
    last = ok(t.accounts.post(f"{project}/payments", json={
        "amount": rest["total"], "method": "upi", "reference": uuid.uuid4().hex, "paid_on": TODAY,
        "allocations": [{"invoice_id": rest["id"], "amount": rest["total"]}]}), 201)
    ok(t.second_owner.post(f"/payments/{last['id']}/verify"))
    t.step(f"{project}/transitions", by="manager", may=TOP, json={"to": "quality_inspection"})
    for x in ok(t.manager.get(f"{project}/handover"))["items"]:
        if x["key"] == "reconciliation":
            ok(t.owner.post(f"/handover-items/{x['id']}/waive", json={"reason": "Everything is paid"}))
        elif x["key"] != "client_acceptance":
            ok(t.manager.post(f"/handover-items/{x['id']}/update", json={"done": True}))
    t.step(f"{project}/warranty", by="manager", may=TOP, status=201, json={
        "title": "Kitchen", "start_date": TODAY, "end_date": str(date.today() + timedelta(days=365))})
    ok(t.manager.post(f"{project}/transitions", json={"to": "handover_ready"}))
    portal("/handover/accept", {"confirm": True})
    t.step(f"{project}/handover/finalize", by="owner", may=("admin",))
    ticket = portal("/tickets", {"title": "Drawer sticks"}, 201)
    assert told(t.manager, "service.ticket_raised")
    t.step(f"/service-tickets/{ticket['id']}/transition", by="manager", may=TOP, json={"to": "assigned", "assignee_id": t.id("worker")})

    # ---- afterwards: nothing left behind for anybody, and the money adds up
    for api in (*t.who.values(), t.second_owner):
        left = [i for i in ok(api.get("/pending"))["items"] if i.get("project_id") == pid]
        assert [i["id"] for i in left] == ([ticket["id"]] if api is t.worker else []), left
    assert ok(t.owner.get(project))["status"] == "handed_over"
    money = ok(client.get("/api/v1/portal/invoices"))
    assert all(i["status"] == "paid" for i in money["invoices"]) and len(money["invoices"]) == 2
