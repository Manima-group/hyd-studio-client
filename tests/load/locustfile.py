"""API load test with Locust: staff of every role and clients, using the app the way its screens do.

    pip install locust
    HYD_DEV_PASSWORD=... LOAD_ACCOUNTS=/path/accounts.json locust -f tests/load/locustfile.py --host http://localhost:3000 \
        --headless -u 25 -r 2 -t 2m --csv out/25 --only-summary

Each virtual person signs in once, then opens a screen every 3 to 8 seconds, which is a busy person who never pauses. A
screen sends the same requests as the web app. Set STEPS="25:60,50:60,100:60" (people:seconds) to raise the load in steps
and get one set of numbers per step. Never point this at the live site: it writes notes and signs in many times.
"""

import csv
import itertools
import json
import os
import random
import re
import time
from pathlib import Path

from locust import FastHttpUser, LoadTestShape, between, events, task

ACCOUNTS = json.loads(Path(os.environ["LOAD_ACCOUNTS"]).read_text())
PASSWORD = os.environ["HYD_DEV_PASSWORD"]
STEPS = [tuple(map(int, s.split(":"))) for s in os.environ.get("STEPS", "").split(",") if s]
turn = {role: itertools.cycle(emails) for role, emails in ACCOUNTS["staff"].items()}
ID = re.compile(r"[0-9a-f]{8}-[0-9a-f-]{27}")


class Person(FastHttpUser):
    abstract = True
    wait_time = between(3, 8)
    csrf = ""

    def api(self, path: str):
        with self.client.get(f"/api/v1{path}", name=ID.sub(":id", path.split("?")[0]), catch_response=True) as r:
            if r.status_code != 200:
                r.failure(f"HTTP {r.status_code}")
                return None
            return r.json() if "json" in (r.headers.get("content-type") or "") else r.content

    def screen(self, *paths: str) -> list:
        """One screen: what the menu refreshes on every page, then the page's own requests."""
        return [self.api(p) for p in (*self.shell, *paths)][len(self.shell):]

    def thumbs(self, media: list, n: int = 12) -> None:
        for m in media[:n]:
            if m and m.get("thumb_url"):
                self.api(m["thumb_url"].removeprefix("/api/v1"))


class Staff(Person):
    abstract = True
    role = ""
    shell = ("/pending", "/notifications?unread=true&limit=1")
    projects: list = []

    def on_start(self):
        r = self.client.post("/api/v1/auth/login", json={"email": next(turn[self.role]), "password": PASSWORD}, name="sign in")
        self.csrf = r.json()["csrf_token"]
        self.api("/me")
        self.projects = [p["id"] for p in (self.api("/projects?limit=20&status=active") or {"items": []})["items"]]

    @task(5)
    def dashboard(self):
        self.screen("/dashboard")

    @task(3)
    def project_list(self):
        self.screen("/projects?limit=50")

    @task(6)
    def project(self):
        if not self.projects:
            return
        pid = random.choice(self.projects)
        tab = random.choice(self.tabs)
        out = self.screen(f"/projects/{pid}", *(f"/projects/{pid}{x}" for x in tab))
        for x in out:
            if isinstance(x, dict) and "items" in x and x["items"] and "thumb_url" in x["items"][0]:
                self.thumbs(x["items"])

    @task(1)
    def notifications(self):
        self.screen("/notifications")


OVERVIEW, PLAN, PHOTOS = ("/members", "/progress"), ("/rooms", "/stages", "/tasks"), ("/rooms", "/stages", "/media?kind=photo&limit=24")


class Owner(Staff):
    role, weight = "owner", 3
    tabs = [OVERVIEW, PLAN, PHOTOS, ("/invoices", "/payments", "/finance-summary"), ("/bills",), ("/material-requests",)]

    @task(3)
    def enquiries(self):
        out = self.screen("/enquiries?limit=50", "/followups/due")
        if out[0] and out[0]["items"]:
            self.api(f"/enquiries/{random.choice(out[0]['items'])['id']}")

    @task(2)
    def visits(self):
        self.screen("/site-visits")

    @task(2)
    def approvals(self):
        self.screen("/approvals", "/approvals/sent")

    @task(1)
    def quotations(self):
        if self.role != "owner":  # managers do not prepare quotations
            return
        self.screen("/quotations", "/quotation-requests")

    @task(1)
    def search(self):
        self.screen("/enquiries?limit=50&q=" + f"{random.randint(0, 99):04d}")


