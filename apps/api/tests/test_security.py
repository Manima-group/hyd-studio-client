"""Authentication, authorization scope, segregation of duties, client access and upload safety."""

import io
import uuid
from datetime import UTC, date, datetime

import pyotp
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import select

from hyd.models import AuditEvent
from tests.conftest import PASSWORD, Api, ok


# ---------------------------------------------------------------- staff authentication
def test_login_is_generic_and_locks_after_repeated_failures(app, make_user):
    u = make_user("worker", login=False)
    probe = Api(app)
    unknown = probe.login("nobody@example.com", "whatever-password")
    wrong = probe.login(u.user.email, "Wrong-Password-123")
    assert unknown.status_code == wrong.status_code == 401
    assert unknown.json()["error"]["message"] == wrong.json()["error"]["message"]
    for _ in range(4):
        probe.login(u.user.email, "Wrong-Password-123")
    assert probe.login(u.user.email).status_code == 429  # locked even with the right password


def test_unsafe_requests_need_csrf_and_session(app, make_user):
    owner = make_user("owner")
    assert owner.client.post("/api/v1/clients", json={"name": "No CSRF"}).status_code == 403
    assert TestClient(app).get("/api/v1/me").status_code == 401
    ok(owner.post("/auth/logout"))
    assert owner.get("/me").status_code == 401


def test_password_hash_and_tokens_never_serialized(make_user):
    owner = make_user("owner")
    users = ok(owner.get("/users"))
    body = str(users)
    assert "password_hash" not in body and "token_hash" not in body and "mfa_secret" not in body


def _two_step(api) -> pyotp.TOTP:
    totp = pyotp.TOTP(ok(api.post("/auth/mfa/setup"))["secret"])
    ok(api.post("/auth/mfa/enable", json={"code": totp.now()}))
    return totp


def _code(r, status) -> str:
    assert r.status_code == status, r.text
    return r.json()["error"]["code"]


def _wrong(totp) -> str:
    return "000000" if not totp.verify("000000", valid_window=2) else "111111"


def _done(db, user) -> list[str]:
    return list(db.scalars(select(AuditEvent.action).where(AuditEvent.resource_id == str(user.id))))


def test_turning_two_step_off_needs_the_password_and_a_code(app, make_user, db):
    u = make_user("worker")
    assert _code(u.post("/auth/mfa/disable", json={"current_password": PASSWORD, "code": "123456"}), 422) == "mfa_already_off"
    totp = _two_step(u)
    waiting = Api(app)  # signed in with the password only
    assert ok(waiting.login(u.user.email))["mfa_required"]
    good = {"current_password": PASSWORD, "code": totp.now()}
    assert _code(waiting.post("/auth/mfa/disable", json=good), 403) == "mfa_required"
    assert _code(u.post("/auth/mfa/disable", json={**good, "current_password": "Wrong-Password-123"}), 422) == "current_password_wrong"
    assert _code(u.post("/auth/mfa/disable", json={**good, "code": _wrong(totp)}), 422) == "invalid_mfa_code"
    assert ok(u.get("/me"))["mfa_enabled"]
    ok(u.post("/auth/mfa/disable", json=good))
    assert not ok(u.get("/me"))["mfa_enabled"]
    assert not ok(Api(app).login(u.user.email))["mfa_required"]
    done = _done(db, u.user)
    assert done.count("auth.mfa_disable_failed") == 2 and done.count("auth.mfa_disabled") == 1
    assert _two_step(u).secret != totp.secret  # it can be set up again, with a new key


def test_guessing_to_turn_two_step_off_locks(make_user):
    u = make_user("worker")
    totp = _two_step(u)
    for _ in range(5):
        u.post("/auth/mfa/disable", json={"current_password": PASSWORD, "code": _wrong(totp)})
    assert _code(u.post("/auth/mfa/disable", json={"current_password": PASSWORD, "code": totp.now()}), 429) == "account_locked"


