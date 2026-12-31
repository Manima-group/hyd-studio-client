"""Redis-backed background jobs (RQ) with retry limits; failed jobs stay in RQ's failed registry for review.

``HYD_JOBS_INLINE=true`` runs jobs synchronously (tests and single-process development).
"""

from __future__ import annotations

import importlib
import logging

from hyd.config import get_settings
from hyd.core.observe import correlation_id, record_exception, setup_logging

log = logging.getLogger("hyd.jobs")


def _resolve(path: str):
    module, func = path.split(":")
    return getattr(importlib.import_module(module), func)


def enqueue(path: str, *args) -> None:
    s = get_settings()
    if s.jobs_inline:
        try:
            _resolve(path)(*args)
        except Exception as exc:  # job failures never break the request
            log.exception("inline_job_failed", extra={"job": path})
            record_exception(exc, source="job", path=path)
        return
    from redis import Redis
    from rq import Queue, Retry

    q = Queue("hyd", connection=Redis.from_url(s.redis_url))
    q.enqueue(path.replace(":", "."), *args, retry=Retry(max=3, interval=[10, 60, 300]),
              job_timeout=s.job_timeout_seconds, failure_ttl=7 * 24 * 3600, meta={"reference": correlation_id.get()})


def _failed(job, _kind, exc, _tb) -> bool:
    """Runs for every failed try. The job keeps the reference of the request that started it."""
    token = correlation_id.set(job.meta.get("reference", "-"))
    try:
        log.error("job_failed", exc_info=exc, extra={"job": job.func_name, "tries_left": job.retries_left})
        record_exception(exc, source="job", path=job.func_name)
    finally:
        correlation_id.reset(token)
    return True  # then RQ keeps the job in its failed list as well


def run_worker() -> None:
    from redis import Redis
    from rq import Worker

    s = get_settings()
    setup_logging()
    Worker(["hyd"], connection=Redis.from_url(s.redis_url), exception_handlers=[_failed]).work(with_scheduler=True)


def enqueue_after_commit(db, path: str, *args) -> None:
    """Enqueue only once the current transaction commits, so a worker never sees missing rows."""
    from sqlalchemy import event

    event.listen(db, "after_commit", lambda _session: enqueue(path, *args), once=True)
