#!/usr/bin/env python3
"""Fills a development server with made-up projects, so that every screen has something to show.

Everything goes in through the API, signed in as the sample account of the role that would do it. The accounts come
from `hyd dev-fixtures`. It only talks to this computer, and it is never part of a deployment.

    HYD_DEV_PASSWORD=... apps/api/.venv/bin/python scripts/sample_data.py [http://localhost:8020]
"""

import io
import os
import sys
import uuid
from datetime import date, datetime, timedelta, timezone
from urllib.parse import urlsplit

import httpx
from PIL import Image, ImageDraw

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8020").rstrip("/")
if urlsplit(BASE).hostname not in ("localhost", "127.0.0.1"):
    raise SystemExit("Sample data is only for a server on this computer")
PASSWORD = os.environ.get("HYD_DEV_PASSWORD") or sys.exit("Set HYD_DEV_PASSWORD")
TODAY = date.today()


def day(n: int) -> str:
    return str(TODAY + timedelta(days=n))


def moment(n: int, hour: int = 5) -> str:
    return datetime.combine(TODAY + timedelta(days=n), datetime.min.time(), timezone.utc).replace(hour=hour).isoformat()


class Session:
    def __init__(self, path: str, body: dict):
        self.http = httpx.Client(base_url=f"{BASE}/api/v1", timeout=60)
        self.csrf = ""
        self.csrf = self.post(path, body)["csrf_token"]

    def _send(self, method: str, path: str, **kw):
        r = self.http.request(method, path, headers={"x-csrf-token": self.csrf}, **kw)
        if r.status_code >= 400:
            raise SystemExit(f"{method} {path}: {r.status_code} {r.text}")
        return r.json()

    def get(self, path: str):
        return self._send("GET", path)

    def post(self, path: str, body: dict | None = None):
        return self._send("POST", path, json=body or {})

    def patch(self, path: str, body: dict):
        return self._send("PATCH", path, json=body)

    def put(self, path: str, body: dict):
        return self._send("PUT", path, json=body)

    def upload(self, path: str, name: str, hue: int = 30, **fields):
        """A drawn placeholder picture: no photograph of a real place is ever used."""
        img = Image.new("HSV", (1200, 800), (hue * 255 // 360, 70, 205)).convert("RGB")
        d = ImageDraw.Draw(img)
        d.rectangle((0, 560, 1200, 800), fill=(214, 205, 190))
        d.rectangle((180, 220, 560, 640), outline=(90, 80, 70), width=6)
        d.rectangle((700, 160, 1020, 420), outline=(90, 80, 70), width=6)
        d.text((40, 30), f"{name} {uuid.uuid4().hex[:4]}", fill=(60, 50, 40))
        out = io.BytesIO()
        img.save(out, "JPEG", quality=85)
        return self._send("POST", path, files={"file": ("sample.jpg", out.getvalue(), "image/jpeg")}, data=fields)


ROLES = ("owner", "manager", "supervisor", "accounts", "procurement", "designer", "worker")
who = {r: Session("/auth/login", {"email": f"{r}@example.com", "password": PASSWORD}) for r in ROLES}
owner, manager, supervisor, accounts, procurement, designer, worker = (who[r] for r in ROLES)
ids = {r: s.get("/me")["id"] for r, s in who.items()}
if any(p["title"] == "Sample Residence A" for p in owner.get("/projects?limit=100")["items"]):
    raise SystemExit("The sample data is already there")

old = next((p for p in owner.get("/projects?limit=100")["items"] if p["code"] == "PRJ-SAMPLE"), None)
if old:
    owner.post(f"/projects/{old['id']}/transitions", {"to": "cancelled", "reason": "Replaced by the sample projects"})

tax = owner.post("/tax-rates", {"name": "GST 18%", "tax_type": "GST", "rate": 18,
                                "components": [{"name": "CGST", "rate": 9}, {"name": "SGST", "rate": 9}]})
owner.post(f"/tax-rates/{tax['id']}/approve")
terms = owner.post("/terms-templates", {"name": "Sample terms", "body": "Sample terms for development only."})
owner.post(f"/terms-templates/{terms['id']}/approve")


# ---------------------------------------------------------------- enquiries, up to different stages
def enquiry(name: str, phone: str, area: str, scope: str, budget: int, source: str, pin: str | None = None) -> str:
    c = manager.post("/clients", {"name": name, "phone": phone})
    return manager.post("/enquiries", {"client_id": c["id"], "requirements": scope, "budget_max": budget, "source": source,
                                       "site_address": f"{area}, Hyderabad", "site_location": pin})["id"]


def visit(eid: str, when: str, rooms: list[tuple[str, str, int, int]] = (), **extra) -> str:
    v = manager.post("/site-visits", {"enquiry_id": eid, "assigned_user_id": ids["supervisor"], "scheduled_at": when, **extra})
    if rooms:
        supervisor.post(f"/site-visits/{v['id']}/start")
        supervisor.post(f"/site-visits/{v['id']}/client-decision", {"decision": "accepted"})
        for i, (room, kind, length, width) in enumerate(rooms):
            out = supervisor.post(f"/site-visits/{v['id']}/measurements", {"room_name": room, "room_type": kind,
                                                                            "length_ft": length, "width_ft": width})
            supervisor.upload(f"/site-visits/{v['id']}/photos", room, 30 + 60 * i, caption=room,
                              measurement_id=out["measurements"][-1]["id"])
        supervisor.post(f"/site-visits/{v['id']}/submit", {"summary": "Measured every room."})
    return v["id"]


enquiry("Sample enquiry D", "+91 00000 00011", "Kondapur", "2BHK full interiors", 900000, "Website")
e = enquiry("Sample enquiry E", "+91 00000 00012", "Madhapur", "Modular kitchen", 350000, "Referral", "17.4483,78.3915")
visit(e, moment(0, 11), priority="high", notes="Check the gas line and the window wall.")
f = enquiry("Sample enquiry F", "+91 00000 00013", "Kokapet", "Villa living and dining", 1800000, "Walk-in")
manager.post(f"/enquiries/{f}/transition", {"to": "contacted"})
g = enquiry("Sample enquiry G", "+91 00000 00014", "Manikonda", "3BHK wardrobes and kitchen", 1200000, "Referral", "17.4060,78.3750")
owner.post(f"/site-visits/{visit(g, moment(0, 4), [('Kitchen', 'kitchen', 11, 9), ('Master bedroom', 'bedroom', 14, 12)])}/approve")
h = enquiry("Sample enquiry H", "+91 00000 00015", "Narsingi", "Living room and pooja unit", 600000, "Website")
visit(h, moment(0, 5), [("Living room", "living", 18, 14)])


# ---------------------------------------------------------------- projects
def project(title: str, client: str, phone: str, site: str, start: int, end: int, pin: str | None = None) -> str:
    c = manager.post("/clients", {"name": client, "phone": phone})
    p = manager.post("/projects", {"title": title, "client_id": c["id"], "site_address": f"{site}, Hyderabad",
                                   "start_date": day(start), "target_handover": day(end)})
    for r in ("supervisor", "designer", "worker"):
        manager.post(f"/projects/{p['id']}/members", {"user_id": ids[r], "responsibility": r})
    if pin:
        manager.put(f"/projects/{p['id']}/site-location", {"address": f"{site}, Hyderabad", "location": pin})
    return p["id"]


def quotation(pid: str, title: str, area: int, rate: int) -> str:
    v = manager.post(f"/projects/{pid}/quotations", {"title": title, "terms_template_id": terms["id"]})["id"]
    manager.post(f"/quotation-versions/{v}/package", {"area": area, "rate": rate, "description": title, "tax_rate_id": tax["id"]})
    manager.put(f"/quotation-versions/{v}/milestones", {"milestones": [
        {"label": "Booking", "percent": 20}, {"label": "Civil and ceiling", "percent": 30},
        {"label": "Carpentry", "percent": 30}, {"label": "Handover", "percent": 20}]})
    manager.post(f"/quotation-versions/{v}/submit-review")
    owner.post(f"/quotation-versions/{v}/issue")
    return v


def portal(pid: str) -> Session:
    grant = manager.post(f"/projects/{pid}/access-grants", {"label": "Client"})
    return Session("/portal/verify", {"token": grant["access_url"].rsplit("/", 1)[1], "code": grant["code"]})


def accept(client: Session, version: str) -> None:
    q = next(x for x in client.get("/portal/quotations") if x["id"] == version)
    client.post(f"/portal/quotations/{version}/respond", {"action": "APPROVE", "row_version": q["row_version"], "confirm": True})


def plan(pid: str, stages: list[tuple[str, int, list[tuple[str, str, int, str]]]]) -> dict[str, str]:
    """Stages with tasks: (title, state, due in days, assignee). `verified` tasks are what progress is made of."""
    out = {}
    for sort, (name, weight, tasks) in enumerate(stages):
        st = manager.post(f"/projects/{pid}/stages", {"name": name, "weight": weight, "sort": sort})
        for title, state, due, assignee in tasks:
            t = manager.post(f"/projects/{pid}/tasks", {"stage_id": st["id"], "title": title, "assignee_id": ids[assignee],
                                                        "planned_start": day(due - 5), "planned_due": day(due)})
            out[title] = t["id"]
            if state == "todo":
                continue
            w = who[assignee].post(f"/tasks/{t['id']}/updates", {"status": "in_progress" if state == "in_progress" else "submitted",
                                                                 "note": "Work under way" if state == "in_progress" else "Finished"})
            if state == "verified":
                manager.post(f"/work-updates/{w['id']}/verify")
    return out


def invoice(pid: str, label: str, dated: int, paid: list[tuple[int, str, str, bool]]) -> None:
    """Sends one of the drafts that came with the quotation."""
    i = next(x for x in accounts.get(f"/projects/{pid}/invoices") if x["label"] == label and x["status"] == "draft")
    accounts.patch(f"/invoices/{i['id']}", {"invoice_date": day(dated), "due_date": day(dated + 14)})
    accounts.post(f"/invoices/{i['id']}/issue")
    for amount, method, ref, verified in paid:
        y = accounts.post(f"/projects/{pid}/payments", {"amount": amount, "method": method, "reference": ref, "paid_on": day(dated + 2),
                                                        "allocations": [{"invoice_id": i["id"], "amount": amount}]})
        if verified:
            owner.post(f"/payments/{y['id']}/verify")


W, D, S = "worker", "designer", "supervisor"
a = project("Sample Residence A", "Client A (sample)", "+91 00000 00021", "Gachibowli", -86, 46, "17.4401,78.3489")
client_a = portal(a)
accept(client_a, quotation(a, "3BHK apartment interiors", 2000, 1000))
owner.post(f"/projects/{a}/transitions", {"to": "mobilizing"})
owner.post(f"/projects/{a}/transitions", {"to": "active"})
plan(a, [
    ("Design sign-off", 10, [("Agree the layout and finishes", "verified", -70, D)]),
    ("Civil and electrical", 20, [("Electrical points: final check", "verified", -21, S), ("Plumbing lines", "verified", -30, W)]),
    ("False ceiling", 15, [("Living room false ceiling: grid", "verified", -12, W), ("Living room false ceiling: second coat", "submitted", -1, W)]),
    ("Carpentry and modular", 35, [("Master bedroom wardrobe carcass", "in_progress", 0, S), ("Kitchen shutters: finalise laminate", "todo", 3, S),
                                   ("TV unit back panel", "todo", -3, W), ("Kitchen cabinet boxes", "verified", -4, W)]),
    ("Painting and polish", 15, [("Primer coat", "todo", 14, W)]),
    ("Cleaning and handover", 5, [("Deep cleaning", "todo", 40, W)]),
])
manager.post(f"/projects/{a}/progress/publish")
invoice(a, "Booking", -80, [(472000, "bank_transfer", "UTR ending 4471", True)])
invoice(a, "Civil and ceiling", -30,
        [(400000, "bank_transfer", "UTR ending 9025", True), (150000, "cheque", "Cheque ending 118", False)])

vendors = [procurement.post("/vendors", {"name": f"Vendor {n} (sample)", "phone": f"+91 00000 0003{n}"})["id"] for n in (1, 2, 3)]
for item, qty, unit, why, by, state in (
        ("Soft-close hinges", 120, "nos", "Kitchen and wardrobe shutters", manager, "received"),
        ("Gypsum board 12.5 mm", 30, "sheet", "Living room ceiling", supervisor, "ordered"),
        ("Laminate 1 mm (walnut)", 24, "sheet", "Wardrobe shutters", supervisor, "approved"),
        ("18 mm BWP plywood", 40, "sheet", "Wardrobe carcass in the master bedroom", supervisor, "requested")):
    m = procurement.post("/materials", {"name": item, "unit": unit})
    r = by.post(f"/projects/{a}/material-requests", {"reason": why, "need_by": day(5), "lines": [
        {"material_id": m["id"], "description": item, "quantity": qty, "unit": unit}]})
    if state == "requested":
        continue
    owner.post(f"/material-requests/{r['id']}/decision", {"decision": "approve", "need_verified": True})
    if state == "approved":
        continue
    po = procurement.post(f"/projects/{a}/purchase-orders", {"vendor_id": vendors[0], "request_id": r["id"], "lines": [
        {"material_id": m["id"], "quantity": qty, "unit": unit, "rate": 400}]})
    owner.post(f"/purchase-orders/{po['id']}/action", {"action": "approve"})
    procurement.post(f"/purchase-orders/{po['id']}/action", {"action": "order"})
    if state == "received":
        procurement.post(f"/purchase-orders/{po['id']}/deliveries", {"received_on": day(-1), "lines": [
            {"po_line_id": po["lines"][0]["id"], "received": qty, "damaged": 0}]})

STEPS = ((manager, "verify"), (accounts, "review"), (owner, "approve"))
for number, vendor, what, amount, kind, dated, steps, paid in (
        ("BL-0097", 1, "Plywood supply, lot 1", 164200, "material", -33, 3, True),
        ("BL-0101", 3, "Electrical fittings", 27850, "material", -19, 2, False),
        ("BL-0104", 2, "Ceiling labour", 42000, "labour", -14, 1, False),
        ("BL-0108", 1, "Plywood supply, lot 2", 186400, "material", -1, 0, False)):
    b = supervisor.post(f"/projects/{a}/bills", {"vendor_id": vendors[vendor - 1], "vendor_name": f"Vendor {vendor} (sample)", "bill_number": number,
                                                 "bill_date": day(dated), "amount": amount, "category": kind, "notes": what})
    supervisor.upload(f"/bills/{b['id']}/original", f"Bill {number}", 50)
    supervisor.post(f"/bills/{b['id']}/submit")
    for person, step in STEPS[:steps]:
        person.post(f"/bills/{b['id']}/{step}")
    if paid:
        accounts.post(f"/projects/{a}/vendor-payments", {"bill_id": b["id"], "amount": amount, "method": "bank_transfer", "paid_on": day(-2)})

for caption, hue, shared in (("Living room ceiling, grid done", 28, True), ("Wardrobe carcass in progress", 200, True),
                             ("Electrical conduit check", 320, True), ("Kitchen wall tiling", 140, False)):
    pic = supervisor.upload(f"/projects/{a}/media", caption, hue, kind="photo", caption=caption)
    if shared:
        pub = manager.post(f"/projects/{a}/publications", {"media_id": pic["id"], "kind": "photo", "title": caption})
        manager.post(f"/publications/{pub['id']}/publish")

manager.post(f"/projects/{a}/geofences", {"label": "Site gate", "latitude": 17.4401, "longitude": 78.3489, "radius_m": 150,
                                          "max_accuracy_m": 100, "max_age_seconds": 300})
for person, lat in ((supervisor, 17.4403), (worker, 17.4470)):
    person.post(f"/projects/{a}/attendance/check-in", {"idempotency_key": uuid.uuid4().hex, "permission": "granted", "latitude": lat,
                                                       "longitude": 78.3490, "accuracy_m": 12, "captured_at": datetime.now(timezone.utc).isoformat()})
supervisor.post(f"/projects/{a}/daily-reports", {"report_date": day(0), "summary": "Ceiling second coat finished. Wardrobe carcass started.",
                                                 "tomorrow_plan": "Sand the ceiling and fix the wardrobe back panels."})
client_a.post("/portal/feedback", {"message": "The ceiling looks good. When will the wardrobe shutters be fitted?"})

b = project("Sample Villa B", "Client B (sample)", "+91 00000 00022", "Kokapet", 5, 100)
portal(b)
quotation(b, "Kitchen, wardrobes and living", 1500, 1200)
owner.post(f"/projects/{b}/transitions", {"to": "mobilizing"})
plan(b, [("Measurements", 10, [("Measure every room", "verified", -8, S)]),
         ("Design concepts", 20, [("Living room concept", "verified", -4, D), ("Prepare kitchen 3D views", "in_progress", 3, D)]),
         ("Execution", 60, [("Order the kitchen", "todo", 30, S)]), ("Handover", 10, [("Final cleaning", "todo", 95, W)])])

c = project("Sample Office C", "Client C (sample)", "+91 00000 00023", "Hitec City", -210, -100)
client_c = portal(c)
accept(client_c, quotation(c, "Office fit-out, 40 seats", 3500, 1000))
owner.post(f"/projects/{c}/transitions", {"to": "mobilizing"})
owner.post(f"/projects/{c}/transitions", {"to": "active"})
plan(c, [("Fit-out", 80, [("Workstations and cabins", "verified", -120, W)]), ("Handover", 20, [("Snag list", "verified", -102, W)])])
manager.post(f"/projects/{c}/progress/publish")
invoice(c, "Handover", -98, [(826000, "bank_transfer", "UTR ending 3310", True)])
owner.post(f"/projects/{c}/transitions", {"to": "quality_inspection"})
for item in manager.get(f"/projects/{c}/handover")["items"]:
    if item["key"] != "client_acceptance":
        owner.post(f"/handover-items/{item['id']}/waive", {"reason": "Sample project, nothing to hand over"})
owner.post(f"/projects/{c}/warranty", {"title": "Carpentry", "start_date": day(-100), "end_date": day(265)})
owner.post(f"/projects/{c}/transitions", {"to": "handover_ready"})
client_c.post("/portal/handover/accept", {"confirm": True})
owner.post(f"/projects/{c}/handover/finalize")
for title, steps in (("Pantry drawer channel replacement", ("assigned", "scheduled", "in_progress", "resolved")),
                     ("Cabin door closer needs adjustment", ("assigned", "scheduled"))):
    t = client_c.post("/portal/tickets", {"title": title})
    for step in steps:
        owner.post(f"/service-tickets/{t['id']}/transition", {"to": step, "assignee_id": ids["worker"], "scheduled_for": moment(2),
                                                              "resolution": "Replaced the channel"})
print("Sample data is in place.")