def test_two_step_stays_on_where_the_settings_require_it(make_user):
    owner, worker = make_user("owner"), make_user("worker")
    mine, theirs = _two_step(owner), _two_step(worker)
    ok(owner.put("/settings/security.require_mfa_for_admins", json={"value": True}))
    try:
        assert ok(owner.get("/me"))["mfa_required"] and not ok(worker.get("/me"))["mfa_required"]
        assert _code(owner.post("/auth/mfa/disable", json={"current_password": PASSWORD, "code": mine.now()}), 403) == "mfa_must_stay_on"
        ok(worker.post("/auth/mfa/disable", json={"current_password": PASSWORD, "code": theirs.now()}))
    finally:
        ok(owner.put("/settings/security.require_mfa_for_admins", json={"value": False}))


def test_resetting_two_step_for_somebody_who_lost_their_phone(app, make_user, db):
    owner, second, admin, worker = make_user("owner"), make_user("owner"), make_user("admin"), make_user("worker")
    for who in (owner, second, worker):
        _two_step(who)
    path = f"/users/{worker.user.id}/reset-mfa"
    assert worker.post(path).status_code == 403
    assert _code(admin.post(f"/users/{second.user.id}/reset-mfa"), 403) == "owners_only"
    assert _code(owner.post(f"/users/{owner.user.id}/reset-mfa"), 403) == "mfa_reset_self"
    assert not ok(admin.post(path))["mfa_enabled"]
    assert worker.get("/me").status_code == 401  # the lost phone is signed out
    assert not ok(worker.login(worker.user.email))["mfa_required"]
    ok(worker.get("/me/sessions"))
    assert _code(admin.post(path), 422) == "mfa_already_off"
    ok(owner.post(f"/users/{second.user.id}/reset-mfa"))
    assert _done(db, worker.user).count("user.mfa_reset") == 1


# ---------------------------------------------------------------- authorization scope
def test_unassigned_staff_get_404_and_workers_cannot_see_finance(make_user, project):
    manager, worker, outsider = make_user("manager"), make_user("worker"), make_user("manager")
    pr = project(manager, worker)
    assert outsider.get(f"/projects/{pr.id}").status_code == 404
    assert worker.get(f"/projects/{pr.id}").status_code == 200
    assert worker.get(f"/projects/{pr.id}/finance-summary").status_code == 403
    assert worker.get(f"/projects/{pr.id}/invoices").status_code == 403
    listing = ok(outsider.get("/projects"))
    assert all(p["id"] != str(pr.id) for p in listing["items"])


def test_project_deny_override_wins(make_user, project):
    owner, manager = make_user("owner"), make_user("manager")
    pr = project(manager)
    ok(owner.post(f"/users/{manager.user.id}/overrides",
                  json={"permission": "projects.view", "effect": "deny", "project_id": str(pr.id),
                        "reason": "Test restriction"}), 201)
    assert manager.get(f"/projects/{pr.id}").status_code == 404


def test_multi_role_user_still_cannot_self_approve_bill(make_user, project):
    both = make_user("supervisor", "accounts", "owner")
    pr = project(both)
    b = ok(both.post(f"/projects/{pr.id}/bills", json={
        "vendor_name": "Test Hardware", "bill_number": "B-1", "bill_date": str(date.today()), "amount": 1500,
        "category": "material"}), 201)
    img = io.BytesIO()
    Image.new("RGB", (40, 40), "white").save(img, "PNG")
    ok(both.post(f"/bills/{b['id']}/original", files={"file": ("bill.png", img.getvalue(), "image/png")}))
    ok(both.post(f"/bills/{b['id']}/submit"))
    r = both.post(f"/bills/{b['id']}/verify")
    assert r.status_code == 403 and r.json()["error"]["code"] == "self_approval_forbidden"


def test_duplicate_bill_is_flagged_not_discarded(make_user, project):
    sup = make_user("supervisor")
    pr = project(sup)
    body = {"vendor_name": "Test Timber", "bill_number": "INV-77", "bill_date": str(date.today()), "amount": 2400,
            "category": "material"}
    ok(sup.post(f"/projects/{pr.id}/bills", json=body), 201)
    second = ok(sup.post(f"/projects/{pr.id}/bills", json=body), 201)
    assert second["duplicate_flags"], second


