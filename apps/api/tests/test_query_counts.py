"""Lists must not run a query for each row. Each list is read with a few records and with more, and has to need the same."""

import pytest
from sqlalchemy import event

from hyd.db import get_engine
from tests.conftest import ok


@pytest.fixture
def queries():
    seen: list[str] = []

    def note(conn, cur, statement, *_):
        seen.append(statement)

    event.listen(get_engine(), "before_cursor_execute", note)

    def count(api, path: str) -> int:
        ok(api.get(path))  # the first read may refresh the session
        seen.clear()
        ok(api.get(path))
        return len(seen)

    yield count
    event.remove(get_engine(), "before_cursor_execute", note)


def test_lists_do_not_query_for_each_row(make_user, project, queries):
    owner, visitor = make_user("owner"), make_user("supervisor")
    pr = project(owner, visitor)

    def add(n: int) -> None:
        for i in range(n):
            cid = ok(owner.post("/clients", json={"name": f"Client {i}"}), 201)["id"]
            e = ok(owner.post("/enquiries", json={"client_id": cid, "requirements": "Kitchen"}), 201)
            ok(owner.post("/site-visits", json={"enquiry_id": e["id"], "assigned_user_id": str(visitor.user.id),
                                                "scheduled_at": "2030-01-01T05:00:00Z"}), 201)
            ok(visitor.post(f"/projects/{pr.id}/material-requests", json={"reason": "Site needs it", "lines": [
                {"description": f"Item {i}", "quantity": "2", "unit": "nos"}]}), 201)
            stage = ok(owner.post(f"/projects/{pr.id}/stages", json={"name": f"Stage {i}", "weight": "1"}), 201)
            ok(owner.post(f"/projects/{pr.id}/tasks", json={"stage_id": stage["id"], "title": f"Task {i}"}), 201)

    paths = ["/enquiries", "/site-visits", "/quotations", "/projects", "/material-requests", "/approvals", "/approvals/sent",
             "/pending", "/dashboard", "/users", "/site-visits/assignees", "/audit", f"/projects/{pr.id}/tasks",
             f"/projects/{pr.id}/timeline", f"/projects/{pr.id}/progress", f"/projects/{pr.id}/material-requests"]
    add(2)
    few = {p: queries(owner, p) for p in paths}
    add(4)
    more = {p: queries(owner, p) for p in paths}
    grew = {p: (few[p], more[p]) for p in paths if more[p] > few[p]}
    assert grew == {}
