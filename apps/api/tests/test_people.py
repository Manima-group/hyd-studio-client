"""Several owners, administrators, and who may change whom."""

import uuid

import pytest

from tests.conftest import PASSWORD, Api, ok


def code(r, status=403) -> str:
    assert r.status_code == status, r.text
    return r.json()["error"]["code"]


@pytest.fixture
def unique_email():
    return lambda: f"new.{uuid.uuid4().hex[:10]}@example.com"


@pytest.fixture
def only(db):
    """Leaves the given people as the only owners, since the test database is shared, and puts the others back afterwards."""
    from sqlalchemy import select

    from hyd.models import Role, User, UserRole

    off = []

    def keep(*people):
        ids = {a.user.id for a in people}
        for u in db.scalars(select(User).join(UserRole, UserRole.user_id == User.id).join(Role, Role.id == UserRole.role_id)
                            .where(Role.key == "owner", UserRole.revoked_at.is_(None), User.is_active, User.id.not_in(ids))):
            u.is_active = False
            off.append(u)
        db.commit()

    yield keep
    for u in off:
        u.is_active = True
    db.commit()


def invite(by, email, *roles):
    return by.post("/users", json={"email": email, "display_name": "New Person", "role_keys": list(roles)})


def test_an_owner_adds_another_owner_who_has_the_same_access(app, make_user, unique_email):
    owner = make_user("owner")
    email = unique_email()
    new = ok(invite(owner, email, "owner"), 201)
    anon = Api(app)
    ok(anon.post("/auth/accept-invite", json={"token": new["invite_token"], "new_password": PASSWORD}))
    ok(anon.login(email))
    mine, theirs = ok(owner.get("/me")), ok(anon.get("/me"))
    assert theirs["roles"] == ["owner"]
    assert (theirs["permissions"], theirs["modules"]) == (mine["permissions"], mine["modules"])


def test_an_admin_creates_people_but_never_touches_an_owner(make_user, unique_email):
    owner, admin = make_user("owner"), make_user("admin")
    ok(invite(admin, unique_email(), "supervisor"), 201)
    colleague = ok(invite(admin, unique_email(), "admin"), 201)["user"]
    assert code(invite(admin, unique_email(), "owner")) == "owners_only"
    assert code(admin.put(f"/users/{colleague['id']}/roles", json={"role_keys": ["owner"]})) == "owners_only"
    assert code(admin.put(f"/users/{admin.user.id}/roles", json={"role_keys": ["owner"]})) == "owners_only"
    who = f"/users/{owner.user.id}"
    for r in (admin.patch(who, json={"is_active": False}), admin.put(f"{who}/roles", json={"role_keys": ["worker"]}),
              admin.post(f"{who}/reset-token"), admin.post(f"{who}/revoke-sessions"),
              admin.post(f"{who}/overrides", json={"permission": "admin.users", "effect": "deny"})):
        assert code(r) == "owners_only"
    ok(owner.get("/me"))
    ok(owner.patch(f"/users/{admin.user.id}", json={"is_active": False}))
    assert admin.get("/me").status_code == 401


def test_nobody_hands_out_access_they_do_not_have(make_user, unique_email):
    owner, manager = make_user("owner"), make_user("manager")
    ok(owner.post(f"/users/{manager.user.id}/overrides", json={"permission": "admin.users", "effect": "grant"}), 201)
    ok(invite(manager, unique_email(), "manager"), 201)
    assert code(invite(manager, unique_email(), "accounts")) == "beyond_own_access"
    me = f"/users/{manager.user.id}/overrides"
    assert code(manager.post(me, json={"permission": "costing.view", "effect": "grant"})) == "beyond_own_access"
    role = {"key": f"r{str(manager.user.id)[:8]}", "label": "Test role", "permissions": ["costing.view"]}
    assert code(manager.post("/roles", json=role)) == "beyond_own_access"
    roles = {r["key"]: r for r in ok(manager.get("/roles"))}
    wider = [*roles["manager"]["permissions"], "costing.view"]
    assert code(manager.patch(f"/roles/{roles['manager']['id']}", json={"permissions": wider})) == "beyond_own_access"
    assert code(owner.patch(f"/roles/{roles['owner']['id']}", json={"permissions": ["admin.users"]}), 422) == "owner_role_fixed"


