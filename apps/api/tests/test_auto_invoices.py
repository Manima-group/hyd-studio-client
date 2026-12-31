"""Invoices follow the quotation: drafts from the start, exact to the paisa, and never a silent change to a sent one."""

import io
import uuid
from datetime import date, timedelta
from decimal import Decimal

import pytest
from pypdf import PdfReader

from hyd.services.invoicing import Part, share_out
from tests.conftest import ok
from tests.test_quote_to_cash import client_session, setup_tax_and_terms

LINE = {"group_name": "Kitchen", "description": "Cabinets", "unit": "sq_ft", "quantity": 1, "rate": 100000}
SPLIT = [{"label": "Advance", "percent": 20}, {"label": "Carpentry", "percent": 50}, {"label": "Handover", "percent": 30}]


def quote(owner, pid, *, rate=100000, split=SPLIT, **billing):
    tax, _ = setup_tax_and_terms(owner)
    v = ok(owner.post(f"/projects/{pid}/quotations", json={"title": "Interior works", "billing": {
        "gst": True, "tax_rate_id": tax, "milestones": split} | billing}), 201)
    lines = [LINE | {"rate": rate, "tax_rate_id": tax}]
    return ok(owner.put(f"/quotation-versions/{v['id']}/lines", json={"lines": lines})), tax


def drafts(owner, vid):
    return ok(owner.get(f"/quotation-versions/{vid}/invoices"))


def amounts(rows):
    return [r["total"] for r in rows]


def send(owner, vid):
    ok(owner.post(f"/quotation-versions/{vid}/submit-review"))
    return ok(owner.post(f"/quotation-versions/{vid}/issue"))


def approve(app, owner, pid, vid):
    c, csrf, _, _ = client_session(app, owner, pid)
    q = next(x for x in ok(c.get("/api/v1/portal/quotations")) if x["id"] == vid)
    ok(c.post(f"/api/v1/portal/quotations/{vid}/respond", headers={"x-csrf-token": csrf},
              json={"action": "APPROVE", "row_version": q["row_version"], "confirm": True}))
    return c, csrf


def agreed(app, owner, pr, **kw):
    v, tax = quote(owner, pr.id, **kw)
    send(owner, v["id"])
    c, csrf = approve(app, owner, pr.id, v["id"])
    return v["id"], tax, c, csrf


def pay(recorder, verifier, pid, inv, amount):
    p = ok(recorder.post(f"/projects/{pid}/payments", json={
        "amount": amount, "method": "upi", "reference": uuid.uuid4().hex, "paid_on": str(date.today()),
        "allocations": [{"invoice_id": inv["id"], "amount": amount}]}), 201)
    ok(verifier.post(f"/payments/{p['id']}/verify"))


def change(app, estimator, approver, pid, tax, c, csrf, kind, rate):
    co = ok(estimator.post(f"/projects/{pid}/change-orders", json={"title": "Change", "kind": kind}), 201)
    ok(estimator.post(f"/change-orders/{co['id']}/estimate", json={"title": "Change", "kind": kind, "lines": [
        {"description": "Work", "unit": "nos", "quantity": 1, "rate": rate, "tax_rate_id": tax}]}))
    ok(approver.post(f"/change-orders/{co['id']}/owner-decision", json={"decision": "approve"}))
    d = next(x for x in ok(c.get("/api/v1/portal/decisions")) if x["kind"] == "change_order" and x["allowed_actions"])
    ok(c.post(f"/api/v1/portal/decisions/{d['id']}/respond", headers={"x-csrf-token": csrf},
              json={"decision": "approve", "row_version": d["row_version"], "confirm": True}))
    ok(approver.post(f"/change-orders/{co['id']}/apply"))


def text_of(r) -> str:
    assert r.status_code == 200, r.text
    return "\n".join(p.extract_text() for p in PdfReader(io.BytesIO(r.content)).pages)


# ---------------------------------------------------------------- arithmetic
@pytest.mark.parametrize("weights", [(20, 80), (50, 50), (20, 50, 30), (33, 33, 34), (1,) * 12])
def test_parts_add_up_to_the_paisa(weights):
    groups = {"18": [Decimal("99999.97"), Decimal("17999.99")], "5": [Decimal("0.05"), Decimal("0.01")],
              "0": [Decimal("333.33"), Decimal(0)]}
    parts = [Part("x", percent=Decimal(w)) for w in weights]
    share_out(groups, parts)
    for i, k in enumerate(groups):
        assert sum(p.lines[i][1] for p in parts) == groups[k][0] and sum(p.lines[i][2] for p in parts) == groups[k][1]
    assert all(n >= 0 and t >= 0 for p in parts for _, n, t in p.lines)