# ---------------------------------------------------------------- client access
def _grant(owner, pid):
    g = ok(owner.post(f"/projects/{pid}/access-grants", json={"label": "Client (test)"}), 201)
    return g, g["access_url"].rsplit("/", 1)[1]


def test_portal_reveals_nothing_before_verification_and_locks(app, make_user, project):
    owner = make_user("owner")
    pr = project(owner, title="Confidential villa")
    g, token = _grant(owner, pr.id)
    anon = TestClient(app)
    r = anon.get("/api/v1/portal/project")
    assert r.status_code == 401 and "Confidential" not in r.text
    branding = ok(anon.get("/api/v1/public/branding"))
    assert "Confidential" not in str(branding)
    bad = anon.post("/api/v1/portal/verify", json={"token": token, "code": "WRONGCODE"})
    garbage = anon.post("/api/v1/portal/verify", json={"token": "x" * 40, "code": "WRONGCODE"})
    assert bad.status_code == garbage.status_code == 401
    assert bad.json()["error"]["message"] == garbage.json()["error"]["message"]
    for _ in range(4):
        anon.post("/api/v1/portal/verify", json={"token": token, "code": "WRONGCODE"})
    locked = anon.post("/api/v1/portal/verify", json={"token": token, "code": g["code"]})
    assert locked.status_code == 429
    ok(owner.post(f"/access-grants/{g['id']}/unlock"))
    ok(anon.post("/api/v1/portal/verify", json={"token": token, "code": g["code"]}))
    data = ok(anon.get("/api/v1/portal/project"))
    assert data["project"]["title"].startswith("Confidential villa")
    assert "contract_net" not in str(data) and "cost" not in str(data["project"])


def test_revoke_and_rotate_end_client_sessions(app, make_user, project):
    owner = make_user("owner")
    pr = project(owner)
    g, token = _grant(owner, pr.id)
    c = TestClient(app)
    ok(c.post("/api/v1/portal/verify", json={"token": token, "code": g["code"]}))
    rotated = ok(owner.post(f"/access-grants/{g['id']}/rotate", json={"rotate_link": False}))
    assert c.get("/api/v1/portal/project").status_code == 401
    assert c.post("/api/v1/portal/verify", json={"token": token, "code": g["code"]}).status_code == 401
    ok(c.post("/api/v1/portal/verify", json={"token": token, "code": rotated["code"]}))
    ok(owner.post(f"/access-grants/{g['id']}/revoke", json={"reason": "Suspected sharing"}))
    assert c.get("/api/v1/portal/project").status_code == 401


def test_client_cannot_read_unpublished_or_other_project_media(app, make_user, project):
    owner = make_user("owner")
    pr1, pr2 = project(owner), project(owner)
    img = io.BytesIO()
    Image.new("RGB", (64, 48), "gray").save(img, "JPEG")
    m1 = ok(owner.post(f"/projects/{pr1.id}/media", files={"file": ("a.jpg", img.getvalue(), "image/jpeg")},
                       data={"kind": "photo"}), 201)
    m2 = ok(owner.post(f"/projects/{pr2.id}/media", files={"file": ("b.jpg", img.getvalue(), "image/jpeg")},
                       data={"kind": "photo"}), 201)
    g, token = _grant(owner, pr1.id)
    c = TestClient(app)
    ok(c.post("/api/v1/portal/verify", json={"token": token, "code": g["code"]}))
    assert c.get(f"/api/v1/portal/media/{m1['id']}").status_code == 404  # not yet published
    pub = ok(owner.post(f"/projects/{pr1.id}/publications", json={"media_id": m1["id"], "kind": "photo"}), 201)
    ok(owner.post(f"/publications/{pub['id']}/publish", json={}))
    assert c.get(f"/api/v1/portal/media/{m1['id']}?variant=thumb").status_code == 200
    assert c.get(f"/api/v1/portal/media/{m2['id']}").status_code == 404
    assert len(ok(c.get("/api/v1/portal/updates"))) == 1


