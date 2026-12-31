"""The quotation comes between the approved site visit and the win: the client's approval of it wins the lead."""

from tests.conftest import ok
from tests.test_quote_to_cash import client_session, setup_tax_and_terms


def quote(owner, eid, rate=100):
    """Prepares and sends the lead's quotation. Returns the version."""
    v = ok(owner.post(f"/enquiries/{eid}/quotation"), 201)
    tax_id, _ = setup_tax_and_terms(owner)
    lines = [{k: ln[k] for k in ("group_name", "description", "dimensions", "unit", "quantity")}
             | {"rate": rate, "tax_rate_id": tax_id} for ln in v["snapshot"]["lines"]]
    ok(owner.put(f"/quotation-versions/{v['id']}/lines", json={"lines": lines}))
    ok(owner.post(f"/quotation-versions/{v['id']}/submit-review"))
    return ok(owner.post(f"/quotation-versions/{v['id']}/issue"))


def respond(c, csrf, vid, **body):
    q = next(x for x in ok(c.get("/api/v1/portal/quotations")) if x["id"] == vid)
    return c.post(f"/api/v1/portal/quotations/{vid}/respond", headers={"x-csrf-token": csrf},
                  json={"row_version": q["row_version"], **body})


def win(app, owner, eid):
    """The client approves the lead's quotation through their private link."""
    v = quote(owner, eid)
    c, csrf, _, _ = client_session(app, owner, v["project_id"])
    ok(respond(c, csrf, v["id"], action="APPROVE", confirm=True))
    return v


def _lead(make_user):
    from tests.test_enquiry_flow import _visited

    owner, manager, visitor, accounts = (make_user(r) for r in ("owner", "manager", "supervisor", "accounts"))
    e, _, _ = _visited(manager, visitor, owner)
    return owner, manager, accounts, e["id"]


def _status(api, eid):
    return ok(api.get(f"/enquiries/{eid}"))["status"]


def test_an_approved_visit_leads_to_the_quotation(make_user):
    owner, manager, accounts, eid = _lead(make_user)
    for who in (owner, accounts, manager):  # each of them prepares quotations
        note = next(n for n in ok(who.get("/notifications"))["items"] if n["kind"] == "quotation.to_prepare")
        assert note["link"] == f"/quotation-leads/{eid}"
        todo = ok(who.get("/pending"))
        assert [i["kind"] for i in todo["items"] if i["id"] == eid] == ["quotation_lead"] and todo["menu"]["quotations"]
        assert eid in [x["enquiry_id"] for x in ok(who.get("/quotations"))["leads"]]
    visitor = make_user("supervisor")
    assert visitor.get("/quotations").status_code == 403
    assert visitor.post(f"/enquiries/{eid}/quotation").status_code == 403

    v = ok(accounts.post(f"/enquiries/{eid}/quotation"), 201)
    line = v["snapshot"]["lines"][0]
    assert (line["group_name"], line["dimensions"], float(line["quantity"])) == ("Living room", "12' 6\" x 10'", 125)
    assert "Some lines have no price yet" in v["snapshot"]["warnings"]
    assert _status(owner, eid) == "quotation_draft"
    assert accounts.post(f"/enquiries/{eid}/quotation").status_code == 422  # one press is enough
    seen = ok(accounts.get("/quotations"))
    assert eid not in [x["enquiry_id"] for x in seen["leads"]]
    row = next(x for x in seen["quotations"] if x["id"] == v["id"])
    assert (row["project_status"], row["enquiry_id"], row["project_code"]) == ("quoting", eid, row["number"])