# ---------------------------------------------------------------- before the client approves
def test_the_invoices_are_made_with_the_quotation_and_follow_it(make_user, project):
    owner = make_user("owner")
    pr = project(owner)
    v, tax = quote(owner, pr.id)
    vid = v["id"]
    rows = drafts(owner, vid)
    assert [r["label"] for r in rows] == ["Advance", "Carpentry", "Handover"]
    assert amounts(rows) == ["23600.00", "59000.00", "35400.00"]
    assert [r["amount"] for r in v["snapshot"]["schedule"]] == amounts(rows)
    assert all(r["status"] == "draft" and r["auto"] and not r["ready"] for r in rows)
    first = rows[0]["id"]

    ok(owner.put(f"/quotation-versions/{vid}/lines", json={"lines": [LINE | {"rate": 200000, "tax_rate_id": tax}]}))
    assert amounts(drafts(owner, vid)) == ["47200.00", "118000.00", "70800.00"]
    ok(owner.patch(f"/quotation-versions/{vid}", json={"discount_percent": 10}))
    assert amounts(drafts(owner, vid)) == ["42480.00", "106200.00", "63720.00"]

    def bill(status=200, **b):
        return ok(owner.put(f"/quotation-versions/{vid}/billing", json={"gst": True, "milestones": SPLIT[:2]} | b), status)

    half = [{"label": "Advance", "percent": 50}, {"label": "Handover", "percent": 50}]
    bill(milestones=half)
    rows = drafts(owner, vid)
    assert amounts(rows) == ["106200.00", "106200.00"] and rows[0]["id"] == first
    bill(milestones=half, prices_include_gst=True)
    assert amounts(drafts(owner, vid)) == ["90000.00", "90000.00"]
    bill(gst=False, milestones=half, no_tax_reason="Client is outside GST")
    rows = drafts(owner, vid)
    assert amounts(rows) == ["90000.00", "90000.00"] and {r["tax"] for r in rows} == {"0.00"}
    bill(milestones=[])
    assert [(r["label"], r["total"]) for r in drafts(owner, vid)] == [("Full payment", "212400.00")]
    bill(milestones=[{"label": "Booking", "amount": 10000}, {"label": "Advance", "percent": 50}])
    assert amounts(drafts(owner, vid)) == ["10000.00", "106200.00", "96200.00"]  # what is left out becomes the balance
    assert owner.put(f"/quotation-versions/{vid}/billing", json={"gst": False, "milestones": []}).status_code == 422
    assert owner.put(f"/quotation-versions/{vid}/billing", json={"gst": True, "milestones": [
        {"label": "A", "percent": 60}, {"label": "B", "percent": 60}]}).status_code == 422


def test_a_draft_cannot_be_sent_or_cancelled_before_approval_and_goes_with_the_quotation(make_user, project):
    owner = make_user("owner")
    pr = project(owner)
    v, _ = quote(owner, pr.id)
    inv = drafts(owner, v["id"])[0]
    assert owner.post(f"/invoices/{inv['id']}/issue").status_code == 422
    r = owner.post(f"/invoices/{inv['id']}/cancel", json={"reason": "No longer needed"})
    assert r.json()["error"]["code"] == "invoice_follows_quotation"
    assert "DRAFT" in text_of(owner.get(f"/invoices/{inv['id']}/pdf"))
    assert inv["id"] not in [i["id"] for i in ok(owner.get("/pending"))["items"]]
    send(owner, v["id"])
    ok(owner.post(f"/quotation-versions/{v['id']}/withdraw", json={"reason": "Client postponed"}))
    assert drafts(owner, v["id"]) == []


def test_a_revision_moves_the_same_drafts(make_user, project):
    owner = make_user("owner")
    pr = project(owner)
    v, _ = quote(owner, pr.id)
    before = drafts(owner, v["id"])
    ok(owner.patch(f"/invoices/{before[0]['id']}", json={"label": "Booking amount", "notes": "Thank you"}))
    send(owner, v["id"])
    rev = ok(owner.post(f"/quotation-versions/{v['id']}/revise", json={"discount_percent": 50}), 201)
    after = drafts(owner, rev["id"])
    assert [r["id"] for r in after] == [r["id"] for r in before]
    assert (after[0]["label"], after[0]["notes"], after[0]["total"]) == ("Booking amount", "Thank you", "11800.00")
    assert after[0]["lines"][0]["description"].endswith("R2")


