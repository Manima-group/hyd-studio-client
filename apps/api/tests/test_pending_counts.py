"""The numbers on the menu and the project tabs: what waits for each person, and nobody else's work."""

from tests.conftest import ok


def test_counts_follow_the_work_from_person_to_person(make_user, project):
    supervisor, proc, owner = (make_user(r) for r in ("supervisor", "procurement", "owner"))
    pr = project(supervisor, proc, owner)
    pid = str(pr.id)

    def at(who, tab):
        return ok(who.get("/pending"))["projects"].get(pid, {}).get(tab, 0)

    assert pid not in ok(owner.get("/pending"))["projects"]
    mr = ok(supervisor.post(f"/projects/{pid}/material-requests", json={
        "reason": "Kitchen shutters", "lines": [{"description": "Adhesive", "quantity": 2, "unit": "drum"}]}), 201)
    before = ok(owner.get("/pending"))["menu"]
    assert (at(owner, "materials"), at(proc, "materials"), at(supervisor, "materials")) == (1, 0, 0)
    assert before["materials"] >= 1 and before["approvals"] >= 1 and before["projects"] >= 1
    ok(owner.post(f"/material-requests/{mr['id']}/decision", json={"decision": "approve", "need_verified": True}))
    assert at(proc, "materials") == 1  # approved, so it now waits for an order
    after = ok(owner.get("/pending"))["menu"]
    assert after.get("approvals", 0) == before["approvals"] - 1

    stage = ok(owner.post(f"/projects/{pid}/stages", json={"name": "Carpentry", "weight": 1}), 201)
    ok(owner.post(f"/projects/{pid}/tasks", json={"stage_id": stage["id"], "title": "Fix hinges",
                                                  "assignee_id": str(supervisor.user.id)}), 201)
    assert at(supervisor, "planning") == 1 and ok(supervisor.get("/pending"))["menu"]["tasks"] == 1
    assert "enquiries" not in ok(supervisor.get("/pending"))["menu"]


def test_a_new_lead_is_counted(make_user):
    owner = make_user("owner")
    before = ok(owner.get("/pending"))["menu"].get("enquiries", 0)
    client = ok(owner.post("/clients", json={"name": "Count lead", "phone": "+91 00000 33333"}), 201)
    ok(owner.post("/enquiries", json={"client_id": client["id"]}), 201)
    assert ok(owner.get("/pending"))["menu"]["enquiries"] == before + 1


def test_every_waiting_kind_has_a_place():
    from hyd.routers.reports import PENDING_AT, QUEUES

    assert {q.kind for q in QUEUES} <= set(PENDING_AT)