# ---------------------------------------------------------------- uploads
def test_upload_rejects_malware_and_disguised_files(make_user, project):
    owner = make_user("owner")
    pr = project(owner)
    eicar = b"X5O!P%@AP[4\\PZX54(P^)7CC)7}$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*"
    r = owner.post(f"/projects/{pr.id}/media", files={"file": ("x.jpg", eicar, "image/jpeg")}, data={"kind": "photo"})
    assert r.status_code == 422
    exe = b"MZ" + b"\x00" * 200
    r = owner.post(f"/projects/{pr.id}/media", files={"file": ("photo.jpg", exe, "image/jpeg")},
                   data={"kind": "photo"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "upload_type"


def test_uploaded_photo_has_location_metadata_stripped(make_user, project):
    owner = make_user("owner")
    pr = project(owner)
    img = Image.new("RGB", (80, 60), "blue")
    exif = Image.Exif()
    exif.get_ifd(0x8825).update({1: "N", 2: (17.0, 23.0, 0.0)})  # GPSInfo latitude
    buf = io.BytesIO()
    img.save(buf, "JPEG", exif=exif)
    m = ok(owner.post(f"/projects/{pr.id}/media", files={"file": ("gps.jpg", buf.getvalue(), "image/jpeg")},
                      data={"kind": "photo"}), 201)
    stored = owner.get(f"/media/{m['id']}/file")
    assert stored.status_code == 200
    assert not Image.open(io.BytesIO(stored.content)).getexif().get_ifd(0x8825)
    assert set(m["variants"]) == {"thumb", "web"}


# ---------------------------------------------------------------- attendance
def test_attendance_inside_passes_outside_creates_exception(make_user, project):
    manager, worker = make_user("manager"), make_user("worker")
    pr = project(manager, worker)
    ok(manager.post(f"/projects/{pr.id}/geofences", json={
        "label": "Site gate", "latitude": 17.385, "longitude": 78.4867, "radius_m": 150, "max_accuracy_m": 60,
        "max_age_seconds": 300}), 201)
    now = datetime.now(UTC).isoformat()
    key = uuid.uuid4().hex
    inside = ok(worker.post(f"/projects/{pr.id}/attendance/check-in", json={
        "idempotency_key": key, "permission": "granted", "latitude": 17.3851, "longitude": 78.4868,
        "accuracy_m": 15, "captured_at": now}))
    assert inside["passed"]
    # retry of the same tap returns the same event, not a duplicate
    again = ok(worker.post(f"/projects/{pr.id}/attendance/check-in", json={
        "idempotency_key": key, "permission": "granted", "latitude": 17.3851, "longitude": 78.4868,
        "accuracy_m": 15, "captured_at": now}))
    assert again["event_id"] == inside["event_id"]
    out = ok(worker.post(f"/projects/{pr.id}/attendance/check-out", json={
        "idempotency_key": uuid.uuid4().hex, "permission": "granted", "latitude": 17.40, "longitude": 78.4867,
        "accuracy_m": 15, "captured_at": datetime.now(UTC).isoformat()}))
    assert not out["passed"] and "outside_geofence" in out["reasons"]
    exceptions = ok(manager.get("/attendance/exceptions"))
    assert any(e["user_id"] == str(worker.user.id) for e in (exceptions["items"] if isinstance(exceptions, dict)
                                                             else exceptions))


def test_upload_fails_closed_when_configured_scanner_is_down(monkeypatch, db):
    from hyd.config import get_settings
    from hyd.core.errors import Validation
    from hyd.services import media

    monkeypatch.setattr(get_settings(), "clamav_host", "127.0.0.1")
    monkeypatch.setattr(get_settings(), "clamav_port", 9)  # discard port: nothing listens in tests
    assert media.scan(b"plain text") == "error"
    import pytest
    with pytest.raises(Validation) as exc:
        media.store_upload(db, data=b"%PDF-1.4\n%%EOF\n", filename="a.pdf", kind="document", project_id=None)
    assert exc.value.code == "upload_scan_unavailable"
