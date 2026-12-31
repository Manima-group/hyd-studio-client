"""Finding a production error: the reference, the stored cause, and who may read it."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from hyd.models import ErrorEvent
from hyd.routers import errors as errors_router
from tests.conftest import Api, ok


@pytest.fixture
def broken(app, monkeypatch):
    """GET /me/broken fails like a real bug would, inside our own code."""
    from hyd.core.common import like

    def bug():
        like(None)  # type: ignore[arg-type]

    before = list(app.router.routes)
    app.add_api_route("/api/v1/broken", bug)
    app.router.routes.insert(0, app.router.routes.pop())
    yield "/api/v1/broken"
    app.router.routes[:] = before


def test_an_unexpected_error_is_recorded_once_with_the_reference_people_see(app, broken, db, make_user):
    browser = TestClient(app, raise_server_exceptions=False)
    r = browser.get(broken, headers={"x-correlation-id": "abc123def"})
    assert r.status_code == 500
    assert r.headers["x-correlation-id"] == "abc123def"
    assert "abc123def" in r.text and "NoneType" not in r.text and "common.py" not in r.text
    second = browser.get(broken).headers["x-correlation-id"]
    rows = db.scalars(select(ErrorEvent).where(ErrorEvent.path == broken)).all()
    assert [(e.count, e.last_reference, e.source) for e in rows] == [(2, second, "api")]
    assert "core/common.py" in rows[0].place and "Traceback" in rows[0].trace

    owner = make_user("owner")
    found = ok(owner.get(f"/errors?reference={second[:8]}"))["items"]
    assert [e["id"] for e in found] == [str(rows[0].id)]
    ok(owner.post(f"/errors/{rows[0].id}/resolve"))
    assert str(rows[0].id) not in [e["id"] for e in ok(owner.get("/errors"))["items"]]
    browser.get(broken)  # it happened again, so it is open again
    assert str(rows[0].id) in [e["id"] for e in ok(owner.get("/errors"))["items"]]


@pytest.mark.parametrize("role", ["supervisor", "worker", "accounts"])
def test_only_administrators_read_errors(make_user, role):
    assert make_user(role).get("/errors").status_code == 403


def test_browser_errors_are_recorded_without_ids_or_link_tokens(app, db):
    errors_router._recent.clear()
    anyone = Api(app)
    body = {"kind": "TypeError", "message": "x is undefined (test)", "stack": "TypeError: x\n at f (/_next/static/a.js:1:20)",
            "path": "/p/secret-token-value"}
    assert ok(anyone.client.post("/api/v1/client-errors", json=body), 202) == {"recorded": True}
    e = db.scalar(select(ErrorEvent).where(ErrorEvent.message == body["message"]))
    assert e.source == "browser" and e.path == "/p/:token" and "a.js:1:20" in e.place
    assert errors_router._public_path("/projects/3f2b8c1e-1111-4222-8333-444455556666?tab=bills") == "/projects/:id"
    for _ in range(errors_router.REPORTS_PER_MINUTE):
        last = ok(anyone.client.post("/api/v1/client-errors", json=body), 202)
    assert last == {"recorded": False}


def test_answers_say_how_long_they_took_and_ignore_a_strange_reference(app, make_user):
    r = make_user("owner").get("/projects", headers={"x-correlation-id": "<script>"})
    assert "queries" in r.headers["server-timing"]
    assert r.headers["x-correlation-id"].isalnum()
    assert r.headers["x-content-type-options"] == "nosniff"


def test_several_devices_can_sign_in_at_the_same_moment(app, make_user, db):
    from concurrent.futures import ThreadPoolExecutor

    from hyd.models import User

    person = make_user("worker").user
    with ThreadPoolExecutor(6) as pool:
        right = list(pool.map(lambda _: Api(app).login(person.email).status_code, range(6)))
        assert right == [200] * 6
        wrong = list(pool.map(lambda _: Api(app).login(person.email, "wrong-password-1").status_code, range(4)))
    assert wrong == [401] * 4
    db.expire_all()
    assert db.get(User, person.id).failed_logins == 4  # none was lost


def test_a_screen_opened_after_a_pause_loads_all_its_parts(app, make_user, db):
    """A screen asks for several things at once, and the first request after a minute also notes when the person was seen."""
    from concurrent.futures import ThreadPoolExecutor
    from datetime import timedelta

    from sqlalchemy import update

    from hyd.db import utcnow
    from hyd.models import StaffSession

    person = make_user("owner")
    for _ in range(3):
        db.execute(update(StaffSession).where(StaffSession.user_id == person.user.id)
                   .values(last_seen_at=utcnow() - timedelta(minutes=5)))
        db.commit()
        with ThreadPoolExecutor(6) as pool:
            assert list(pool.map(lambda _: person.get("/me").status_code, range(6))) == [200] * 6
