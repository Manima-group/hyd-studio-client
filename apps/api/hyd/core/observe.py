"""Finding out what happened: request logs, timings, and a list of errors grouped by cause.

- Every request has a reference (``x-correlation-id``). It is in the response, in every log line written while the
  request ran, in the audit trail, on the background jobs it started, and on the error message the person sees.
- One log line per request: who, what, how long, how many queries. Slow and failed ones stand out by level.
- An unexpected error is also stored in ``error_events``, one row per place in the code, with a count and the last trace.
  Administrators read them at /errors in the app. See docs/runbooks/debugging.md.
"""

from __future__ import annotations

import hashlib
import json
import logging
import sys
import time
import traceback
import uuid
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import event, func, select
from sqlalchemy.dialects.postgresql import insert

from hyd.config import get_settings

log = logging.getLogger("hyd.request")
correlation_id: ContextVar[str] = ContextVar("correlation_id", default="-")
SOURCE_ROOT = Path(__file__).resolve().parent.parent
MAX_CAUSES = 2000  # rows in error_events; beyond this only known errors are counted
_PLAIN = set(logging.LogRecord("", 0, "", 0, "", (), None).__dict__) | {"message", "asctime", "taskName", "color_message"}


@dataclass
class Trace:
    """What one request has cost so far. Shared with the worker thread that runs the endpoint."""

    user_id: uuid.UUID | None = None
    queries: int = 0
    db_seconds: float = 0.0


current: ContextVar[Trace | None] = ContextVar("trace", default=None)


# ---------------------------------------------------------------- logging
class JsonFormatter(logging.Formatter):
    """One JSON object per line, so that ``docker compose logs`` can be searched by reference, path or person."""

    def format(self, record: logging.LogRecord) -> str:
        out = {"time": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
               "level": record.levelname, "logger": record.name, "message": record.getMessage(),
               "reference": correlation_id.get()}
        out |= {k: v for k, v in record.__dict__.items() if k not in _PLAIN}
        if record.exc_info:
            out["trace"] = self.formatException(record.exc_info)
        return json.dumps(out, default=str, ensure_ascii=False)


class TextFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        extra = " ".join(f"{k}={v}" for k, v in record.__dict__.items() if k not in _PLAIN)
        return f"{super().format(record)} [{correlation_id.get()[:8]}] {extra}".rstrip()


