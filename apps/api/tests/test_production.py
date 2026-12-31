"""Behaviour that only matters under production load or on production storage."""

import asyncio
import io
import re
import uuid
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from hyd.cli import invite_admin
from hyd.config import get_settings
from hyd.core.limits import ConcurrencyLimit
from hyd.db import get_engine
from hyd.main import create_app
from hyd.models import User
from hyd.services import backups

from .conftest import PASSWORD


def test_requests_beyond_the_limit_wait_and_health_does_not():
    running = peak = 0

    async def app(scope, receive, send):
        nonlocal running, peak
        if scope["path"] == "/health":
            return
        running += 1
        peak = max(peak, running)
        await asyncio.sleep(0.01)
        running -= 1
        if scope["path"] == "/fails":
            raise ValueError

    async def go():
        limited = ConcurrencyLimit(app, limit=2)

        async def call(path):
            await limited({"type": "http", "path": path}, None, None)

        results = await asyncio.gather(*[call("/fails" if i % 3 == 0 else "/x") for i in range(9)],
                                       return_exceptions=True)
        busy = [asyncio.create_task(call("/x")) for _ in range(4)]
        await asyncio.sleep(0)
        await asyncio.wait_for(call("/health"), 0.005)
        await asyncio.gather(*busy)
        return results

    results = asyncio.run(go())
    assert peak == 2
    assert sum(isinstance(r, ValueError) for r in results) == 3  # a failing request gives its slot back


def test_limit_matches_the_database_pool():
    s = get_settings()
    limit = next(m for m in create_app().user_middleware if m.cls is ConcurrencyLimit)
    assert limit.kwargs["limit"] == s.db_pool_size + s.db_max_overflow
    assert get_engine().pool.size() == s.db_pool_size


class FakeS3:
    def __init__(self):
        self.objects = {}

    def put_object(self, Bucket, Key, Body, **_):  # noqa: N803 - boto3 argument names
        self.objects[Key] = Body

    def get_object(self, Bucket, Key):  # noqa: N803
        data = self.objects[Key]

        class Body:
            def iter_chunks(self, size):
                return (data[i:i + size] for i in range(0, len(data), size))

        return {"Body": Body()}

    def get_paginator(self, _):
        fake = self

        class P:
            def paginate(self, Bucket, Prefix):  # noqa: N803
                return [{"Contents": [{"Key": k} for k in fake.objects if k.startswith(Prefix)]}]

        return P()


@pytest.fixture
def s3(monkeypatch):
    fake = FakeS3()
    monkeypatch.setattr(get_settings(), "backup_bucket", "test-backups")
    monkeypatch.setattr(backups, "S3Storage", lambda: type("S", (), {"client": fake})())
    return fake


def test_backup_round_trip_uses_the_newest(s3):
    s3.objects["db/hyd-2020-01-01T000000.dump"] = b"PGDMP old"
    key = backups.upload(io.BytesIO(b"PGDMP new"))
    assert re.fullmatch(r"db/hyd-\d{4}-\d\d-\d\dT\d{6}\.dump", key) and str(datetime.now().year) in key
    out = io.BytesIO()
    assert backups.download(out) == key and out.getvalue() == b"PGDMP new"
    out = io.BytesIO()
    backups.download(out, "db/hyd-2020-01-01T000000.dump")
    assert out.getvalue() == b"PGDMP old"


def test_a_failed_dump_is_not_stored_as_a_backup(s3):
    with pytest.raises(SystemExit):
        backups.upload(io.BytesIO(b""))
    assert not s3.objects


def test_first_administrator_link_sets_a_password_once(app, db, make_user):
    make_user("owner")
    with pytest.raises(SystemExit):  # never adds an administrator to a system already in use
        invite_admin(db, "someone@example.com", "Someone")
    waiting = User(email=f"{uuid.uuid4().hex}@example.com", display_name="First Owner")
    db.add(waiting)
    db.commit()
    first = invite_admin(db, waiting.email, waiting.display_name)
    link = invite_admin(db, waiting.email.upper(), waiting.display_name)  # asking again replaces the link
    assert link.startswith(get_settings().allowed_origins[0] + "/accept-invite?token=")

    def accept(url):
        body = {"token": url.split("token=")[1], "new_password": PASSWORD}
        return TestClient(app).post("/api/v1/auth/accept-invite", json=body).status_code

    assert [accept(first), accept(link), accept(link)] == [400, 200, 400]
    db.expire_all()
    with pytest.raises(SystemExit):
        invite_admin(db, waiting.email, waiting.display_name)
