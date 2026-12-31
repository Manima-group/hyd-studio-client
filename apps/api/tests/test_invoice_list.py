"""The Invoices page: every invoice with where it stands, and the quotation, client and project it belongs to."""

from datetime import date, timedelta

from tests.conftest import ok
from tests.test_auto_invoices import agreed, pay, quote


def test_invoices_are_listed_by_where_they_stand(app, make_user, project):
    owner, accounts = make_user("owner"), make_user("accounts")
    open_, done = project(owner, accounts), project(owner, accounts)

    def summary(who=owner):
        r = ok(who.get("/invoices/summary"))
        return r["quotations"], r["quotations_approved"], {k: v["count"] for k, v in r["stages"].items()}

    def stages(pr, who=owner):
        code = pr.title.split()[-1]
        found = {}
        for s in ("waiting", "ready", "sent", "overdue", "paid", "cancelled"):
            for i in ok(who.get(f"/invoices?q={code}&stage={s}"))["items"]:
                assert i["project_id"] == str(pr.id)
                found[i["label"]] = s
        return found

    before = summary()
    quote(owner, open_.id)
    agreed(app, owner, done)
    assert stages(open_) == {"Advance": "waiting", "Carpentry": "waiting", "Handover": "waiting"}
    assert stages(done) == {"Advance": "ready", "Carpentry": "ready", "Handover": "ready"}
    after = summary()
    assert (after[0] - before[0], after[1] - before[1]) == (2, 1)
    assert [after[2][s] - before[2].get(s, 0) for s in ("waiting", "ready")] == [3, 3]

    rows = ok(owner.get(f"/projects/{done.id}/invoices"))
    first, second, _ = sorted(rows, key=lambda i: i["part"])
    late = date.today() - timedelta(days=1)
    ok(owner.patch(f"/invoices/{second['id']}", json={"invoice_date": str(late), "due_date": str(late),
                                                      "row_version": second["row_version"]}))
    for i in (first, second):
        ok(owner.post(f"/invoices/{i['id']}/issue"))
    assert stages(done) == {"Advance": "sent", "Carpentry": "overdue", "Handover": "ready"}
    pay(accounts, owner, done.id, first, first["total"])
    assert stages(done)["Advance"] == "paid"
    ok(accounts.post(f"/invoices/{second['id']}/cancel", json={"reason": "Wrong date"}))
    assert ok(owner.get(f"/invoices?stage=cancelled&q={done.title.split()[-1]}"))["total"] == 1

    # Where it comes from, found by the number of the quotation.
    series = ok(owner.get(f"/projects/{done.id}/quotations"))[0]
    mine = ok(owner.get(f"/invoices?q={series['number']}"))["items"]
    assert {(i["quotation_number"], i["quotation_revision"], i["project_title"]) for i in mine} == {(series["number"], 1, done.title)}
    assert [i["part"] for i in mine if i["auto"]][:2] == [0, 1]
    assert all(i["client_name"] for i in mine)
    assert sum(s["count"] for s in ok(owner.get(f"/invoices/summary?q={series['number']}"))["stages"].values()) == len(mine)
    row = next(x for x in ok(owner.get(f"/quotations?q={series['number']}"))["quotations"])
    assert row["invoices"] == len([i for i in mine if i["status"] != "cancelled"])


def test_only_those_who_may_see_money_see_invoices(app, make_user, project):
    owner, manager, other, worker = (make_user(r) for r in ("owner", "manager", "manager", "worker"))
    pr = project(owner, manager, worker)
    quote(owner, pr.id)
    assert ok(manager.get("/invoices"))["total"] == 3
    assert ok(manager.get("/invoices/summary"))["quotations"] == 1
    assert ok(other.get("/invoices"))["total"] == 0
    assert ok(other.get("/invoices/summary")) == {"quotations": 0, "quotations_approved": 0, "stages": {}}
    for path in ("/invoices", "/invoices/summary"):
        assert worker.get(path).status_code == 403
    assert "invoices" in ok(manager.get("/me"))["modules"] and "invoices" not in ok(worker.get("/me"))["modules"]


def test_an_invoice_to_send_is_counted_under_invoices(app, make_user, project):
    accounts, owner = make_user("accounts"), make_user("owner")
    agreed(app, owner, project(owner, accounts))
    menu = ok(accounts.get("/pending"))["menu"]
    assert menu["invoices"] == 1 and "payments" not in menu
