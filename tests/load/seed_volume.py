"""Fill a disposable database with about three years of synthetic business data, for speed and load tests.

    HYD_ENVIRONMENT=test HYD_DEV_PASSWORD=... python tests/load/seed_volume.py [--scale 1.0]

Run ``hyd migrate`` first. Refuses to run outside development/test. Writes ``accounts.json`` next to the storage
directory: the sample staff accounts and one client portal link, for the load scripts.
"""

import argparse
import io
import json
import os
import random
import uuid
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path

import numpy as np
from PIL import Image
from sqlalchemy import select

from hyd.cli import GENERIC_STAGES, dev_fixtures
from hyd.config import get_settings
from hyd.core.security import hash_password, token_hash
from hyd.db import session_factory, utcnow
from hyd.models import (
    AccessGrant,
    AttendanceSession,
    AuditEvent,
    BudgetAllocation,
    BudgetVersion,
    Client,
    CommunicationLog,
    DailyReport,
    Enquiry,
    ExpenseBill,
    Invoice,
    InvoiceLine,
    Material,
    MaterialRequest,
    MaterialRequestLine,
    MediaAsset,
    MediaDerivative,
    Notification,
    Payment,
    PaymentAllocation,
    Project,
    ProjectMember,
    Publication,
    Quotation,
    QuotationLine,
    QuotationVersion,
    Role,
    Room,
    ServiceTicket,
    SiteVisit,
    SiteVisitMeasurement,
    Snag,
    Stage,
    Task,
    User,
    UserRole,
    Vendor,
    WorkUpdate,
)
from hyd.routers.client_access import code_hash

rnd = random.Random(42)
PORTAL_TOKEN, PORTAL_CODE = "load-test-portal-token-0000000000000000", "LOADTEST"


def sample_photos(n: int = 6) -> list[dict[str, bytes]]:
    """Photo-like pictures: smooth shapes with fine texture, so that file sizes are close to phone photos."""
    out = []
    for i in range(n):
        gen = np.random.default_rng(i)
        base = Image.fromarray(gen.integers(40, 220, (9, 12, 3), dtype=np.uint8)).resize((3000, 2250), Image.BICUBIC)
        noisy = np.clip(np.asarray(base, dtype=np.int16) + gen.normal(0, 6, (2250, 3000, 1)).astype(np.int16), 0, 255).astype(np.uint8)
        img = Image.fromarray(noisy)
        files = {}
        for name, size in (("original", 3000), ("web", 1600), ("thumb", 360)):
            im = img.copy()
            im.thumbnail((size, size))
            buf = io.BytesIO()
            im.save(buf, format="JPEG", quality=92 if name == "original" else 82, optimize=True)
            files[name] = buf.getvalue()
        out.append(files)
    return out


