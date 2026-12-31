"""Database backups in a separate private bucket. The dump itself comes from ``pg_dump -Fc`` on stdin."""

from __future__ import annotations

from datetime import datetime
from typing import BinaryIO
from zoneinfo import ZoneInfo

from hyd.config import get_settings
from hyd.services.storage import S3Storage

PREFIX = "db/"
MAGIC = b"PGDMP"  # every pg_dump custom-format file starts with this


def _bucket() -> str:
    bucket = get_settings().backup_bucket
    if not bucket:
        raise SystemExit("Set HYD_BACKUP_BUCKET to the private bucket for database backups")
    return bucket


def upload(stream: BinaryIO) -> str:
    """Store one dump and return its key. Refuses empty or truncated-at-start input (a failed pg_dump)."""
    bucket = _bucket()
    data = stream.read()
    if not data.startswith(MAGIC):
        raise SystemExit("Not a PostgreSQL custom-format dump; nothing was uploaded")
    key = f"{PREFIX}hyd-{datetime.now(ZoneInfo(get_settings().timezone)):%Y-%m-%dT%H%M%S}.dump"
    S3Storage().client.put_object(Bucket=bucket, Key=key, Body=data, ServerSideEncryption="AES256")
    return key


def download(out: BinaryIO, key: str | None = None) -> str:
    """Write the named dump, or the newest one, to ``out`` and return its key."""
    bucket, client = _bucket(), S3Storage().client
    if key is None:
        pages = client.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=PREFIX)
        keys = [o["Key"] for page in pages for o in page.get("Contents", [])]
        if not keys:
            raise SystemExit("No backups found")
        key = max(keys)  # names sort by time
    for chunk in client.get_object(Bucket=bucket, Key=key)["Body"].iter_chunks(1024 * 1024):
        out.write(chunk)
    return key
