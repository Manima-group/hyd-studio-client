"""End-to-end commercial flow: quotation -> client approval (no reject) -> invoice -> offline payment -> receipt."""

from datetime import date, timedelta

from fastapi.testclient import TestClient

from tests.conftest import ok


def setup_tax_and_terms(owner):
    tax = ok(owner.post("/tax-rates", json={"name": "GST 18% (test)", "tax_type": "GST", "rate": 18,
                                           "components": [{"name": "CGST", "rate": 9}, {"name": "SGST", "rate": 9}]}),
             201)
    ok(owner.post(f"/tax-rates/{tax['id']}/approve"))
    terms = ok(owner.post("/terms-templates", json={"name": "Test terms", "body": "Synthetic terms."}), 201)
    ok(owner.post(f"/terms-templates/{terms['id']}/approve"))
    return tax["id"], terms["id"]


def issue_package_quote(owner, pid, tax_id, terms_id):
    v = ok(owner.post(f"/projects/{pid}/quotations", json={"title": "Interior works", "terms_template_id": terms_id}),
           201)
    vid = v["id"]
    ok(owner.post(f"/quotation-versions/{vid}/package",
                  json={"area": 2000, "rate": 500, "description": "Full interior package", "tax_rate_id": tax_id}))
    ok(owner.put(f"/quotation-versions/{vid}/milestones", json={"milestones": [
        {"label": "Advance", "percent": 30}, {"label": "Carpentry", "percent": 40}, {"label": "Handover", "percent": 30}]}))
    ok(owner.post(f"/quotation-versions/{vid}/submit-review"))
    issued = ok(owner.post(f"/quotation-versions/{vid}/issue"))
    assert issued["status"] == "issued"
    assert issued["snapshot"]["totals"]["net"] == "1000000.00"
    assert issued["snapshot"]["totals"]["total"] == "1180000.00"
    return vid


def client_session(app, owner, pid):
    grant = ok(owner.post(f"/projects/{pid}/access-grants", json={"label": "Client (test)"}), 201)
    token = grant["access_url"].rsplit("/", 1)[1]
    c = TestClient(app)
    r = c.post("/api/v1/portal/verify", json={"token": token, "code": grant["code"]})
    csrf = ok(r)["csrf_token"]
    return c, csrf, grant, token