# ---------------------------------------------------------------- after approval
def test_approval_makes_them_ready_and_paid_in_full_gets_the_stamp(app, make_user, project):
    owner, accounts = make_user("owner"), make_user("accounts")
    pr = project(owner, accounts)
    vid, _, c, _ = agreed(app, owner, pr, rate="99999.99")
    rows = drafts(accounts, vid)
    assert all(r["ready"] for r in rows)
    waiting = [i for i in ok(accounts.get("/pending"))["items"] if i["kind"] == "invoice" and i["project_id"] == str(pr.id)]
    assert [(i["id"], i["link"]) for i in waiting] == [(rows[0]["id"], f"/invoices/{rows[0]['id']}")]  # the later ones wait
    assert any(n["kind"] == "invoice.ready" and n["link"] == f"/invoices/{rows[0]['id']}"
               for n in ok(accounts.get("/notifications"))["items"])
    assert ok(accounts.get(f"/review/invoice/{rows[0]['id']}"))["facts"]

    sent = [ok(accounts.post(f"/invoices/{r['id']}/issue")) for r in rows]
    assert sum(Decimal(s["total"]) for s in sent) == Decimal(ok(owner.get(f"/projects/{pr.id}"))["contract_value"])
    first = sent[0]
    assert first["due_date"] == str(date.today() + timedelta(days=7)) and first["number"]
    assert accounts.patch(f"/invoices/{first['id']}", json={"notes": "late"}).status_code == 422
    assert "PAID" not in text_of(accounts.get(f"/invoices/{first['id']}/pdf"))
    pay(accounts, owner, pr.id, first, "10000")
    assert "PAID" not in text_of(accounts.get(f"/invoices/{first['id']}/pdf"))
    pay(accounts, owner, pr.id, first, str(Decimal(first["total"]) - 10000))
    assert ok(accounts.get(f"/invoices/{first['id']}"))["status"] == "paid"
    assert "PAID" in text_of(accounts.get(f"/invoices/{first['id']}/pdf"))
    assert "PAID" in text_of(c.get(f"/api/v1/portal/invoices/{first['id']}/pdf"))
    assert "PAID" not in text_of(accounts.get(f"/invoices/{sent[1]['id']}/pdf"))


def test_sending_out_of_order_still_adds_up(app, make_user, project):
    owner = make_user("owner")
    pr = project(owner)
    vid, *_ = agreed(app, owner, pr, rate="33333.33", split=[{"label": str(i), "percent": p} for i, p in enumerate((33, 33, 34))])
    rows = drafts(owner, vid)
    for i in (2, 0, 1):
        sent = ok(owner.post(f"/invoices/{rows[i]['id']}/issue"))
        assert abs(Decimal(sent["total"]) - Decimal(rows[i]["total"])) <= Decimal("0.02")
    s = ok(owner.get(f"/projects/{pr.id}/finance-summary"))
    assert s["invoiced"] == s["contract_value"]


def test_another_split_for_what_is_left(app, make_user, project):
    owner = make_user("owner")
    pr = project(owner)
    vid, *_ = agreed(app, owner, pr)
    ok(owner.post(f"/invoices/{drafts(owner, vid)[0]['id']}/issue"))
    url = f"/projects/{pr.id}/invoice-split"
    assert owner.put(url, json={"parts": [{"label": "Half", "percent": 50}]}).status_code == 422
    ok(owner.put(url, json={"parts": [{"label": "Now", "amount": 14400}, {"label": "Later", "percent": "42.3729"},
                                      {"label": "End", "amount": 40000}]}))
    rows = [r for r in drafts(owner, vid) if r["status"] == "draft"]
    assert [r["label"] for r in rows] == ["Now", "Later", "End"]
    assert amounts(rows)[0] == "14400.00" and sum(map(Decimal, amounts(rows))) == Decimal("94400")


def test_cancelling_a_sent_invoice_brings_its_draft_back(app, make_user, project):
    owner, other = make_user("owner"), make_user("owner")
    pr = project(owner, other)
    vid, *_ = agreed(app, owner, pr)
    first = ok(owner.post(f"/invoices/{drafts(owner, vid)[0]['id']}/issue"))
    ok(other.post(f"/invoices/{first['id']}/cancel", json={"reason": "Wrong address"}))
    rows = drafts(owner, vid)
    assert [(r["label"], r["status"], r["total"]) for r in rows] == [
        ("Advance", "draft", "23600.00"), ("Carpentry", "draft", "59000.00"), ("Handover", "draft", "35400.00")]


