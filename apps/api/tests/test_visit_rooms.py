"""Each room of a site visit holds its own measurements, in the unit they were taken in, and its own photos."""

import uuid

import pytest

from tests.conftest import ok
from tests.test_enquiry_flow import _enquiry, _png, _schedule


@pytest.fixture
def on_site(make_user):
    manager, visitor = make_user("manager"), make_user("supervisor")
    e = _enquiry(manager)
    vid = _schedule(manager, e["id"], visitor)["id"]
    ok(visitor.post(f"/site-visits/{vid}/start", json={}))
    ok(visitor.post(f"/site-visits/{vid}/client-decision", json={"decision": "accepted"}))
    return manager, visitor, vid, e["id"]


def _room(api, vid, name="Kitchen", **size):
    size = size or {"length_ft": 12, "width_ft": 10}
    return ok(api.post(f"/site-visits/{vid}/measurements", json={"room_name": name, "room_type": "kitchen", **size}), 201)


def _photo(api, vid, room=None, status=201):
    return ok(api.post(f"/site-visits/{vid}/photos", files={"file": ("a.png", _png(), "image/png")},
                       data={"measurement_id": room} if room else {}), status)


@pytest.mark.parametrize(("unit", "length", "width", "sqft"), [
    ("yd", 4, 3, 108), ("in", 144, 120, 120), ("m", 4, 3, 129.17), ("cm", 400, 300, 129.17)])
def test_a_room_can_be_measured_in_any_unit(on_site, unit, length, width, sqft):
    _, visitor, vid, _ = on_site
    r = _room(visitor, vid, unit=unit, length=length, width=width)["measurements"][0]
    assert r["unit"] == unit and float(r["area_sqft"]) == pytest.approx(sqft, abs=0.01)


def test_sizes_are_checked_in_every_unit(on_site):
    _, visitor, vid, _ = on_site
    for bad in ({"unit": "m", "length": 4}, {"unit": "m", "length": 400, "width": 3}, {"unit": "yd", "length_ft": 4, "width_ft": 3},
                {"unit": "acre", "length": 1, "width": 1}, {"length_ft": 5}):
        assert visitor.post(f"/site-visits/{vid}/measurements", json={"room_name": "Hall", **bad}).status_code == 422, bad


def test_photos_belong_to_a_room_and_can_be_moved(on_site):
    manager, visitor, vid, _ = on_site
    kitchen, hall = (_room(visitor, vid, n)["measurement_id"] for n in ("Kitchen", "Hall"))
    a, b = _photo(visitor, vid, kitchen), _photo(visitor, vid)
    assert (a["visit_room_id"], b["visit_room_id"]) == (kitchen, None)
    moved = ok(visitor.put(f"/site-visits/{vid}/photos/{b['id']}", json={"caption": "Window wall", "measurement_id": hall}))
    assert {(x["caption"], x["visit_room_id"]) for x in moved["photos"]} == {(None, kitchen), ("Window wall", hall)}
    _photo(visitor, vid, str(uuid.uuid4()), status=404)
    assert manager.put(f"/site-visits/{vid}/photos/{b['id']}", json={}).status_code == 403
    left = ok(visitor.post(f"/site-visits/{vid}/measurements/{hall}/delete"))
    assert len(left["photos"]) == 2 and {x["visit_room_id"] for x in left["photos"]} == {kitchen, None}


def test_a_room_can_be_corrected_until_it_is_sent(on_site):
    manager, visitor, vid, _ = on_site
    room = _room(visitor, vid)["measurement_id"]
    path = f"/site-visits/{vid}/measurements/{room}"
    new = {"room_name": "Kitchen and utility", "unit": "m", "length": 5, "width": 4}
    r = ok(visitor.put(path, json=new))["measurements"][0]
    assert r["room_name"] == new["room_name"] and float(r["area_sqft"]) == pytest.approx(215.28, abs=0.01)
    assert manager.put(path, json=new).status_code == 403
    _photo(visitor, vid, room)
    ok(visitor.post(f"/site-visits/{vid}/submit", json={}))
    assert visitor.put(path, json=new).status_code == 422


def test_room_photos_reach_the_approver_and_the_project(on_site, make_user):
    manager, visitor, vid, eid = on_site
    owner = make_user("owner")
    _photo(visitor, vid, _room(visitor, vid)["measurement_id"])
    ok(visitor.post(f"/site-visits/{vid}/submit", json={}))
    assert [m["room_name"] for m in ok(owner.get(f"/review/site_visit/{vid}"))["media"]] == ["Kitchen"]
    ok(owner.post(f"/site-visits/{vid}/approve"))
    ok(manager.post(f"/enquiries/{eid}/transition", json={"to": "won"}))
    pid = ok(manager.post(f"/enquiries/{eid}/convert", json={"title": "Flat"}), 201)["project_id"]
    room = ok(owner.get(f"/projects/{pid}/rooms"))[0]
    assert [m["room_id"] for m in ok(owner.get(f"/projects/{pid}/media?kind=photo&room_id={room['id']}"))["items"]] == [room["id"]]
