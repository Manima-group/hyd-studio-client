"""A client asks for a discount, the owner sees it, and the revised quotation shows the original price and the discount."""

from tests.conftest import ok
from tests.test_quote_to_cash import client_session, issue_package_quote, setup_tax_and_terms


def respond(c, csrf, vid, **body):
    q = next(x for x in ok(c.get("/api/v1/portal/quotations")) if x["id"] == vid)
    return c.post(f"/api/v1/portal/quotations/{vid}/respond", headers={"x-csrf-token": csrf},
                  json={"row_version": q["row_version"], **body})


def test_client_asks_for_a_discount_and_gets_a_revised_price(app, make_user, project):
    owner, supervisor = make_user("owner"), make_user("supervisor")
    pr = project(owner)
    tax_id, terms_id = setup_tax_and_terms(owner)
    vid = issue_package_quote(owner, pr.id, tax_id, terms_id)
    before = ok(owner.get(f"/quotation-versions/{vid}"))["snapshot"]["totals"]
    assert "original_total" not in before
    c, csrf, _, _ = client_session(app, owner, pr.id)

    # A percentage belongs to a correction request; approving and asking for a new quotation carry none.
    for bad in ({"action": "REQUEST_CORRECTION", "requested_discount_percent": 0},
                {"action": "REQUEST_CORRECTION", "requested_discount_percent": 100},
                {"action": "REQUEST_NEW_QUOTATION", "note": "again", "requested_discount_percent": 10},
                {"action": "APPROVE", "confirm": True, "requested_discount_percent": 10}):
        assert respond(c, csrf, vid, **bad).status_code == 422
    out = ok(respond(c, csrf, vid, action="REQUEST_CORRECTION", requested_discount_percent=10))
    assert out["status"] == "correction_requested" and float(out["response"]["requested_discount_percent"]) == 10

    mine = [r for r in ok(owner.get("/dashboard"))["quotation_requests"] if r["version_id"] == vid]
    assert len(mine) == 1 and float(mine[0]["requested_discount_percent"]) == 10 and mine[0]["can_revise"]
    assert "quotation_requests" not in ok(supervisor.get("/dashboard"))
    note = next(n for n in ok(owner.get("/notifications"))["items"] if n["kind"] == "quotation.discount_request")
    assert note["link"] == f"/quotation-requests/{mine[0]['id']}" and "10%" in note["title"]
    sheet = ok(owner.get(f"/review/quotation_request/{mine[0]['id']}"))
    assert any(f["key"] == "asked_discount" and float(f["value"]) == 10 for f in sheet["facts"])

    rev = ok(owner.post(f"/quotation-versions/{vid}/revise", json={"discount_percent": 10, "reply": "Agreed"}), 201)
    t = rev["snapshot"]["totals"]
    assert (t["original_total"], t["discount_percent"]) == (before["total"], "10")
    assert float(t["total"]) == round(float(before["total"]) * 0.9, 2)
    assert float(t["original_total"]) - float(t["saved"]) == float(t["total"])
    assert not [r for r in ok(owner.get("/dashboard"))["quotation_requests"] if r["version_id"] == vid]
    ok(owner.post(f"/quotation-versions/{rev['id']}/submit-review"))
    ok(owner.post(f"/quotation-versions/{rev['id']}/issue"))
    assert owner.get(f"/quotation-versions/{rev['id']}/pdf").content.startswith(b"%PDF")

    seen = {q["id"]: q for q in ok(c.get("/api/v1/portal/quotations"))}
    assert seen[rev["id"]]["snapshot"]["totals"]["original_total"] == before["total"]
    assert seen[vid]["response"]["staff_reply"] == "Agreed"
    assert len(seen[rev["id"]]["allowed_actions"]) == 3


def test_mixed_discounts_show_one_effective_percentage(app, make_user, project):
    owner = make_user("owner")
    pr = project(owner)
    v = ok(owner.post(f"/projects/{pr.id}/quotations", json={"title": "Works"}), 201)
    line = {"description": "Wardrobe", "dimensions": "8 ft × 7 ft", "unit": "sq_ft", "quantity": 56, "rate": 1000}
    v = ok(owner.put(f"/quotation-versions/{v['id']}/lines", json={"lines": [{**line, "discount_percent": 10},
                                                                            {**line, "description": "Loft"}]}))
    assert v["snapshot"]["totals"]["discount_percent"] == "5"
    assert v["snapshot"]["lines"][0]["dimensions"] == "8 ft × 7 ft"
    assert "image_media_id" not in v["snapshot"]["lines"][0]  # quotations carry measurements and prices, no photographs
