"""Screens that look across projects: each role sees its own part, with the figures adding up."""

import uuid
from datetime import date, timedelta
from decimal import Decimal

from tests.conftest import ok
from tests.test_quote_to_cash import client_session, issue_package_quote, setup_tax_and_terms


def test_money_totals_follow_an_invoice_and_its_payment(app, make_user, project):
    owner, accounts, manager = make_user("owner"), make_user("accounts"), make_user("manager")
    pr = project(owner, accounts, manager)
    vid = issue_package_quote(owner, pr.id, *setup_tax_and_terms(owner))
    c, csrf, _, _ = client_session(app, owner, pr.id)
    q = ok(c.get("/api/v1/portal/quotations"))[0]
    ok(c.post(f"/api/v1/portal/quotations/{vid}/respond", headers={"x-csrf-token": csrf},
              json={"action": "APPROVE", "row_version": q["row_version"], "confirm": True}))
    before = ok(accounts.get("/finance/overview"))
    today = date.today()
    inv = ok(accounts.post(f"/projects/{pr.id}/invoices", json={"kind": "advance", "label": "Advance", "percent": 10,
             "invoice_date": str(today), "due_date": str(today + timedelta(days=7))}), 201)
    ok(accounts.post(f"/invoices/{inv['id']}/issue"))
    pay = ok(accounts.post(f"/projects/{pr.id}/payments", json={"amount": 5000, "method": "upi", "paid_on": str(today),
             "reference": uuid.uuid4().hex, "allocations": [{"invoice_id": inv["id"], "amount": 5000}]}), 201)
    ok(owner.post(f"/payments/{pay['id']}/verify"))
    after = ok(accounts.get("/finance/overview"))
    grown = {k: Decimal(str(after[k])) - Decimal(str(before[k])) for k in ("invoiced", "received", "outstanding")}
    assert grown == {"invoiced": Decimal("118000"), "received": Decimal("5000"), "outstanding": Decimal("113000")}
    row = next(i for i in ok(accounts.get("/invoices"))["items"] if i["id"] == inv["id"])
    assert row["project_title"] == pr.title
    # The project manager sees what a project is worth and what came in, but not costs and margins.
    summary = ok(manager.get(f"/projects/{pr.id}/finance-summary"))
    assert summary["contract_value"] == "1180000.00" and "projected_margin" not in summary
    assert "payments" not in ok(manager.get("/me"))["modules"]
    supervisor = make_user("supervisor")
    assert supervisor.get("/finance/overview").status_code == 403
    assert "finance" not in ok(supervisor.get("/dashboard"))
    assert next(x for x in ok(owner.get("/overview/reports"))["projects"] if x["id"] == str(pr.id))["contract_value"] == "1180000.00"


def test_site_staff_open_their_own_bills_and_requests(make_user, project):
    owner, supervisor, worker, accounts = (make_user(r) for r in ("owner", "supervisor", "worker", "accounts"))
    pr = project(owner, supervisor, worker, accounts)
    bill = ok(worker.post(f"/projects/{pr.id}/bills", json={"vendor_name": "Sample Vendor", "amount": 100}), 201)
    ok(supervisor.post(f"/projects/{pr.id}/bills", json={"vendor_name": "Other Vendor", "amount": 200}), 201)
    assert [b["id"] for b in ok(worker.get("/bills"))["items"]] == [bill["id"]]
    mine = ok(owner.get("/bills"))["items"]
    assert next(b for b in mine if b["id"] == bill["id"])["submitter_name"] == worker.user.display_name
    assert worker.get("/material-requests").status_code == 200
    # The last say on a bill is the owner's.
    assert "bills.approve" not in ok(accounts.get("/me"))["permissions"]


def test_attendance_register_and_activity(make_user, project):
    owner, worker, other = make_user("owner"), make_user("worker"), make_user("worker")
    pr = project(owner, worker)
    ok(worker.post(f"/projects/{pr.id}/attendance/check-in", json={"idempotency_key": uuid.uuid4().hex, "permission": "denied"}))
    row = ok(owner.get(f"/attendance/register?day={date.today()}"))["items"][0]
    assert (row["user_name"], row["project_code"], row["exception"]["status"]) == (worker.user.display_name, pr.code, "open")
    assert len(ok(worker.get("/attendance/register"))["items"]) == 1
    assert ok(other.get("/attendance/register"))["items"] == []
    seen = ok(worker.get("/dashboard"))["activity"]
    assert seen and {a["actor_name"] for a in seen} == {worker.user.display_name}


