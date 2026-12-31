"""The lead journey: enquiry, assigned site visit, client decision, measurements and photos, won, project."""

import io
from datetime import UTC, datetime, timedelta

import pytest
from PIL import Image
from sqlalchemy import select

from tests.conftest import ok
from tests.test_lead_quotation import win


def _png() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (40, 30), "white").save(buf, format="PNG")
    return buf.getvalue()


@pytest.fixture
def team(make_user):
    return make_user("owner"), make_user("manager"), make_user("supervisor")


def _enquiry(api, **extra):
    c = ok(api.post("/clients", json={"name": "Sample Lead", "phone": "+91 00000 22222"}), 201)
    return ok(api.post("/enquiries", json={"client_id": c["id"], "requirements": "2BHK interiors", **extra}), 201)


def _schedule(api, eid, user, *, at=None, status=201, **extra):
    at = at or datetime.now(UTC) + timedelta(minutes=5)
    return ok(api.post("/site-visits", json={"enquiry_id": eid, "assigned_user_id": str(user.user.id),
                                             "scheduled_at": at.isoformat(), "address": "Plot 1, Test City", **extra}), status)


def _kinds(api):
    return [n["kind"] for n in ok(api.get("/notifications?limit=100"))["items"]]


def _measure(api, vid):
    return ok(api.post(f"/site-visits/{vid}/measurements", json={
        "room_name": "Living room", "room_type": "living", "length_ft": 12, "length_in": 6, "width_ft": 10,
        "height_ft": 9, "height_in": 6}), 201)


def _photo(api, vid):
    return ok(api.post(f"/site-visits/{vid}/photos", files={"file": ("wall.png", _png(), "image/png")},
                       data={"caption": "North wall"}), 201)


def _visited(manager, visitor, approver=None):
    e = _enquiry(manager)
    v = _schedule(manager, e["id"], visitor)
    ok(visitor.post(f"/site-visits/{v['id']}/start", json={}))
    ok(visitor.post(f"/site-visits/{v['id']}/client-decision", json={"decision": "accepted"}))
    _measure(visitor, v["id"])
    photo = _photo(visitor, v["id"])
    ok(visitor.post(f"/site-visits/{v['id']}/submit", json={"summary": "Ready for design"}))
    if approver:
        ok(approver.post(f"/site-visits/{v['id']}/approve"))
    return e, v, photo


def test_lead_goes_from_enquiry_to_project_with_a_notification_at_each_stage(app, team):
    owner, manager, visitor = team
    e, v, photo = _visited(manager, visitor, owner)
    eid = e["id"]

    seen = ok(owner.get(f"/enquiries/{eid}"))
    assert seen["status"] == "site_visit_completed"
    report = seen["site_visits"][0]
    assert report["assignee_name"] == visitor.user.display_name and report["outcome"] == "Ready for design"
    assert report["measurements"][0]["area_sqft"] == "125.0000"
    assert report["photos"][0]["caption"] == "North wall"
    assert owner.get(f"/media/{photo['id']}/file").status_code == 200

    win(app, owner, eid)
    project = ok(manager.post(f"/enquiries/{eid}/convert", json={"title": "Sample flat"}), 201)

    pid = project["project_id"]
    assert ok(manager.get(f"/projects/{pid}"))["site_address"] == "Plot 1, Test City"
    room = ok(manager.get(f"/projects/{pid}/rooms"))[0]
    assert room["name"] == "Living room" and room["notes"] == "12' 6\" x 10', height 9' 6\""
    assert [m["id"] for m in ok(manager.get(f"/projects/{pid}/media"))["items"]] == [photo["id"]]

    kinds = [n for n in ok(owner.get("/notifications?limit=100"))["items"] if "Sample Lead" in (n["body"] or "")]
    assert [n["kind"] for n in reversed(kinds)] == [
        "enquiry.new", "enquiry.site_visit_scheduled", "enquiry.site_visit_in_progress", "site_visit.client_accepted",
        "site_visit.to_approve", "quotation.to_prepare", "enquiry.quotation_draft", "enquiry.quotation_sent",
        "enquiry.won", "enquiry.converted"]
    done = next(n for n in kinds if n["kind"] == "site_visit.to_approve")
    assert "1 photo, 1 room measured" in done["body"] and visitor.user.display_name in done["body"]
    assert done["link"] == f"/visits/{v['id']}"


