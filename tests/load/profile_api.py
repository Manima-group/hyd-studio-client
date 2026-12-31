"""Time and query count of every read endpoint, one request at a time, against the seeded volume database.

    python tests/load/profile_api.py [--out before.json] [--explain]

A query count that grows with the number of rows on the page is a query per row: fix it before launch.
"""

import argparse
import json
import statistics
import time
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import event, select

from hyd.config import get_settings
from hyd.db import get_engine, session_factory
from hyd.main import create_app
from hyd.models import Enquiry, MediaAsset, Project, QuotationVersion, SiteVisit, Task


def targets(db) -> dict[str, list[str]]:
    pid = db.scalar(select(Project.id).where(Project.code.like("PRJ-V%"), Project.status == "active").order_by(Project.code.desc()))
    one = {
        "eid": db.scalar(select(Enquiry.id).where(Enquiry.status == "site_visit_review")),
        "vid": db.scalar(select(SiteVisit.id).where(SiteVisit.status == "submitted")),
        "tid": db.scalar(select(Task.id).where(Task.project_id == pid)),
        "qv": db.scalar(select(QuotationVersion.id).where(QuotationVersion.project_id == pid)),
        "mid": db.scalar(select(MediaAsset.id).where(MediaAsset.project_id == pid)),
    }
    project = [f"/projects/{pid}{x}" for x in (
        "", "/members", "/rooms", "/stages", "/tasks", "/progress", "/timeline", "/daily-reports", "/surveys", "/estimates",
        "/budgets", "/designs", "/change-orders", "/quotations", "/invoices", "/payments", "/bills", "/vendor-payments",
        "/finance-summary", "/expense-breakdown", "/media?kind=photo&limit=60", "/publications", "/documents",
        "/material-requests", "/purchase-orders", "/stock", "/inspections", "/snags", "/warranty", "/service-tickets",
        "/geofences", "/attendance", "/access-grants", "/client-feedback", "/client-uploads", "/decision-requests")]
    staff = ["/me", "/dashboard", "/pending", "/approvals", "/approvals/sent", "/notifications", "/notifications?unread=true&limit=1",
             "/users?limit=100", "/roles", "/audit?limit=100", "/audit?action=auth&limit=100", "/clients", "/clients?q=0140",
             "/enquiries?limit=100", "/enquiries?q=client 0014&limit=100", "/followups/due", "/communications",
             "/projects?limit=100", "/projects?q=0024", "/quotations", "/quotation-requests", "/invoices", "/payments", "/bills",
             "/material-requests", "/service-tickets", "/vendors", "/materials", "/site-visits", "/site-visits/assignees",
             "/attendance/exceptions", "/my/tasks", "/my/attendance", "/settings", "/tax-rates",
             f"/enquiries/{one['eid']}", f"/site-visits/{one['vid']}", f"/tasks/{one['tid']}", f"/quotation-versions/{one['qv']}",
             f"/media/{one['mid']}/file?variant=thumb", f"/review/site_visit/{one['vid']}", *project]
    worker = ["/me", "/dashboard", "/pending", "/my/tasks", "/my/attendance", "/projects", "/notifications"]
    portal = ["/portal/project", "/portal/updates", "/portal/quotations", "/portal/invoices", "/portal/decisions", "/portal/documents",
              f"/portal/media/{one['mid']}?variant=thumb"]
    return {"owner": staff, "manager": ["/dashboard", "/pending", "/projects", "/enquiries"], "worker": worker, "portal": portal}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out")
    ap.add_argument("--explain", action="store_true", help="print the slowest statements")
    args = ap.parse_args()
    accounts = json.loads((Path(get_settings().local_storage_dir).resolve().parent / "accounts.json").read_text())
    password = __import__("os").environ["HYD_DEV_PASSWORD"]
    db = session_factory()()
    todo = targets(db)
    db.close()
    seen: list[tuple[float, str]] = []

    @event.listens_for(get_engine(), "before_cursor_execute")
    def before(conn, cur, statement, *_):
        conn.info["t"] = time.perf_counter()

    @event.listens_for(get_engine(), "after_cursor_execute")
    def after(conn, cur, statement, *_):
        seen.append((time.perf_counter() - conn.info["t"], statement))

    app = create_app()
    rows, slow = [], {}
    for who, paths in todo.items():
        c = TestClient(app)
        if who == "portal":
            r = c.post("/api/v1/portal/verify", json={"token": accounts["portal"]["token"], "code": accounts["portal"]["code"]})
        else:
            r = c.post("/api/v1/auth/login", json={"email": accounts["staff"][who][-1], "password": password})
        r.raise_for_status()
        for path in paths:
            times = []
            for _ in range(4):
                seen.clear()
                t = time.perf_counter()
                r = c.get("/api/v1" + path)
                times.append((time.perf_counter() - t) * 1000)
            name = path
            for part in path.replace("?", "/").split("/"):
                if len(part) == 36:
                    name = name.replace(part, ":id")
            rows.append({"who": who, "path": name, "status": r.status_code, "ms": round(statistics.median(times[1:]), 1), "queries": len(seen),
                         "kb": round(len(r.content) / 1024, 1)})
            for sec, sql in seen:
                if sec > 0.005:
                    slow[" ".join(sql.split())[:230]] = round(sec * 1000, 1)
    rows.sort(key=lambda r: -r["ms"])
    for r in rows:
        print(f"{r['ms']:8.1f} ms {r['queries']:5d} q {r['kb']:8.1f} KB  {r['status']} {r['who']:8s} {r['path']}")
    if args.explain:
        for sql, ms in sorted(slow.items(), key=lambda x: -x[1])[:15]:
            print(f"{ms:7.1f} ms  {sql}")
    if args.out:
        Path(args.out).write_text(json.dumps(rows, indent=1))


if __name__ == "__main__":
    main()