class Files:
    """Every storage key needs its own file; hard links to a few real pictures keep the disk small."""

    def __init__(self, root: Path):
        self.root = root
        self.photos = sample_photos()
        self.src = []
        for i, p in enumerate(self.photos):
            paths = {}
            for name, data in p.items():
                f = root / "samples" / f"{i}.{name}"
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_bytes(data)
                paths[name] = f
            self.src.append(paths)

    def link(self, key: str, i: int, name: str) -> None:
        dst = self.root / key
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.unlink(missing_ok=True)
        os.link(self.src[i][name], dst)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--scale", type=float, default=1.0)
    scale = ap.parse_args().scale
    s = get_settings()
    if s.environment not in ("development", "test") or s.storage_backend != "local":
        raise SystemExit("Only for a development or test environment with local storage")
    password = os.environ["HYD_DEV_PASSWORD"]
    db = session_factory()()
    dev_fixtures(db, password)
    roles = {r.key: r.id for r in db.scalars(select(Role))}
    team: dict[str, list[User]] = {k: [db.scalar(select(User).where(User.email == f"{k}@example.com"))] for k in roles}
    pw = hash_password(password)
    for key, n in (("owner", 1), ("manager", 5), ("designer", 4), ("supervisor", 8), ("worker", 30), ("accounts", 2),
                   ("procurement", 2)):
        for i in range(n):
            u = User(id=uuid.uuid4(), email=f"{key}{i + 1}@example.com", display_name=f"{key.title()} {i + 1}", password_hash=pw)
            db.add(u)
            db.flush()
            db.add(UserRole(user_id=u.id, role_id=roles[key]))
            team[key].append(u)
    db.commit()
    everyone = [u for us in team.values() for u in us]
    files = Files(Path(s.local_storage_dir).resolve())
    now, today = utcnow(), date.today()

    def ago(days: float) -> datetime:
        return now - timedelta(days=days)

    def media(pid, kind="photo", at=None, **kw) -> MediaAsset:
        i, mid = rnd.randrange(len(files.photos)), uuid.uuid4()
        key = f"{pid or 'org'}/{kind}/{mid}"
        m = MediaAsset(id=mid, project_id=pid, kind=kind, storage_key=key, original_name="site-photo.jpg", mime="image/jpeg",
                       size_bytes=len(files.photos[i]["original"]), sha256=uuid.uuid4().hex * 2, width=3000, height=2250,
                       scan_status="clean", uploaded_by=rnd.choice(team["supervisor"]).id, caption="Site progress photo",
                       created_at=at or now, **kw)
        files.link(key, i, "original")
        rows = [m]
        for v in ("web", "thumb"):
            files.link(f"{key}.{v}.jpg", i, v)
            rows.append(MediaDerivative(media_id=mid, variant=v, storage_key=f"{key}.{v}.jpg", mime="image/jpeg"))
        later.extend(rows[1:])
        db.add(m)
        return m

    later: list = []
    vendors = [Vendor(id=uuid.uuid4(), name=f"Vendor {i:03d}", normalized_name=f"vendor {i:03d}") for i in range(80)]
    materials = [Material(id=uuid.uuid4(), name=f"Material {i:03d}", unit="nos", category="general") for i in range(250)]
    db.add_all(vendors + materials)
    db.commit()

    # ---- enquiries and visits
    closed = ["converted"] * 3 + ["lost"] * 4 + ["cancelled"]
    n_enq = int(1500 * scale)
    enquiries = []
    for i in range(n_enq):
        at = ago(1095 * (1 - i / n_enq))
        recent = i > n_enq * 0.93
        c = Client(id=uuid.uuid4(), name=f"Client {i:05d}", phone=f"+91 00000 {i:05d}", email=f"client{i}@example.com",
                   preferred_language="en", created_at=at)
        e = Enquiry(id=uuid.uuid4(), client_id=c.id, source=rnd.choice(["instagram", "referral", "website", "walk-in"]),
                    status=rnd.choice(["new", "contacted", "site_visit_scheduled", "site_visit_review", "site_visit_completed"])
                    if recent else rnd.choice(closed), requirements="Interior for a 3BHK flat, kitchen and wardrobes first.",
                    budget_min=Decimal(500000), budget_max=Decimal(1500000), owner_user_id=team["manager"][0].id,
                    site_address=f"Flat {i}, Sample Towers", site_latitude=17.4 + rnd.random() / 10,
                    site_longitude=78.4 + rnd.random() / 10, created_at=at,
                    next_followup_at=now + timedelta(days=rnd.randint(-2, 10)) if recent else None)
        db.add(c)
        enquiries.append((c, e, at, recent))
    db.flush()
    db.add_all([e for _, e, _, _ in enquiries])
    db.flush()
    visits = []
    for c, e, at, recent in enquiries:
        for _ in range(2):
            db.add(CommunicationLog(enquiry_id=e.id, channel="call", summary="Called about the requirements", created_at=at))
        if e.status in ("new", "contacted", "cancelled"):
            continue
        st = {"site_visit_scheduled": "scheduled", "site_visit_review": "submitted"}.get(e.status, "completed")
        when = (datetime.combine(today + timedelta(days=rnd.randint(-1, 5)), time(5), tzinfo=now.tzinfo)
                if st == "scheduled" else at + timedelta(days=2))
        v = SiteVisit(id=uuid.uuid4(), enquiry_id=e.id, scheduled_at=when, assigned_user_id=rnd.choice(team["supervisor"]).id,
                      address=e.site_address, status=st, created_at=at, submitted_at=when if st != "scheduled" else None,
                      closed_at=when if st == "completed" else None)
        visits.append((v, st, when))
        db.add(v)
    db.flush()
    for v, st, when in visits:
        if st != "scheduled":
            for k in ("Kitchen", "Hall", "Bedroom"):
                db.add(SiteVisitMeasurement(visit_id=v.id, room_name=k, length_ft=12, width_ft=10, area_sqft=120))
            for _ in range(4):
                media(None, at=when, site_visit_id=v.id)
    db.flush()
    db.add_all(later)
    later.clear()
    db.commit()
    print("enquiries", len(enquiries), "visits", len(visits), flush=True)

    # ---- projects
    n_proj = int(250 * scale)
    seq = 0
    for i in range(n_proj):
        c, _, _, _ = enquiries[i * 5 % len(enquiries)]
        active = i >= n_proj * 0.8
        begun = 20 + rnd.random() * 60 if active else 150 + rnd.random() * 900
        at, start = ago(begun), today - timedelta(days=int(begun))
        mgr = rnd.choice(team["manager"])
        pid = uuid.uuid4()
        pr = Project(id=pid, code=f"PRJ-V{i:04d}", title=f"3BHK interior {i:04d}", client_id=c.id,
                     status="active" if active else "handed_over", manager_user_id=mgr.id, start_date=start,
                     target_handover=start + timedelta(days=90), site_address=f"Flat {i}, Sample Towers",
                     contract_value=Decimal(1180000), contract_net=Decimal(1000000), contract_tax=Decimal(180000),
                     published_progress=Decimal(40 if active else 100), created_at=at)
        db.add(pr)
        db.flush()
        workers = rnd.sample(team["worker"], 5)
        sup = rnd.choice(team["supervisor"])
        for u in [mgr, sup, rnd.choice(team["designer"]), *workers]:
            db.add(ProjectMember(project_id=pid, user_id=u.id))
        rooms = [Room(id=uuid.uuid4(), project_id=pid, name=n, sort=k) for k, n in
                 enumerate(("Hall", "Kitchen", "Bedroom 1", "Bedroom 2", "Bath"))]
        db.add_all(rooms)
        db.flush()
        tasks = []
        for k, sg in enumerate(GENERIC_STAGES):
            stage = Stage(id=uuid.uuid4(), project_id=pid, name=sg["name"], weight=Decimal(sg["weight"]), sort=k)
            db.add(stage)
            db.flush()
            for j in range(4):
                due = start + timedelta(days=k * 12 + j * 3 + 3)
                done = not active or due < today - timedelta(days=3)
                t = Task(id=uuid.uuid4(), project_id=pid, stage_id=stage.id, room_id=rnd.choice(rooms).id,
                         title=f"{sg['name']} step {j + 1}", assignee_id=rnd.choice(workers).id,
                         status="verified" if done else rnd.choice(["assigned", "in_progress"]), planned_start=due - timedelta(days=3),
                         planned_due=due)
                tasks.append(t)
                db.add(t)
        db.flush()
        for t in tasks:
            if t.status == "verified":
                db.add(WorkUpdate(project_id=pid, task_id=t.id, submitted_by=t.assignee_id, reported_status="done", decision="verified"))
        if active:
            for t in rnd.sample(tasks, 2):
                db.add(WorkUpdate(project_id=pid, task_id=t.id, submitted_by=t.assignee_id, reported_status="done", decision="pending"))
        for k in range(40):
            m = media(pid, at=at + timedelta(days=k), room_id=rnd.choice(rooms).id)
            db.flush()
            if k % 3 == 0:
                db.add(Publication(project_id=pid, kind="photo", media_id=m.id, title="Progress", status="published",
                                   published_at=at + timedelta(days=k)))
        for k in range(30):
            db.add(DailyReport(project_id=pid, report_date=start + timedelta(days=k), author_id=sup.id, summary="Work went on as planned.",
                               status="submitted" if active and k == 29 else "approved"))
        q = Quotation(id=uuid.uuid4(), project_id=pid, number=f"Q-V{i:04d}", title="Interior work")
        db.add(q)
        db.flush()
        totals = {"net": "1000000.00", "tax": "180000.00", "total": "1180000.00"}
        ver = QuotationVersion(id=uuid.uuid4(), quotation_id=q.id, project_id=pid, revision=1, status="converted", totals=totals,
                               quote_date=start, valid_until=start + timedelta(days=30), issued_at=at,
                               issued_snapshot={"number": q.number, "totals": totals, "lines": []})
        db.add(ver)
        db.flush()
        pr.accepted_quotation_version_id = ver.id
        for k in range(25):
            db.add(QuotationLine(version_id=ver.id, sort=k, description="Wardrobe with laminate finish", unit="sq_ft", quantity=80, rate=500))
        for k in range(4):
            seq += 1
            paid = Decimal(295000) if (not active or k < 2) else Decimal(0)
            inv = Invoice(id=uuid.uuid4(), project_id=pid, quotation_version_id=ver.id, number=f"INV-V{seq:06d}", kind="milestone",
                          label=f"Stage {k + 1}", status="paid" if paid else "issued", invoice_date=start + timedelta(days=k * 20),
                          due_date=start + timedelta(days=k * 20 + 7), net=250000, tax=45000, total=295000, paid=paid, created_at=at)
            db.add(inv)
            db.flush()
            db.add(InvoiceLine(invoice_id=inv.id, description=inv.label, net=250000, tax_rate=18, tax=45000))
            if paid:
                pay = Payment(id=uuid.uuid4(), project_id=pid, amount=295000, method="upi", paid_on=inv.due_date, status="verified",
                              recorded_by=team["accounts"][0].id)
                db.add(pay)
                db.flush()
                db.add(PaymentAllocation(payment_id=pay.id, invoice_id=inv.id, amount=295000))
        for k in range(15):
            db.add(ExpenseBill(project_id=pid, vendor_id=rnd.choice(vendors).id, vendor_name="Vendor", bill_number=f"B{i}-{k}",
                               bill_date=start + timedelta(days=k * 3), subtotal=10000, tax_amount=1800, amount=11800, category="materials",
                               status="submitted" if active and k > 12 else "paid", submitted_by=rnd.choice(workers).id,
                               paid_amount=0 if active and k > 12 else 11800))
        for k in range(8):
            seq += 1
            mr = MaterialRequest(id=uuid.uuid4(), project_id=pid, number=f"MR-V{seq:06d}", requested_by=sup.id,
                                 status="requested" if active and k > 6 else "received", estimated_value=20000)
            db.add(mr)
            db.flush()
            for _ in range(3):
                db.add(MaterialRequestLine(request_id=mr.id, material_id=rnd.choice(materials).id, description="Plywood 18 mm",
                                           quantity=10, unit="nos"))
        for k in range(6):
            db.add(Snag(project_id=pid, defect_type="finish", description="Paint touch up", status="assigned" if active else "closed",
                        assignee_id=rnd.choice(workers).id))
        db.add(ServiceTicket(project_id=pid, number=f"SR-V{i:04d}", title="Hinge loose", status="closed" if i % 5 else "open"))
        b = BudgetVersion(id=uuid.uuid4(), project_id=pid, version=1, total=800000, status="approved")
        db.add(b)
        db.flush()
        db.add(BudgetAllocation(budget_id=b.id, category="materials", amount=500000))
        for d in range(60):
            for u in workers[:3]:
                st = datetime.combine(start + timedelta(days=d), time(3, 30), tzinfo=now.tzinfo)
                db.add(AttendanceSession(project_id=pid, user_id=u.id, status="closed", started_at=st, ended_at=st + timedelta(hours=8)))
        db.flush()
        db.add_all(later)
        later.clear()
        if i == n_proj - 1:
            g = AccessGrant(id=uuid.uuid4(), project_id=pid, label="Load test client", token_hash=token_hash(PORTAL_TOKEN), code_hash="",
                            expires_at=now + timedelta(days=30), session_minutes=1440, created_by=mgr.id)
            g.code_hash = code_hash(g.id, PORTAL_CODE)
            db.add(g)
            portal_project = str(pid)
        db.commit()
        if i % 50 == 0:
            print("project", i, flush=True)

    # ---- history
    for u in everyone:
        db.add_all([Notification(user_id=u.id, kind="task.assigned", title="A task was assigned to you", link="/my/tasks",
                                 created_at=ago(k / 2), read_at=ago(k / 2) if k > 5 else None) for k in range(int(400 * scale))])
    db.commit()
    n_audit = int(150_000 * scale)
    kinds = [("auth.login", "user"), ("task.updated", "task"), ("media.uploaded", "media"), ("enquiry.updated", "enquiry")]
    for start_at in range(0, n_audit, 10_000):
        rows = []
        for k in range(start_at, min(start_at + 10_000, n_audit)):
            action, kind = kinds[k % 4]
            rows.append({"at": ago(1095 * (1 - k / n_audit)), "actor_user_id": everyone[k % len(everyone)].id, "action": action,
                         "resource_type": kind, "resource_id": str(uuid.uuid4()), "summary": {}})
        db.bulk_insert_mappings(AuditEvent, rows)
        db.commit()
    out = Path(s.local_storage_dir).resolve().parent / "accounts.json"
    out.write_text(json.dumps({"staff": {k: [u.email for u in us] for k, us in team.items()},
                               "portal": {"token": PORTAL_TOKEN, "code": PORTAL_CODE, "project": portal_project}}, indent=1))
    print("wrote", out)


if __name__ == "__main__":
    main()