def setup_logging() -> None:
    s = get_settings()
    handler = logging.StreamHandler(sys.stdout)
    as_json = s.log_format == "json" or (s.log_format == "auto" and s.environment in ("staging", "production"))
    handler.setFormatter(JsonFormatter() if as_json else TextFormatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    root = logging.getLogger()
    root.handlers, root.level = [handler], logging.INFO
    logging.getLogger("uvicorn.access").disabled = True  # replaced by the request line below


def watch_queries(engine) -> None:
    @event.listens_for(engine, "before_cursor_execute")
    def before(conn, *_):
        conn.info["started"] = time.perf_counter()

    @event.listens_for(engine, "after_cursor_execute")
    def after(conn, *_):
        if (t := current.get()) is not None:
            t.queries += 1
            t.db_seconds += time.perf_counter() - conn.info["started"]


# ---------------------------------------------------------------- errors
def _place(exc: BaseException) -> str:
    """The line of our own code that failed: the deepest frame inside the ``hyd`` package."""
    frames = traceback.extract_tb(exc.__traceback__)
    ours = [f for f in frames if Path(f.filename).is_relative_to(SOURCE_ROOT)] or frames
    if not ours:
        return "unknown"
    f = ours[-1]
    name = Path(f.filename)
    name = name.relative_to(SOURCE_ROOT.parent) if name.is_relative_to(SOURCE_ROOT) else name
    return f"{name}:{f.lineno} in {f.name}"


def record_error(*, source: str, kind: str, message: str, place: str, trace: str, path: str | None = None,
                 cause: str | None = None) -> None:
    """Add to the list of errors. Never raises: a failure to record must not hide the error itself."""
    from hyd.db import session_factory, utcnow
    from hyd.models import ErrorEvent

    fingerprint = hashlib.sha256((cause or f"{source}|{kind}|{place}").encode()).hexdigest()
    now, t = utcnow(), current.get()
    row = {"message": message[:2000], "place": place[:300], "trace": trace[-20_000:], "path": (path or "")[:300] or None,
           "last_seen_at": now, "last_reference": correlation_id.get()[:64], "last_user_id": t.user_id if t else None,
           "release": get_settings().release or None}
    try:
        with session_factory()() as db:
            known = db.scalar(select(ErrorEvent.id).where(ErrorEvent.fingerprint == fingerprint))
            if known is None and db.scalar(select(func.count()).select_from(ErrorEvent)) >= MAX_CAUSES:
                return
            stmt = insert(ErrorEvent).values(id=uuid.uuid4(), fingerprint=fingerprint, source=source, kind=kind[:120], count=1,
                                             created_at=now, updated_at=now, row_version=1, **row)
            db.execute(stmt.on_conflict_do_update(index_elements=["fingerprint"], set_={
                **row, "count": ErrorEvent.count + 1, "resolved_at": None, "updated_at": now}))
            db.commit()
    except Exception:  # noqa: BLE001 - see above; the log line still has everything
        log.exception("error_not_recorded")


def record_exception(exc: BaseException, *, source: str, path: str | None = None) -> None:
    record_error(source=source, kind=type(exc).__name__, message=str(exc), place=_place(exc), path=path,
                 trace="".join(traceback.format_exception(exc)))


# ---------------------------------------------------------------- the middleware
def reference_from(raw: str | None) -> str:
    if raw and len(raw) <= 64 and all(c.isalnum() or c == "-" for c in raw):
        return raw
    return uuid.uuid4().hex


class Observe:
    """Outermost: gives the request its reference, answers unexpected errors, adds headers and writes the request line."""

    def __init__(self, app, headers: dict[str, str], on_error, slow_ms: int):
        self.app, self.on_error, self.slow_ms = app, on_error, slow_ms
        self.headers = [(k.lower().encode(), v.encode()) for k, v in headers.items()]

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        given = dict(scope["headers"]).get(b"x-correlation-id", b"").decode("latin-1")
        ref, trace, started, status = reference_from(given), Trace(), time.perf_counter(), 0
        ref_token, trace_token = correlation_id.set(ref), current.set(trace)

        async def observed_send(message):
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                have = {k.lower() for k, _ in message["headers"]}
                timing = (f"app;dur={(time.perf_counter() - started) * 1000:.0f}, "
                          f"db;dur={trace.db_seconds * 1000:.0f};desc=\"{trace.queries} queries\"")
                extra = [*self.headers, (b"x-correlation-id", ref.encode()), (b"server-timing", timing.encode())]
                if scope["path"].startswith("/api/"):
                    extra.append((b"cache-control", b"no-store"))
                message = {**message, "headers": [*message["headers"], *(h for h in extra if h[0] not in have)]}
            await send(message)

        try:
            try:
                await self.app(scope, receive, observed_send)
            except Exception as exc:  # noqa: BLE001 - the last stop for every unexpected error
                route = _route(scope)
                log.error("unhandled_error", exc_info=exc, extra={"path": route})
                await _in_thread(record_exception, exc, source="api", path=route)
                if status:  # the answer had already begun, so the server must close the connection
                    raise
                await self.on_error()(scope, receive, observed_send)
            self._line(scope, status, trace, started)
        finally:
            current.reset(trace_token)
            correlation_id.reset(ref_token)

    def _line(self, scope, status: int, trace: Trace, started: float) -> None:
        if scope["path"] in ("/health", "/ready"):
            return
        ms = (time.perf_counter() - started) * 1000
        slow = ms >= self.slow_ms
        level = logging.ERROR if status >= 500 else logging.WARNING if slow else logging.INFO
        log.log(level, "slow_request" if slow else "request", extra={
            "method": scope["method"], "path": _route(scope), "status": status, "ms": round(ms),
            "db_ms": round(trace.db_seconds * 1000), "queries": trace.queries,
            "user": str(trace.user_id) if trace.user_id else None})


def _route(scope) -> str:
    """The route with its placeholders, so that the same screens group together and no link token is ever logged."""
    route = scope.get("route")
    return f"{scope.get('root_path', '')}{route.path}" if route is not None and hasattr(route, "path") else "(no route)"


async def _in_thread(fn, *args, **kw):
    from starlette.concurrency import run_in_threadpool

    await run_in_threadpool(fn, *args, **kw)
