"""Test harness: a real PostgreSQL database migrated with Alembic, inline jobs and local private storage.

Every identity and record here is synthetic (``@example.com`` addresses, neutral role labels).
"""

from __future__ import annotations

import os
import secrets
import tempfile
import uuid
from datetime import date, timedelta
from pathlib import Path

os.environ.setdefault("HYD_DATABASE_URL", os.environ.get(
    "TEST_DATABASE_URL", "postgresql+psycopg://hyd:hyd@localhost:5432/hyd_test"))
os.environ["HYD_SECRET_KEY"] = secrets.token_urlsafe(48)
os.environ["HYD_ENVIRONMENT"] = "test"
os.environ["HYD_JOBS_INLINE"] = "true"
os.environ["HYD_STORAGE_BACKEND"] = "local"
os.environ["HYD_LOCAL_STORAGE_DIR"] = tempfile.mkdtemp(prefix="hyd-test-storage-")
os.environ["HYD_COOKIE_SECURE"] = "false"
os.environ["HYD_PORTAL_BASE_URL"] = "http://testserver/p"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine, select, text  # noqa: E402

from hyd.cli import MIGRATIONS_DIR, seed_config  # noqa: E402
from hyd.config import get_settings  # noqa: E402
from hyd.core.security import hash_password  # noqa: E402
from hyd.db import reset_engine, session_factory  # noqa: E402

PASSWORD = "Synthetic-Test-Pass-42"


def _migrate() -> None:
    from alembic import command
    from alembic.config import Config

    url = get_settings().database_url
    eng = create_engine(url, isolation_level="AUTOCOMMIT")
    with eng.connect() as c:
        c.execute(text("DROP SCHEMA public CASCADE"))
        c.execute(text("CREATE SCHEMA public"))
    eng.dispose()
    cfg = Config()
    cfg.set_main_option("script_location", str(MIGRATIONS_DIR))
    command.upgrade(cfg, "head")


@pytest.fixture(scope="session", autouse=True)
def database():
    get_settings.cache_clear()
    reset_engine()
    _migrate()
    db = session_factory()()
    seed_config(db)
    from hyd.models import Organization

    if db.scalar(select(Organization)) is None:
        db.add(Organization(legal_name="Example Interiors Pvt Ltd (test)", display_name="Example Interiors",
                            address="1 Test Street, Test City", phone="+91 00000 00000", email="office@example.com"))
        db.commit()
    db.close()
    yield


@pytest.fixture
def db():
    s = session_factory()()
    yield s
    s.close()


@pytest.fixture(scope="session")
def app():
    from hyd.main import create_app

    return create_app()


class Api:
    """A signed-in staff browser: cookie jar + CSRF header."""

    def __init__(self, app, user=None):
        self.client = TestClient(app)
        self.user = user
        self.csrf = ""

    def login(self, email: str, password: str = PASSWORD):
        r = self.client.post("/api/v1/auth/login", json={"email": email, "password": password})
        if r.status_code == 200:
            self.csrf = r.json()["csrf_token"]
        return r

    def _h(self, kw):
        h = dict(kw.pop("headers", {}) or {})
        h.setdefault("x-csrf-token", self.csrf)
        return h

    def get(self, url, **kw):
        return self.client.get("/api/v1" + url, **kw)

    def post(self, url, **kw):
        return self.client.post("/api/v1" + url, headers=self._h(kw), **kw)

    def put(self, url, **kw):
        return self.client.put("/api/v1" + url, headers=self._h(kw), **kw)

    def patch(self, url, **kw):
        return self.client.patch("/api/v1" + url, headers=self._h(kw), **kw)


def ok(r, status: int = 200):
    assert r.status_code == status, f"{r.status_code}: {r.text}"
    return r.json()


@pytest.fixture
def make_user(db, app):
    from hyd.models import Role, User, UserRole

    def _make(*roles: str, name: str | None = None, login: bool = True) -> Api:
        tag = uuid.uuid4().hex[:8]
        u = User(email=f"{'-'.join(roles) or 'user'}.{tag}@example.com",
                 display_name=name or f"Test {'/'.join(roles)} {tag}", password_hash=hash_password(PASSWORD))
        db.add(u)
        db.flush()
        for r in roles:
            db.add(UserRole(user_id=u.id, role_id=db.scalar(select(Role.id).where(Role.key == r))))
        db.commit()
        api = Api(app, u)
        if login:
            ok(api.login(u.email))
        return api

    return _make


@pytest.fixture
def project(db):
    """Create a project with a synthetic client; returns a callable that adds members."""
    from hyd.models import Client, Project, ProjectMember, Property

    def _make(*members: Api, title: str = "Test flat", status: str = "active"):
        tag = uuid.uuid4().hex[:6]
        c = Client(name=f"Test Client {tag}", phone="+91 00000 11111", preferred_language="en")
        db.add(c)
        db.flush()
        prop = Property(client_id=c.id, label="Test flat", address="Test site address")
        db.add(prop)
        db.flush()
        pr = Project(code=f"T-{tag}", title=f"{title} {tag}", client_id=c.id, property_id=prop.id, status=status,
                     start_date=date.today(), target_handover=date.today() + timedelta(days=60),
                     manager_user_id=members[0].user.id if members else None)
        db.add(pr)
        db.flush()
        for m in members:
            db.add(ProjectMember(project_id=pr.id, user_id=m.user.id, responsibility="test"))
        db.commit()
        return pr

    return _make


FIXTURES = Path(__file__).parent / "fixtures"