def test_admin_is_told_about_stages_they_change_themselves(make_user):
    owner = make_user("owner")
    e = _enquiry(owner)
    ok(owner.post(f"/enquiries/{e['id']}/transition", json={"to": "contacted"}))
    _schedule(owner, e["id"], owner)
    assert {"enquiry.new", "enquiry.contacted", "enquiry.site_visit_scheduled"} <= set(_kinds(owner))


def test_visit_shows_on_the_assigned_persons_day_in_priority_order(team):
    _, manager, visitor = team
    soon = datetime.now(UTC) - timedelta(minutes=2)
    normal = _schedule(manager, _enquiry(manager)["id"], visitor, at=soon - timedelta(minutes=30))
    urgent = _schedule(manager, _enquiry(manager)["id"], visitor, at=soon, priority="urgent")
    later = _schedule(manager, _enquiry(manager)["id"], visitor, at=soon + timedelta(days=3))
    my = ok(visitor.get("/dashboard"))["my"]
    assert [x["id"] for x in my["todo"]] == [urgent["id"], normal["id"]]
    assert [x["id"] for x in my["upcoming_visits"]] == [later["id"]]
    assert "site_visit.assigned" in _kinds(visitor)
    assert "visits" not in ok(visitor.get("/dashboard"))
    assert urgent["id"] in [x["id"] for x in ok(manager.get("/dashboard"))["visits"]["today"]]
    assert {x["id"] for x in ok(visitor.get("/site-visits?status=open"))["items"]} == {normal["id"], urgent["id"], later["id"]}


def test_nothing_is_recorded_until_the_client_agrees(team):
    _, manager, visitor = team
    v = _schedule(manager, _enquiry(manager)["id"], visitor)
    room = {"room_name": "Kitchen", "length_ft": 8, "width_ft": 8}

    def code(r):
        assert r.status_code == 422, r.text
        return r.json()["error"]["code"]

    assert code(visitor.post(f"/site-visits/{v['id']}/measurements", json=room)) == "visit_not_started"
    ok(visitor.post(f"/site-visits/{v['id']}/start", json={}))
    assert code(visitor.post(f"/site-visits/{v['id']}/measurements", json=room)) == "visit_needs_approval"
    ok(visitor.post(f"/site-visits/{v['id']}/client-decision", json={"decision": "accepted"}))
    assert code(visitor.post(f"/site-visits/{v['id']}/submit", json={})) == "visit_incomplete"
    _measure(visitor, v["id"])
    assert code(visitor.post(f"/site-visits/{v['id']}/submit", json={})) == "visit_incomplete"
    _photo(visitor, v["id"])
    ok(visitor.post(f"/site-visits/{v['id']}/submit", json={}))
    assert code(visitor.post(f"/site-visits/{v['id']}/measurements", json=room)) == "visit_not_started"


def test_declined_visit_needs_a_reason_and_returns_the_lead(team):
    owner, manager, visitor = team
    e = _enquiry(manager)
    v = _schedule(manager, e["id"], visitor)
    ok(visitor.post(f"/site-visits/{v['id']}/start", json={}))
    url = f"/site-visits/{v['id']}/client-decision"
    assert visitor.post(url, json={"decision": "declined"}).status_code == 422
    out = ok(visitor.post(url, json={"decision": "declined", "reason": "Wants to wait"}))
    assert out["status"] == "declined" and out["enquiry_status"] == "contacted"
    assert "site_visit.client_declined" in _kinds(owner)
    assert _schedule(manager, e["id"], visitor)["status"] == "scheduled"


