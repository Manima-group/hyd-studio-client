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
    asked = [i for i in ok(owner.get("/pending"))["items"] if i["id"] == mr["id"]]
    assert [i["act"] for i in asked] == ["check"] and asked[0]["project_code"]
    ok(owner.post(f"/material-requests/{mr['id']}/decision", json={"decision": "approve", "need_verified": True}))
    todo = [i for i in ok(proc.get("/pending"))["items"] if i["id"] == mr["id"]]
    assert [(i["act"], i["project_id"]) for i in todo] == [("do", pid)]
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
    lead = ok(owner.post("/enquiries", json={"client_id": client["id"]}), 201)
    after = ok(owner.get("/pending"))
    assert after["menu"]["enquiries"] == before + 1
    assert [i["link"] for i in after["items"] if i["id"] == lead["id"]] == [f"/enquiries/{lead['id']}"]


def test_a_task_update_marks_its_task(make_user, project):
    manager, worker = make_user("manager"), make_user("worker")
    pid = str(project(manager, worker).id)
    stage = ok(manager.post(f"/projects/{pid}/stages", json={"name": "Carpentry", "weight": 1}), 201)
    task = ok(manager.post(f"/projects/{pid}/tasks", json={"stage_id": stage["id"], "title": "Fix hinges",
                                                           "assignee_id": str(worker.user.id)}), 201)
    mine = [(i["act"], i["kind"]) for i in ok(worker.get("/pending"))["items"] if i["id"] == task["id"]]
    assert mine == [("do", "task")]
    ok(worker.post(f"/tasks/{task['id']}/updates", json={"status": "submitted", "note": "Done"}), 201)
    waiting = [(i["act"], i["kind"]) for i in ok(manager.get("/pending"))["items"] if i["id"] == task["id"]]
    assert waiting == [("check", "work_update")] and task["id"] not in [i["id"] for i in ok(worker.get("/pending"))["items"]]


def test_every_waiting_kind_has_a_place():
    from hyd.routers.reports import PENDING_AT, QUEUES

    assert {q.kind for q in QUEUES} <= set(PENDING_AT)
