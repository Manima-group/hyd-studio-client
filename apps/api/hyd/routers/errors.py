"""The list of unexpected errors for developers, and the reports that browsers send to it."""

import re
import time
import uuid
from collections import deque

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from hyd.core.bulk import names_of
from hyd.core.common import PageParams, page_params, paginate
from hyd.core.deps import Principal, audit, get_or_404, principal
from hyd.core.observe import record_error
from hyd.core.serialize import dump
from hyd.db import get_db, utcnow
from hyd.models import ErrorEvent

router = APIRouter(tags=["errors"])


@router.get("/errors")
def list_errors(open_only: bool = True, reference: str | None = None, params: PageParams = Depends(page_params),
                p: Principal = Depends(principal), db: Session = Depends(get_db)):
    """One row per cause, the most recent first. ``reference`` is the number a person read out from their screen."""
    p.require("admin.audit")
    stmt = select(ErrorEvent).order_by(ErrorEvent.last_seen_at.desc())
    if reference:
        stmt = stmt.where(ErrorEvent.last_reference.startswith(reference.strip().lower(), autoescape=True))
    elif open_only:
        stmt = stmt.where(ErrorEvent.resolved_at.is_(None))

    def out(rows):
        names = names_of(db, (e.last_user_id for e in rows))
        return [dump(e, last_user_name=names.get(e.last_user_id)) for e in rows]

    return paginate(db, stmt, params, bulk=out)


@router.post("/errors/{eid}/resolve")
def resolve_error(eid: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    """Marked as fixed. It comes back by itself when it happens again."""
    authority = p.require("admin.audit")
    e = get_or_404(db, ErrorEvent, eid, "Error")
    e.resolved_at = utcnow()
    audit(db, "error.resolved", "error_event", e.id, actor=p, authority=authority, place=e.place)
    db.commit()
    return dump(e)


class BrowserError(BaseModel):
    kind: str = Field(max_length=120)
    message: str = Field(max_length=2000)
    stack: str = Field(default="", max_length=10_000)
    path: str = Field(default="", max_length=300)


REPORTS_PER_MINUTE = 30  # for each API process; the endpoint is open, because the sign-in page can fail too
_recent: deque[float] = deque()
_IDS = re.compile(r"[0-9a-f]{8}-[0-9a-f-]{27}")


def _public_path(path: str) -> str:
    """Without ids and query, and never with the token of a client's private link."""
    path = path.split("?")[0].split("#")[0]
    return "/p/:token" if path.startswith("/p/") else _IDS.sub(":id", path)


@router.post("/client-errors", status_code=202)
def report_browser_error(body: BrowserError, request: Request):
    now = time.monotonic()
    while _recent and now - _recent[0] > 60:
        _recent.popleft()
    if len(_recent) >= REPORTS_PER_MINUTE:
        return {"recorded": False}
    _recent.append(now)
    first = next((ln.strip() for ln in body.stack.splitlines() if ".js" in ln), "browser")
    agent = (request.headers.get("user-agent") or "")[:200]
    record_error(source="browser", kind=body.kind, message=body.message, place=first, path=_public_path(body.path),
                 trace=f"{body.stack}\n\nBrowser: {agent}", cause=f"browser|{body.kind}|{body.message}|{first}")
    return {"recorded": True}