class Manager(Owner):
    role, weight = "manager", 4
    tabs = [OVERVIEW, PLAN, PHOTOS]

    @task(2)
    def note(self):
        """A write: a call note on an enquiry."""
        found = self.api("/enquiries?limit=20")
        if found and found["items"]:
            self.client.post("/api/v1/communications", name="save a note", headers={"x-csrf-token": self.csrf}, json={
                "enquiry_id": random.choice(found["items"])["id"], "channel": "call", "summary": "Load test note"})


class Accounts(Staff):
    role, weight = "accounts", 2
    tabs = [("/invoices", "/payments"), ("/bills",)]

    @task(4)
    def money(self):
        self.screen(random.choice(["/invoices", "/payments", "/bills"]))


class Supervisor(Staff):
    role, weight = "supervisor", 5
    tabs = [PLAN, PHOTOS, ("/material-requests",)]

    @task(4)
    def day(self):
        self.screen("/site-visits?mine=true", "/my/tasks")


class Worker(Staff):
    role, weight = "worker", 7
    tabs = [("/tasks",)]

    @task(6)
    def day(self):
        self.screen("/my/tasks", "/my/attendance")


class Client(Person):
    weight = 4
    shell = ()

    def on_start(self):
        p = ACCOUNTS["portal"]
        self.client.post("/api/v1/portal/verify", json={"token": p["token"], "code": p["code"]}, name="client sign in")

    @task(3)
    def home(self):
        self.screen("/portal/project")

    @task(3)
    def updates(self):
        for u in (self.screen("/portal/updates")[0] or [])[:12]:
            if u["media"]:
                self.api(u["media"]["thumb_url"].removeprefix("/api/v1"))

    @task(2)
    def papers(self):
        self.screen("/portal/quotations", "/portal/invoices")


samples: list[tuple[int, str, float, bool]] = []


if STEPS:
    class Stairs(LoadTestShape):
        """More people in steps; only the second half of each step counts, once everybody is signed in."""

        def tick(self):
            at = 0
            for people, seconds in STEPS:
                if self.get_run_time() < at + seconds:
                    Stairs.measuring = people if self.get_run_time() > at + seconds / 2 else 0
                    return people, 10
                at += seconds
            return None

    Stairs.measuring = 0

    @events.request.add_listener
    def collect(name, response_time, exception, **_):
        if Stairs.measuring:
            samples.append((Stairs.measuring, name, response_time, exception is None))

    @events.quitting.add_listener
    def report(environment, **_):
        def pct(xs, p):
            xs = sorted(xs)
            return xs[min(len(xs) - 1, int(len(xs) * p))] if xs else 0

        rows = []
        print("\npeople  requests/s   half under   95% under   99% under   slowest   failed")
        for people, seconds in STEPS:
            mine = [s for s in samples if s[0] == people]
            t = [s[2] for s in mine]
            if not t:
                continue
            row = {"people": people, "rps": round(len(t) / (seconds / 2), 1), "p50": round(pct(t, .5)), "p95": round(pct(t, .95)),
                   "p99": round(pct(t, .99)), "max": round(max(t)), "requests": len(t), "failed": sum(not s[3] for s in mine)}
            rows.append(row)
            print("{people:6d} {rps:10.1f} {p50:9d} ms {p95:8d} ms {p99:8d} ms {max:6d} ms {failed:6d}".format(**row))
        out = Path(os.environ.get("LOAD_OUT", f"load-{int(time.time())}.csv"))
        with out.open("w", newline="") as f:
            w = csv.DictWriter(f, rows[0].keys() if rows else ["people"])
            w.writeheader()
            w.writerows(rows)
        names = sorted({s[1] for s in samples})
        last = rows[-1]["people"] if rows else 0
        print(f"\nSlowest requests at {last} people (95% under):")
        worst = sorted(((pct([s[2] for s in samples if s[1] == n and s[0] == last], .95), n) for n in names), reverse=True)[:10]
        for ms, n in worst:
            print(f"  {ms:7.0f} ms  {n}")