def test_only_the_assigned_person_and_managers_can_open_a_visit(team, make_user):
    _, manager, visitor = team
    stranger, worker = make_user("designer"), make_user("worker")
    e, v, photo = _visited(manager, visitor)
    for path in (f"/site-visits/{v['id']}", f"/media/{photo['id']}/file"):
        assert stranger.get(path).status_code == 404
        assert visitor.get(path).status_code == 200
    assert stranger.get("/site-visits").json()["items"] == []
    assert stranger.post("/site-visits", json={"enquiry_id": e["id"], "assigned_user_id": str(stranger.user.id),
                                               "scheduled_at": "2030-01-01T10:00:00Z"}).status_code == 403
    v2 = _schedule(manager, _enquiry(manager)["id"], visitor)
    assert visitor.patch(f"/site-visits/{v2['id']}", json={"priority": "high"}).status_code == 403
    # Someone whose role does not include surveying cannot be given a visit.
    assert worker.user.id not in [x["id"] for x in ok(manager.get("/site-visits/assignees"))]
    _schedule(manager, _enquiry(manager)["id"], worker, status=422)


def test_reassigning_and_double_booking(team, make_user):
    _, manager, visitor = team
    other = make_user("designer")
    e = _enquiry(manager)
    v = _schedule(manager, e["id"], visitor)
    _schedule(manager, e["id"], other, status=409)
    ok(manager.patch(f"/site-visits/{v['id']}", json={"assigned_user_id": str(other.user.id)}))
    assert "site_visit.reassigned" in _kinds(visitor) and "site_visit.assigned" in _kinds(other)
    assert visitor.get(f"/site-visits/{v['id']}").status_code == 404
    ok(other.post(f"/site-visits/{v['id']}/start", json={}))
    assert manager.patch(f"/site-visits/{v['id']}", json={"priority": "high"}).status_code == 422


def test_stages_cannot_be_skipped(team):
    _, manager, visitor = team
    e = _enquiry(manager)
    url = f"/enquiries/{e['id']}/transition"
    assert manager.post(url, json={"to": "won"}).status_code == 422
    assert manager.post(url, json={"to": "site_visit_completed"}).status_code == 422
    assert manager.post(f"/enquiries/{e['id']}/convert", json={"title": "X"}).status_code == 409
    v = _schedule(manager, e["id"], visitor)
    assert manager.post(url, json={"to": "contacted"}).status_code == 422
    # Losing the lead also takes the visit off the assigned person's list.
    ok(manager.post(url, json={"to": "lost", "reason": "Chose another firm"}))
    assert ok(manager.get(f"/site-visits/{v['id']}"))["status"] == "cancelled"
    assert "site_visit.cancelled" in _kinds(visitor)


def test_cancelling_a_repeat_visit_keeps_the_lead_visited(team):
    owner, manager, visitor = team
    e, _, _ = _visited(manager, visitor, owner)
    again = _schedule(manager, e["id"], visitor)
    out = ok(manager.post(f"/site-visits/{again['id']}/cancel", json={"reason": "Not needed"}))
    assert out["enquiry_status"] == "site_visit_completed"


def test_lead_waits_until_the_visit_is_approved(team):
    owner, manager, visitor = team
    e, v, _ = _visited(manager, visitor)
    vid = v["id"]
    assert ok(manager.get(f"/enquiries/{e['id']}"))["status"] == "site_visit_review"
    assert owner.post(f"/enquiries/{e['id']}/quotation").status_code == 422
    assert vid in [i["id"] for i in ok(owner.get("/approvals"))]
    assert vid not in [i["id"] for i in ok(visitor.get("/approvals"))]
    assert "location not shared" in next(n for n in ok(owner.get("/notifications"))["items"] if n["kind"] == "site_visit.to_approve")["body"]
    # Neither the visitor nor a manager who is not an approver can wave it through while an administrator can.
    r = visitor.post(f"/site-visits/{vid}/approve")
    assert r.status_code == 403 and r.json()["error"]["code"] == "self_approval_forbidden"
    assert manager.post(f"/site-visits/{vid}/approve").status_code == 403

    assert owner.post(f"/site-visits/{vid}/return", json={"reason": ""}).status_code == 422
    back = ok(owner.post(f"/site-visits/{vid}/return", json={"reason": "Kitchen photo is missing"}))
    assert back["status"] == "in_progress" and back["review_note"] == "Kitchen photo is missing"
    assert "site_visit.returned" in _kinds(visitor)
    _photo(visitor, vid)
    ok(visitor.post(f"/site-visits/{vid}/submit", json={}))
    done = ok(owner.post(f"/site-visits/{vid}/approve"))
    assert done["status"] == "completed" and done["reviewer_name"] == owner.user.display_name
    assert "site_visit.approved" in _kinds(visitor)
    assert owner.post(f"/site-visits/{vid}/approve").status_code == 422
    ok(owner.post(f"/enquiries/{e['id']}/quotation"), 201)