def test_a_change_order_moves_the_drafts_and_leaves_sent_invoices_alone(app, make_user, project):
    owner, other = make_user("owner"), make_user("owner")
    pr = project(owner, other)
    vid, tax, c, csrf = agreed(app, owner, pr)
    first = ok(owner.post(f"/invoices/{drafts(owner, vid)[0]['id']}/issue"))
    change(app, owner, other, pr.id, tax, c, csrf, "addition", 40000)
    rows = drafts(owner, vid)
    assert rows[0]["total"] == first["total"]
    assert amounts(rows[1:]) == ["88500.00", "53100.00"]  # 1,41,600 left, shared 50 to 30
    for r in rows[1:]:
        ok(owner.post(f"/invoices/{r['id']}/issue"))
    change(app, owner, other, pr.id, tax, c, csrf, "addition", 1000)
    extra = drafts(owner, vid)[-1]
    assert (extra["label"], extra["total"], extra["status"]) == ("Additional work", "1180.00", "draft")
    assert extra["id"] in [i["id"] for i in ok(owner.get("/pending"))["items"]]


def test_a_lower_price_leads_to_a_credit_note_somebody_issues(app, make_user, project):
    owner, other, accounts, supervisor = (make_user(r) for r in ("owner", "owner", "accounts", "supervisor"))
    pr = project(owner, other, accounts, supervisor)
    vid, tax, c, csrf = agreed(app, owner, pr, split=[])
    inv = ok(owner.post(f"/invoices/{drafts(owner, vid)[0]['id']}/issue"))
    pay(accounts, owner, pr.id, inv, "118000")
    change(app, owner, other, pr.id, tax, c, csrf, "reduction", 10000)
    now = ok(owner.get(f"/invoices/{inv['id']}"))
    note = now["credit_notes"][0]
    assert (now["total"], now["credited"], note["status"], note["total"]) == ("118000.00", "0.00", "draft", "11800.00")
    todo = next(i for i in ok(accounts.get("/pending"))["items"] if i["id"] == note["id"])
    assert (todo["kind"], todo["link"]) == ("credit_note", f"/credit-notes/{note['id']}")
    assert "refund_due" in ok(accounts.get(f"/review/credit_note/{note['id']}"))["warnings"]
    assert ok(c.get("/api/v1/portal/invoices"))["invoices"][0]["credit_notes"] == []
    assert supervisor.post(f"/credit-notes/{note['id']}/issue").status_code in (403, 404)

    done = ok(accounts.post(f"/credit-notes/{note['id']}/issue"))
    assert (done["total"], done["credited"], done["paid"], done["balance"], done["status"]) == (
        "118000.00", "11800.00", "106200.00", "0.00", "paid")
    assert accounts.post(f"/credit-notes/{note['id']}/issue").status_code == 422
    assert "11,800.00" in text_of(accounts.get(f"/credit-notes/{note['id']}/pdf"))
    seen = ok(c.get("/api/v1/portal/invoices"))
    assert seen["invoices"][0]["credit_notes"][0]["total"] == "11800.00"
    assert c.get(f"/api/v1/portal/credit-notes/{note['id']}/pdf").status_code == 200
    s = ok(owner.get(f"/projects/{pr.id}/finance-summary"))
    assert s["invoiced"] == s["contract_value"] == "106200.00"
    payment = ok(owner.get(f"/projects/{pr.id}/payments"))[0]
    assert payment["unallocated"] == "11800.00"  # free to be refunded


def test_a_higher_price_again_takes_the_draft_credit_note_back(app, make_user, project):
    owner, other = make_user("owner"), make_user("owner")
    pr = project(owner, other)
    vid, tax, c, csrf = agreed(app, owner, pr, split=[])
    inv = ok(owner.post(f"/invoices/{drafts(owner, vid)[0]['id']}/issue"))
    change(app, owner, other, pr.id, tax, c, csrf, "reduction", 10000)
    change(app, owner, other, pr.id, tax, c, csrf, "addition", 30000)
    assert ok(owner.get(f"/invoices/{inv['id']}"))["credit_notes"] == []
    assert drafts(owner, vid)[-1]["total"] == "23600.00"