def test_progress_in_lists_equals_the_projects_own(make_user, project):
    owner, worker = make_user("owner"), make_user("worker")
    pr = project(owner, worker)
    for name, weight, n in (("Carpentry", 3, 2), ("Painting", 1, 1), ("Empty", 5, 0)):
        st = ok(owner.post(f"/projects/{pr.id}/stages", json={"name": name, "weight": weight}), 201)
        for i in range(n):
            t = ok(owner.post(f"/projects/{pr.id}/tasks", json={"stage_id": st["id"], "title": f"{name} {i}",
                                                                "assignee_id": str(worker.user.id)}), 201)
        if n == 2:
            wu = ok(worker.post(f"/tasks/{t['id']}/updates", json={"status": "submitted", "note": "Done"}), 201)
            ok(owner.post(f"/work-updates/{wu['id']}/verify"))
    listed = next(x for x in ok(owner.get("/projects"))["items"] if x["id"] == str(pr.id))["verified_progress"]
    assert listed == ok(owner.get(f"/projects/{pr.id}/progress"))["verified_progress"] == "37.50"


def test_reports_download_as_pdf(make_user, project):
    owner = make_user("owner")
    project(owner)
    for key in ("project_status", "collections"):
        r = owner.get(f"/reports/{key}?format=pdf")
        assert r.status_code == 200 and r.content.startswith(b"%PDF")


def test_accounts_and_procurement_are_put_on_every_running_project(make_user):
    owner, buyer = make_user("owner"), make_user("procurement")

    def new_project(name: str) -> str:
        cid = ok(owner.post("/clients", json={"name": f"{name} client"}), 201)["id"]
        return ok(owner.post("/projects", json={"title": name, "client_id": cid}), 201)["id"]

    first = new_project("First")
    assert buyer.get(f"/projects/{first}").status_code == 200
    late = make_user()
    assert late.get(f"/projects/{first}").status_code in (403, 404)
    ok(owner.put(f"/users/{late.user.id}/roles", json={"role_keys": ["accounts"]}))
    ok(late.login(late.user.email))
    assert late.get(f"/projects/{first}").status_code == 200
    # Somebody who was taken off a project is not put back by a change of role.
    ok(owner.post(f"/projects/{first}/members/{late.user.id}/remove"))
    ok(owner.put(f"/users/{late.user.id}/roles", json={"role_keys": ["accounts", "procurement"]}))
    assert late.get(f"/projects/{first}").status_code == 404


def test_client_sees_stage_progress_only_as_far_as_it_was_published(app, make_user, project):
    owner, worker = make_user("owner"), make_user("worker")
    pr = project(owner, worker)
    st = ok(owner.post(f"/projects/{pr.id}/stages", json={"name": "Carpentry", "weight": 1}), 201)
    tasks = [ok(owner.post(f"/projects/{pr.id}/tasks", json={"stage_id": st["id"], "title": n, "assignee_id": str(worker.user.id)}),
                201) for n in ("Frame", "Shutters")]

    def finish(task) -> None:
        wu = ok(worker.post(f"/tasks/{task['id']}/updates", json={"status": "submitted"}), 201)
        ok(owner.post(f"/work-updates/{wu['id']}/verify"))

    client, *_ = client_session(app, owner, pr.id)

    def seen() -> int:
        return ok(client.get("/api/v1/portal/project"))["stages"][0]["completion"]

    finish(tasks[0])
    assert seen() == 0
    ok(owner.post(f"/projects/{pr.id}/progress/publish"))
    assert seen() == 50
    finish(tasks[1])
    assert seen() == 50


def test_work_of_a_cancelled_project_is_nobodys_to_do(make_user, project):
    owner, worker = make_user("owner"), make_user("worker")
    pr = project(owner, worker)
    st = ok(owner.post(f"/projects/{pr.id}/stages", json={"name": "Carpentry", "weight": 1}), 201)
    ok(owner.post(f"/projects/{pr.id}/tasks", json={"stage_id": st["id"], "title": "Frame", "assignee_id": str(worker.user.id)}), 201)
    assert [i["title"] for i in ok(worker.get("/pending"))["items"]] == ["Frame"]
    ok(owner.post(f"/projects/{pr.id}/transitions", json={"to": "cancelled", "reason": "Client moved away"}))
    assert ok(worker.get("/pending"))["items"] == []
    assert ok(worker.get("/dashboard"))["my"]["tasks_open"] == 0


def test_approvals_say_what_they_are_about(make_user, project):
    owner, worker = make_user("owner"), make_user("worker", name="Test Worker")
    pr = project(owner, worker)
    ok(worker.post(f"/projects/{pr.id}/material-requests", json={"reason": "Wardrobe", "lines": [
        {"description": "Plywood", "quantity": 4, "unit": "sheet"}, {"description": "Glue", "quantity": 1, "unit": "kg"}]}), 201)
    ok(worker.post(f"/projects/{pr.id}/attendance/check-in", json={"idempotency_key": uuid.uuid4().hex, "permission": "denied"}))
    titles = {i["kind"]: i["title"] for i in ok(owner.get("/approvals")) if i["project_id"] == str(pr.id)}
    assert titles.pop("material_request") in ("Plywood · 4 sheet + 1", "Glue · 1 kg + 1")
    assert titles == {"attendance_exception": "Test Worker"}