def test_quote_approval_invoice_and_verified_payment(app, make_user, project):
    owner, accounts = make_user("owner"), make_user("accounts")
    pr = project(owner, accounts)
    tax_id, terms_id = setup_tax_and_terms(owner)
    vid = issue_package_quote(owner, pr.id, tax_id, terms_id)

    # issued PDF is stored and downloadable with integrity check
    r = owner.get(f"/quotation-versions/{vid}/pdf")
    assert r.status_code == 200 and r.content.startswith(b"%PDF")

    c, csrf, _, _ = client_session(app, owner, pr.id)
    quotes = ok(c.get("/api/v1/portal/quotations"))
    assert quotes[0]["allowed_actions"] == ["APPROVE", "REQUEST_CORRECTION", "REQUEST_NEW_QUOTATION"]
    # There is no reject action: any other value is refused by validation.
    bad = c.post(f"/api/v1/portal/quotations/{vid}/respond", headers={"x-csrf-token": csrf},
                 json={"action": "REJECT", "row_version": quotes[0]["row_version"]})
    assert bad.status_code == 422
    # Missing CSRF header is refused.
    assert c.post(f"/api/v1/portal/quotations/{vid}/respond",
                  json={"action": "APPROVE", "row_version": quotes[0]["row_version"], "confirm": True}).status_code == 403
    approved = ok(c.post(f"/api/v1/portal/quotations/{vid}/respond", headers={"x-csrf-token": csrf,
                                                                             "idempotency-key": "approve-1"},
                         json={"action": "APPROVE", "row_version": quotes[0]["row_version"], "confirm": True}))
    assert approved["status"] == "accepted" and approved["response"]["action"] == "APPROVE"
    # Idempotent retry returns the same outcome instead of a duplicate.
    again = c.post(f"/api/v1/portal/quotations/{vid}/respond", headers={"x-csrf-token": csrf,
                                                                       "idempotency-key": "approve-1"},
                   json={"action": "APPROVE", "row_version": quotes[0]["row_version"], "confirm": True})
    assert again.status_code == 200
    proj = ok(owner.get(f"/projects/{pr.id}"))
    assert proj["contract_value"] == "1180000.00"

    today = date.today()
    inv = ok(accounts.post(f"/projects/{pr.id}/invoices", json={
        "kind": "advance", "label": "Advance 30%", "percent": 30, "invoice_date": str(today),
        "due_date": str(today + timedelta(days=7))}), 201)
    inv = ok(accounts.post(f"/invoices/{inv['id']}/issue", headers={"idempotency-key": "inv-1"}))
    assert inv["total"] == "354000.00" and inv["number"]

    pay = ok(accounts.post(f"/projects/{pr.id}/payments", json={
        "amount": 1000, "method": "upi", "reference": "UPI-TEST-0001", "paid_on": str(today),
        "allocations": [{"invoice_id": inv["id"], "amount": 1000}]}), 201)
    assert pay["status"] == "pending"
    # pending payments do not reduce the balance
    assert ok(accounts.get(f"/invoices/{inv['id']}"))["balance"] == "354000.00"
    # the recorder cannot verify their own payment
    r = accounts.post(f"/payments/{pay['id']}/verify")
    assert r.status_code == 403 and r.json()["error"]["code"] == "self_approval_forbidden"
    ok(owner.post(f"/payments/{pay['id']}/verify"))
    assert ok(accounts.get(f"/invoices/{inv['id']}"))["balance"] == "353000.00"

    portal = ok(c.get("/api/v1/portal/invoices"))
    assert portal["summary"]["verified_paid"] == "1000.00"
    assert portal["summary"]["outstanding"] == "353000.00"
    receipt = portal["payments"][0]["receipt"]
    pdf = c.get(f"/api/v1/portal/receipts/{receipt['id']}/pdf")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")

    # over-invoicing is blocked (30% already invoiced + 80% > 100%)
    r = accounts.post(f"/projects/{pr.id}/invoices", json={
        "kind": "progress", "label": "Too much", "percent": 80, "invoice_date": str(today),
        "due_date": str(today + timedelta(days=7))})
    if r.status_code == 201:
        r = accounts.post(f"/invoices/{r.json()['id']}/issue")
    assert r.status_code == 422 and r.json()["error"]["code"] == "over_invoicing"


def test_client_requests_correction_and_staff_revises(app, make_user, project):
    owner = make_user("owner")
    pr = project(owner)
    tax_id, terms_id = setup_tax_and_terms(owner)
    vid = issue_package_quote(owner, pr.id, tax_id, terms_id)
    c, csrf, _, _ = client_session(app, owner, pr.id)
    q = ok(c.get("/api/v1/portal/quotations"))[0]
    r = c.post(f"/api/v1/portal/quotations/{vid}/respond", headers={"x-csrf-token": csrf},
               json={"action": "REQUEST_CORRECTION", "row_version": q["row_version"]})
    assert r.status_code == 422  # a note is required
    out = ok(c.post(f"/api/v1/portal/quotations/{vid}/respond", headers={"x-csrf-token": csrf},
                    json={"action": "REQUEST_CORRECTION", "row_version": q["row_version"],
                          "note": "Please change the wardrobe finish"}))
    assert out["status"] == "correction_requested" and out["allowed_actions"] == []
    inbox = ok(owner.get("/quotation-requests"))
    assert any(i["version_id"] == vid for i in inbox)
    rev = ok(owner.post(f"/quotation-versions/{vid}/revise"), 201)
    assert rev["revision"] == 2 and rev["status"] == "draft"
    # The client still sees the earlier revision and its response history.
    history = ok(c.get("/api/v1/portal/quotations"))
    assert history[0]["response"]["action"] == "REQUEST_CORRECTION"
