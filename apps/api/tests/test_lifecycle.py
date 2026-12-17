"""Lifecycle gaps from the QA matrix: change orders (06), attendance retries (10), payment reversal (15),
permission grant and revoke for combined roles (20.8-1)."""

from datetime import date, timedelta

from tests.conftest import ok
from tests.test_quote_to_cash import client_session, issue_package_quote, setup_tax_and_terms


def _accepted_project(app, owner, *others, project):
    pr = project(owner, *others)
    tax_id, terms_id = setup_tax_and_terms(owner)
    vid = issue_package_quote(owner, pr.id, tax_id, terms_id)
    c, csrf, _, _ = client_session(app, owner, pr.id)
    q = ok(c.get("/api/v1/portal/quotations"))[0]
    ok(c.post(f"/api/v1/portal/quotations/{vid}/respond", headers={"x-csrf-token": csrf},
              json={"action": "APPROVE", "row_version": q["row_version"], "confirm": True}))
    return pr, tax_id, c, csrf


def test_change_order_needs_independent_owner_and_client_approval(app, make_user, project):
    owner, second_owner, manager = make_user("owner"), make_user("owner"), make_user("manager")
    pr, tax_id, c, csrf = _accepted_project(app, owner, second_owner, manager, project=project)
    before = ok(owner.get(f"/projects/{pr.id}"))

    co = ok(manager.post(f"/projects/{pr.id}/change-orders", json={"title": "Extra wardrobe", "kind": "addition"}), 201)
    assert co["status"] == "requested"
    body = {"title": "Extra wardrobe", "kind": "addition", "schedule_impact_days": 5,
            "lines": [{"description": "Wardrobe", "unit": "sq_ft", "quantity": 40, "rate": 1500, "cost_rate": 1000,
                       "tax_rate_id": tax_id}]}
    co = ok(owner.post(f"/change-orders/{co['id']}/estimate", json=body))
    assert co["status"] == "impact_estimated" and co["net_impact"] == "60000.00" and co["tax_impact"] == "10800.00"

    # The estimator cannot approve their own estimate, even as an owner.
    r = owner.post(f"/change-orders/{co['id']}/owner-decision", json={"decision": "approve"})
    assert r.status_code == 403 and r.json()["error"]["code"] == "self_approval_forbidden"
    # Applying before the client decides is an invalid transition.
    assert second_owner.post(f"/change-orders/{co['id']}/apply").status_code in (400, 409)
    ok(second_owner.post(f"/change-orders/{co['id']}/owner-decision", json={"decision": "approve"}))

    decisions = ok(c.get("/api/v1/portal/decisions"))
    d = next(x for x in decisions if x["kind"] == "change_order")
    assert set(d["allowed_actions"]) == {"approve", "decline"}
    ok(c.post(f"/api/v1/portal/decisions/{d['id']}/respond", headers={"x-csrf-token": csrf},
              json={"decision": "approve", "row_version": d["row_version"], "confirm": True}))

    applied = ok(second_owner.post(f"/change-orders/{co['id']}/apply"))
    assert applied["status"] == "applied"
    after = ok(owner.get(f"/projects/{pr.id}"))
    from decimal import Decimal
    assert Decimal(after["contract_value"]) == Decimal(before["contract_value"]) + Decimal("70800.00")
    target = date.fromisoformat(before["target_handover"])
    assert after["revised_handover"] == str(target + timedelta(days=5))
    # Applied change orders cannot be applied twice.
    assert second_owner.post(f"/change-orders/{co['id']}/apply").status_code in (400, 409)


def test_attendance_retry_is_deduplicated(app, make_user, project, db):
    worker, owner = make_user("worker"), make_user("owner")
    pr = project(owner, worker)
    tap = {"idempotency_key": "tap-0001-abcdef", "permission": "denied", "offline": True}
    first = ok(worker.post(f"/projects/{pr.id}/attendance/check-in", json=tap))
    again = ok(worker.post(f"/projects/{pr.id}/attendance/check-in", json=tap))
    assert first["event_id"] == again["event_id"]
    assert first["passed"] is False  # denied location routes to review, never silently accepted
    # A different tap while checked in is refused rather than opening a second session.
    r = worker.post(f"/projects/{pr.id}/attendance/check-in", json={**tap, "idempotency_key": "tap-0002-abcdef"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "already_checked_in"
    mine = ok(worker.get("/my/attendance"))
    assert len([s for s in mine["sessions"] if s["project_id"] == str(pr.id)]) == 1


def test_payment_reversal_needs_a_second_person(app, make_user, project):
    owner, accounts = make_user("owner"), make_user("accounts")
    pr, _, c, _ = _accepted_project(app, owner, accounts, project=project)
    today = date.today()
    inv = ok(accounts.post(f"/projects/{pr.id}/invoices", json={
        "kind": "advance", "label": "Advance", "percent": 10, "invoice_date": str(today),
        "due_date": str(today + timedelta(days=7))}), 201)
    inv = ok(accounts.post(f"/invoices/{inv['id']}/issue"))
    pay = ok(accounts.post(f"/projects/{pr.id}/payments", json={
        "amount": 5000, "method": "cash", "paid_on": str(today), "reference": "CASH-REV-1",
        "allocations": [{"invoice_id": inv["id"], "amount": 5000}]}), 201)
    ok(owner.post(f"/payments/{pay['id']}/verify"))
    assert ok(accounts.get(f"/invoices/{inv['id']}"))["paid"] == "5000.00"

    ok(owner.post(f"/payments/{pay['id']}/request-reversal", json={"reason": "Cheque bounced (test)"}))
    r = owner.post(f"/payments/{pay['id']}/decide-reversal", json={"approve": True})
    assert r.status_code == 403  # requester cannot approve their own reversal
    done = ok(accounts.post(f"/payments/{pay['id']}/decide-reversal", json={"approve": True}))
    assert done["status"] == "reversed"
    assert ok(accounts.get(f"/invoices/{inv['id']}"))["paid"] == "0.00"
    # The client no longer sees the reversed payment as received.
    assert ok(c.get("/api/v1/portal/invoices"))["summary"]["verified_paid"] == "0.00"


def test_granted_permission_appears_and_revoked_permission_is_denied(app, make_user, project):
    owner, manager = make_user("owner"), make_user("manager")
    pr = project(owner, manager)
    url = f"/projects/{pr.id}/invoices"
    if manager.get(url).status_code == 200:
        # Managers may already see invoices in this preset; use a stricter permission instead.
        url, perm = "/audit-events", "audit.view"
    else:
        perm = "finance.view"
    assert manager.get(url).status_code in (403, 404)
    o = ok(owner.post(f"/users/{manager.user.id}/overrides", json={"permission": perm, "effect": "grant",
                                                                   "reason": "Covering finance (test)"}), 201)
    me = ok(manager.get("/me"))
    assert perm in me["permissions"]  # the module appears after the permission refresh
    assert manager.get(url).status_code == 200
    ok(owner.post(f"/users/{manager.user.id}/overrides/{o['id']}/revoke"))
    assert manager.get(url).status_code in (403, 404)
    assert perm not in ok(manager.get("/me"))["permissions"]