def test_the_clients_approval_wins_the_lead_and_the_project_starts(app, make_user):
    owner, manager, _, eid = _lead(make_user)
    url = f"/enquiries/{eid}"
    r = manager.post(f"{url}/transition", json={"to": "won"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "stage_set_by_quotation"
    v = quote(owner, eid)
    pid = v["project_id"]
    assert _status(owner, eid) == "quotation_sent" and "enquiry.quotation_sent" in _kinds(manager)
    # It is not a project yet: not in the lists or the project count, and it can't be moved on by hand.
    assert pid not in [x["id"] for x in ok(owner.get("/projects?limit=200"))["items"]]
    assert pid not in [x["id"] for x in ok(owner.get("/dashboard"))["projects"]]
    assert owner.post(f"/projects/{pid}/transitions", json={"to": "planned"}).status_code == 422
    assert owner.post(f"{url}/convert", json={"title": "Too early"}).status_code == 409

    c, csrf, _, _ = client_session(app, owner, pid)
    ok(respond(c, csrf, v["id"], action="REQUEST_CORRECTION", requested_discount_percent=10))
    assert _status(owner, eid) == "quotation_sent"
    rev = ok(owner.post(f"/quotation-versions/{v['id']}/revise", json={"discount_percent": 10}), 201)
    assert _status(owner, eid) == "quotation_draft"
    ok(owner.post(f"/quotation-versions/{rev['id']}/submit-review"))
    ok(owner.post(f"/quotation-versions/{rev['id']}/issue"))
    assert _status(owner, eid) == "quotation_sent"
    ok(respond(c, csrf, rev["id"], action="APPROVE", confirm=True))
    assert _status(owner, eid) == "won"
    won = next(n for n in ok(owner.get("/notifications"))["items"] if n["kind"] == "enquiry.won")
    assert won["link"] == url and "approved by the client" in won["body"]
    assert [i["kind"] for i in ok(owner.get("/pending"))["items"] if i["id"] == eid] == ["enquiry"]

    out = ok(manager.post(f"{url}/convert", json={"title": "Sample flat"}), 201)
    assert out["project_id"] == pid
    pr = ok(owner.get(f"/projects/{pid}"))
    assert (pr["status"], pr["title"], pr["code"]) == ("planned", "Sample flat", out["code"])
    assert float(pr["contract_value"]) == 125 * 100 * 0.9 * 1.18 and pr["accepted_quotation_version_id"] == rev["id"]
    assert pid in [x["id"] for x in ok(owner.get("/projects?limit=200"))["items"]]
    assert len(ok(owner.get(f"/projects/{pid}/rooms"))) == 1  # carried over once
    assert ok(c.get("/api/v1/portal/project"))["project"]["title"] == "Sample flat"  # the same link keeps working


def test_a_withdrawn_quotation_puts_the_lead_back_in_preparation(make_user):
    owner, _, _, eid = _lead(make_user)
    v = quote(owner, eid)
    ok(owner.post(f"/quotation-versions/{v['id']}/withdraw", json={"reason": "Wrong rates"}))
    assert _status(owner, eid) == "quotation_draft"


def test_a_lost_lead_takes_its_quotation_back(app, make_user):
    owner, manager, _, eid = _lead(make_user)
    v = quote(owner, eid)
    c, csrf, _, _ = client_session(app, owner, v["project_id"])
    ok(manager.post(f"/enquiries/{eid}/transition", json={"to": "lost", "reason": "Chose another firm"}))
    assert c.get("/api/v1/portal/quotations").status_code == 401
    assert ok(owner.get(f"/quotation-versions/{v['id']}"))["status"] == "withdrawn"
    assert ok(owner.get(f"/projects/{v['project_id']}"))["status"] == "cancelled"
    ok(manager.post(f"/enquiries/{eid}/transition", json={"to": "contacted"}))  # and it can be taken up again


def _kinds(api):
    return [n["kind"] for n in ok(api.get("/notifications?limit=100"))["items"]]


def test_every_enquiry_is_in_quotations_with_its_details(make_user, app):
    from tests.test_enquiry_flow import _visited

    owner, manager, visitor, accounts, designer = (make_user(r) for r in ("owner", "manager", "supervisor", "accounts", "designer"))
    c = ok(manager.post("/clients", json={"name": "Fresh lead", "phone": "+91 00000 11111"}), 201)
    e = ok(manager.post("/enquiries", json={"client_id": c["id"], "requirements": "2BHK", "budget_max": 900000}), 201)
    lead = next(x for x in ok(accounts.get("/quotations"))["leads"] if x["enquiry_id"] == e["id"])
    assert (lead["status"], lead["ready"], lead["rooms"]) == ("new", False, 0)
    d = ok(accounts.get(f"/enquiries/{e['id']}/quotation-details"))
    assert (d["client"]["phone"], d["requirements"], d["visit"], d["ready"]) == ("+91 00000 11111", "2BHK", None, False)
    for who in (visitor, designer):
        assert who.get(f"/enquiries/{e['id']}/quotation-details").status_code == 403
    assert not [i for i in ok(owner.get("/pending"))["items"] if i["id"] == e["id"] and i["kind"] == "quotation_lead"]

    seen, _, _ = _visited(manager, visitor, owner)
    d = ok(accounts.get(f"/enquiries/{seen['id']}/quotation-details"))
    assert d["ready"] and d["visit"]["measurements"][0]["room_name"] == "Living room" and d["visit"]["photos"]
    assert accounts.get(d["visit"]["photos"][0]["url"].removeprefix("/api/v1")).status_code == 200


def test_a_draft_keeps_up_with_the_enquiry(make_user):
    owner, manager, accounts, eid = _lead(make_user)
    v = ok(owner.post(f"/enquiries/{eid}/quotation"), 201)
    cid = ok(manager.get(f"/enquiries/{eid}"))["client_id"]
    ok(owner.patch(f"/quotation-versions/{v['id']}", json={"buyer": v["buyer"] | {"email": "own@example.com"}}))
    ok(manager.patch(f"/clients/{cid}", json={"name": "New name", "phone": "+91 00000 22222", "email": "c@example.com"}))
    ok(manager.put(f"/enquiries/{eid}/site-location", json={"address": "Plot 99"}))
    now = ok(owner.get(f"/quotation-versions/{v['id']}"))
    assert (now["buyer"]["name"], now["buyer"]["phone"], now["buyer"]["email"]) == ("New name", "+91 00000 22222", "own@example.com")
    assert now["site_label"] == "New name · Plot 99"

    tax_id, _ = setup_tax_and_terms(owner)
    lines = [{"group_name": "Living room", "description": d, "unit": "sq_ft", "quantity": 125, "rate": r, "tax_rate_id": tax_id}
             for d, r in (("False ceiling", 90), ("Painting", 30))]
    ok(owner.put(f"/quotation-versions/{v['id']}/lines", json={"lines": lines}))
    ok(owner.post(f"/quotation-versions/{v['id']}/submit-review"))
    sent = ok(owner.post(f"/quotation-versions/{v['id']}/issue"))
    ok(manager.patch(f"/clients/{cid}", json={"name": "Later name"}))
    assert ok(owner.get(f"/quotation-versions/{sent['id']}"))["buyer"]["name"] == "New name"  # as the client saw it