# ---------------------------------------------------------------- terms, wording and settings
def test_terms_are_ticked_and_the_tax_term_follows_the_gst_choice(app, make_user, project):
    owner = make_user("owner")
    saved = ok(owner.get("/terms-items"))
    pr = project(owner)
    v, _ = quote(owner, pr.id)
    ticked = [t["id"] for t in v["terms_list"]]
    assert ticked == [t["id"] for t in saved if t["on_quotation"] and t["locale"] == "en"] and ticked
    taxes = next(t for t in v["terms_list"] if "{tax}" in t["body"])
    new = ok(owner.post("/terms-items", json={"title": "Water", "body": "Water and power are provided on site.",
                                              "on_quotation": False}), 201)
    pick = [{k: t[k] for k in ("id", "title", "body")} for t in (taxes, new)] + [{"title": "Lift", "body": "Lift use is free."}]
    v = ok(owner.patch(f"/quotation-versions/{v['id']}", json={"terms_list": pick, "intro": "Hello {client}, for {project}."}))
    shown = v["snapshot"]["terms_list"]
    assert [t["title"] for t in shown] == [taxes["title"], "Water", "Lift"] and shown[0]["body"] == v["snapshot"]["tax_note"]
    assert "18%" in shown[0]["body"]
    v = ok(owner.put(f"/quotation-versions/{v['id']}/billing", json={"gst": False, "no_tax_reason": "Unregistered",
                                                                    "milestones": SPLIT}))
    assert v["snapshot"]["terms_list"][0]["body"] == "No GST is charged." == v["snapshot"]["tax_note"]
    pdf = text_of(owner.get(f"/quotation-versions/{v['id']}/pdf"))
    assert "Lift use is free." in pdf and "18%" not in pdf and "for Interior works." in pdf
    own = [{"title": "Taxes", "body": "GST 18% is extra."}]
    v = ok(owner.patch(f"/quotation-versions/{v['id']}", json={"terms_list": own}))
    assert any("mentions tax" in w for w in v["snapshot"]["warnings"])
    # The invoice has its own ticks, and a removed term is no longer offered.
    inv = drafts(owner, v["id"])[0]
    ok(owner.patch(f"/invoices/{inv['id']}", json={"terms_list": pick[1:]}))
    assert "Lift use is free." in text_of(owner.get(f"/invoices/{inv['id']}/pdf"))
    ok(owner.post(f"/terms-items/{new['id']}/remove"))
    assert new["id"] not in [t["id"] for t in ok(owner.get("/terms-items"))]


def test_the_template_is_set_by_whoever_may_change_settings(make_user, project):
    owner, accounts, worker = make_user("owner"), make_user("accounts"), make_user("worker")
    t = ok(owner.get("/document-template"))
    assert t["standard"]["en"]["sign_off"] == "Warm regards,"
    body = {k: v for k, v in t.items() if k != "standard"} | {
        "main_color": "#224422", "signatory_name": "Sample Owner",
        "texts": {"en": {"greeting": "Hello {client}!", "nonsense": "x"}, "xx": {"greeting": "x"}}}
    assert accounts.put("/document-template", json=body).status_code == 403
    assert worker.get("/document-template").status_code == 403
    assert owner.put("/document-template", json=body | {"main_color": "red"}).status_code == 422
    try:
        assert ok(owner.put("/document-template", json=body))["texts"] == {"en": {"greeting": "Hello {client}!"}}
        assert "document.template" not in ok(owner.get("/settings"))
        pr = project(owner)
        v, _ = quote(owner, pr.id)
        pdf = text_of(owner.get(f"/quotation-versions/{v['id']}/pdf"))
        assert "Hello Test Client" in pdf and "Sample Owner" in pdf
        for kind in ("quotation", "invoice"):
            for locale in ("en", "te", "hi"):
                assert owner.post(f"/document-template/preview?kind={kind}&locale={locale}", json=body).content[:4] == b"%PDF"
    finally:
        ok(owner.put("/document-template", json={k: v for k, v in t.items() if k != "standard"}))


def test_settings_for_splits_and_due_days_are_checked(make_user):
    owner = make_user("owner")
    before = ok(owner.get("/settings"))["quote.payment_splits"]
    for bad in ("20/70", "abc", "0/100"):
        assert owner.put("/settings/quote.payment_splits", json={"value": bad}).status_code == 422
    ok(owner.put("/settings/quote.payment_splits", json={"value": "10/90, 25/25/25/25"}))
    assert ok(owner.get("/settings"))["quote.payment_splits"] == "10/90, 25/25/25/25"
    ok(owner.put("/settings/quote.payment_splits", json={"value": before}))
    assert owner.put("/settings/invoice.default_due_days", json={"value": -1}).status_code == 422