def test_only_the_visitor_records_the_visit_and_their_location_is_kept(team):
    owner, manager, visitor = team
    v = _schedule(manager, _enquiry(manager)["id"], visitor)
    url = f"/site-visits/{v['id']}/start"
    for other in (owner, manager):
        assert other.post(url, json={}).status_code == 403
    assert visitor.post(url, json={"latitude": 17.4}).status_code == 422
    out = ok(visitor.post(url, json={"latitude": 17.4, "longitude": 78.4, "accuracy_m": 12}))
    assert (out["start_latitude"], out["start_longitude"], out["start_accuracy_m"]) == (17.4, 78.4, 12)


def test_an_administrator_approves_their_own_visit(make_user, db):
    from sqlalchemy import select, update

    from hyd.models import AuditEvent, User

    db.execute(update(User).values(is_active=False))
    db.commit()
    owner, manager = make_user("owner"), make_user("manager")
    e, v, _ = _visited(owner, owner)
    vid = v["id"]
    assert ok(owner.get(f"/site-visits/{vid}"))["can_approve"] is True
    assert next(x for x in ok(owner.get("/site-visits?status=submitted&limit=200"))["items"] if x["id"] == vid)["can_approve"] is True
    assert ok(owner.get(f"/enquiries/{e['id']}"))["site_visits"][0]["can_approve"] is True
    assert "site_visit.to_approve" in _kinds(owner)
    assert vid in [i["id"] for i in ok(owner.get("/approvals"))]
    assert vid not in [i["id"] for i in ok(owner.get("/approvals/sent"))]
    # A manager sees it waiting, but it is the administrator's to decide.
    assert ok(manager.get(f"/site-visits/{vid}"))["can_approve"] is False
    assert manager.post(f"/site-visits/{vid}/approve").status_code == 403
    assert ok(owner.post(f"/site-visits/{vid}/approve"))["status"] == "completed"
    entry = db.scalar(select(AuditEvent).where(AuditEvent.action == "site_visit.approved", AuditEvent.resource_id == vid))
    assert entry.summary["self_approved"] is True


def test_without_an_administrator_a_manager_approves_but_never_their_own(make_user, db):
    from sqlalchemy import update

    from hyd.models import User

    db.execute(update(User).values(is_active=False))
    db.commit()
    manager, other = make_user("manager"), make_user("manager")
    _, v, _ = _visited(manager, manager)
    assert manager.post(f"/site-visits/{v['id']}/approve").status_code == 403
    ok(other.post(f"/site-visits/{v['id']}/approve"))


@pytest.mark.parametrize("text,expected", [
    ("17.4401, 78.3489", (17.4401, 78.3489, None)),
    ("https://maps.google.com/?q=17.4401,78.3489", (17.4401, 78.3489, None)),
    ("https://www.google.com/maps/search/?api=1&query=17.4401%2C78.3489", (17.4401, 78.3489, None)),
    ("https://maps.apple.com/?ll=17.4401,78.3489&q=Site", (17.4401, 78.3489, None)),
    # The marked place wins over the centre of the screen.
    ("https://www.google.com/maps/place/Site/@17.1,78.1,17z/data=!3m1!4b1!4m6!3m5!1s0x0:0x0!8m2!3d17.4401!4d78.3489",
     (17.4401, 78.3489, None)),
    ("http://maps.app.goo.gl/AbC123", (None, None, "https://maps.app.goo.gl/AbC123")),
    ("  ", (None, None, None)),
])
def test_site_location_is_read_from_a_map_link(text, expected):
    from hyd.services.site_location import parse_location

    assert parse_location(text) == expected