def test_an_owner_who_can_sign_in_always_remains(make_user, only, unique_email):
    first, second = make_user("owner"), make_user("owner")
    make_user("admin")  # an administrator does not count
    only(first, second)
    ok(first.put(f"/users/{second.user.id}/roles", json={"role_keys": ["manager"]}))
    # Somebody invited, who has not chosen a password yet, does not count either.
    ok(invite(first, unique_email(), "owner"), 201)
    me = f"/users/{first.user.id}"
    assert code(first.patch(me, json={"is_active": False}), 422) == "last_admin"
    assert code(first.put(f"{me}/roles", json={"role_keys": ["admin"]}), 422) == "last_admin"
    assert code(first.post(f"{me}/overrides", json={"permission": "admin.users", "effect": "deny"}), 422) == "last_admin"
    period = {"user_id": str(first.user.id), "reason": "Checking", "starts_on": "2026-01-01", "ends_on": "2026-01-02"}
    assert code(first.post("/support-access", json=period), 422) == "support_not_for_owners"
    ok(first.put(f"/users/{second.user.id}/roles", json={"role_keys": ["owner"]}))
    ok(second.patch(me, json={"is_active": False}))


def test_switching_a_person_off_ends_their_links_too(app, make_user, unique_email):
    owner, worker = make_user("owner"), make_user("worker")
    new = ok(invite(owner, unique_email(), "worker"), 201)
    reset = ok(owner.post(f"/users/{worker.user.id}/reset-token"))["reset_token"]
    ok(owner.patch(f"/users/{new['user']['id']}", json={"is_active": False}))
    ok(owner.patch(f"/users/{worker.user.id}", json={"is_active": False}))
    anon = Api(app)
    body = {"new_password": PASSWORD}
    assert code(anon.post("/auth/accept-invite", json={"token": new["invite_token"], **body}), 400) == "invalid_token"
    assert code(anon.post("/auth/reset-password", json={"token": reset, **body}), 400) == "invalid_token"


def test_two_owners_share_the_approvals_and_one_decision_settles_it(make_user, project):
    first, second, site = make_user("owner"), make_user("owner"), make_user("supervisor")
    pr = project(first, site)
    mr = ok(site.post(f"/projects/{pr.id}/material-requests", json={"reason": "Wardrobe", "lines": [
        {"description": "Plywood", "quantity": 4, "unit": "sheet"}]}), 201)

    def waiting(who):
        return [i for i in ok(who.get("/approvals")) if i["id"] == mr["id"]]

    assert waiting(first) and waiting(second)
    for who in (first, second):
        assert any(mr["id"] in (n.get("link") or "") for n in ok(who.get("/notifications?limit=100"))["items"])
    ok(second.post(f"/material-requests/{mr['id']}/decision", json={"decision": "approve", "need_verified": True}))
    assert not waiting(first) and not waiting(second)
    assert first.post(f"/material-requests/{mr['id']}/decision", json={"decision": "approve", "need_verified": True}).status_code in (409, 422)


def test_nothing_waits_for_an_owner_who_has_not_joined(make_user, project, only, unique_email, db):
    owner = make_user("owner")
    only(owner)
    ok(invite(owner, unique_email(), "owner"), 201)
    pr = project(owner)
    mr = ok(owner.post(f"/projects/{pr.id}/material-requests", json={"reason": "Own need", "lines": [
        {"description": "Glue", "quantity": 1, "unit": "kg"}]}), 201)
    from hyd.models import MaterialRequest, User
    from hyd.services.material_requests import request_approvers

    deciders = request_approvers(db, db.get(MaterialRequest, uuid.UUID(mr["id"])))
    assert deciders and all(db.get(User, uid).password_hash for uid in deciders)