@pytest.mark.parametrize("text", [
    "Madhapur", "95.0, 78.3", "javascript:alert(1)", "https://example.com/maps?q=17.4,78.3", "https://www.google.com/search?q=17.4,78.3",
    "https://maps.google.com@example.com/?q=17.4,78.3", "https://www.google.com/maps/@17.4,78.3,15z", "https://maps.google.com:bad/?q=1,2",
])
def test_other_text_is_not_accepted_as_a_site_location(team, text):
    e = _enquiry(team[1])
    r = team[1].put(f"/enquiries/{e['id']}/site-location", json={"location": text})
    assert r.status_code == 422 and r.json()["error"]["code"] == "site_location_invalid"


def test_directions_follow_the_lead_to_the_visitor_and_the_project(app, team):
    owner, manager, visitor = team
    e = _enquiry(manager, site_address="Plot 1, Test City")
    assert e["directions_url"].endswith("destination=Plot%201%2C%20Test%20City")
    v = _schedule(manager, e["id"], visitor, address=None)
    assert v["address"] == "Plot 1, Test City"
    url = f"/enquiries/{e['id']}/site-location"
    assert visitor.put(url, json={"location": "17.4, 78.3"}).status_code == 403
    ok(manager.put(url, json={"address": "Plot 2, Test City", "location": "https://maps.google.com/?q=17.4401,78.3489"}))

    pin = "https://www.google.com/maps/dir/?api=1&destination=17.4401,78.3489"
    seen = ok(visitor.get(f"/site-visits/{v['id']}"))
    assert (seen["directions_url"], seen["address"]) == (pin, "Plot 2, Test City")
    assert next(x for x in ok(visitor.get("/dashboard"))["my"]["todo"] if x["id"] == v["id"])["directions_url"] == pin

    ok(visitor.post(f"/site-visits/{v['id']}/start", json={}))
    ok(visitor.post(f"/site-visits/{v['id']}/client-decision", json={"decision": "accepted"}))
    _measure(visitor, v["id"])
    _photo(visitor, v["id"])
    ok(visitor.post(f"/site-visits/{v['id']}/submit", json={}))
    ok(owner.post(f"/site-visits/{v['id']}/approve"))
    win(app, owner, e["id"])
    pid = ok(manager.post(f"/enquiries/{e['id']}/convert", json={"title": "Sample home"}), 201)["project_id"]
    ok(manager.post(f"/projects/{pid}/members", json={"user_id": str(visitor.user.id)}), 201)
    project = ok(visitor.get(f"/projects/{pid}"))
    assert (project["directions_url"], project["site_address"]) == (pin, "Plot 2, Test City")
    assert visitor.put(f"/projects/{pid}/site-location", json={"location": ""}).status_code == 403
    ok(manager.put(f"/projects/{pid}/site-location", json={"location": "https://maps.app.goo.gl/AbC123"}))
    assert ok(visitor.get(f"/projects/{pid}"))["directions_url"] == "https://maps.app.goo.gl/AbC123"


def test_database_matches_the_models(db):
    from alembic.autogenerate import compare_metadata
    from alembic.migration import MigrationContext

    from hyd.db import Base

    diffs = compare_metadata(MigrationContext.configure(db.connection()), Base.metadata)
    assert [d for d in diffs if "site_visit" in str(d) or "error_events" in str(d) or d[0] in ("add_index", "remove_index")] == []


def test_enquiry_owner_defaults_to_the_creator(team, db):
    from hyd.models import Enquiry

    _, manager, visitor = team
    assert _enquiry(manager)["owner_user_id"] == str(manager.user.id)
    e = _enquiry(manager, owner_user_id=str(visitor.user.id))
    assert db.scalar(select(Enquiry.owner_user_id).where(Enquiry.id == e["id"])) == visitor.user.id
