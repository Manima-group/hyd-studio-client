"""Operator commands.

    hyd migrate            apply database migrations
    hyd seed-config        create permission roles, numbering sequences and generic draft templates (idempotent)
    hyd create-admin       create the first administrator; the operator types the password (never shipped)
    hyd invite-admin       create the first administrator without a password and print their one-time sign-up link
    hyd dev-fixtures       synthetic, neutral sample data for development/test environments only
    hyd worker             run the background job worker
    hyd backup-upload      store a pg_dump custom-format dump (stdin) in the backups bucket
    hyd backup-download    write the newest backup, or --key, to stdout
"""

from __future__ import annotations

import argparse
import getpass
import os
import sys
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from hyd.config import get_settings
from hyd.core.common import DEFAULT_PREFIXES
from hyd.core.permissions import PERMISSIONS, ROLE_PRESETS
from hyd.core.security import hash_password, password_problems
from hyd.db import session_factory, utcnow

API_DIR = Path(__file__).resolve().parent.parent
# Migrations live at the repository root (``migrations/``); containers copy them next to the package.
MIGRATIONS_DIR = Path(os.environ.get("HYD_MIGRATIONS_DIR", API_DIR.parent.parent / "migrations"))

GENERIC_STAGES = [
    {"name": "Site preparation", "weight": 5, "tasks": [{"title": "Protect floors and fittings", "weight": 1},
                                                         {"title": "Mark layout on site", "weight": 1}]},
    {"name": "Civil and masonry", "weight": 10, "tasks": [{"title": "Wall modifications", "weight": 2}]},
    {"name": "Electrical and plumbing", "weight": 15, "tasks": [{"title": "Conduit and wiring", "weight": 2},
                                                                {"title": "Plumbing lines", "weight": 2}]},
    {"name": "False ceiling", "weight": 10, "tasks": [{"title": "Ceiling framing and boarding", "weight": 2}]},
    {"name": "Carpentry and modular", "weight": 30, "tasks": [{"title": "Kitchen modules", "weight": 3},
                                                              {"title": "Wardrobes", "weight": 3}]},
    {"name": "Painting and finishing", "weight": 20, "tasks": [{"title": "Putty and primer", "weight": 1},
                                                               {"title": "Final coats", "weight": 1}]},
    {"name": "Cleaning and handover", "weight": 10, "tasks": [{"title": "Deep cleaning", "weight": 1},
                                                              {"title": "Snag rectification", "weight": 1}]},
]

# Generic draft wording. Every template must be reviewed and approved by the business before use;
# Telugu and Hindi wording additionally needs review by a fluent reader.
DRAFT_TERMS = {
    "en": "1. Prices are valid until the date shown on this quotation.\n"
          "2. Work outside the listed scope is handled through a written change order.\n"
          "3. Payments follow the schedule in this quotation and are confirmed by a receipt.\n"
          "4. Site access, water and electricity are to be made available during working hours.",
    "te": "1. ఈ కొటేషన్‌లో చూపిన తేదీ వరకు ధరలు చెల్లుబాటు అవుతాయి.\n"
          "2. జాబితాలో లేని పని వ్రాతపూర్వక మార్పు ఆర్డర్ ద్వారా మాత్రమే చేయబడుతుంది.\n"
          "3. చెల్లింపులు ఈ కొటేషన్‌లోని షెడ్యూల్ ప్రకారం జరుగుతాయి మరియు రసీదుతో నిర్ధారించబడతాయి.\n"
          "4. పని సమయంలో సైట్ ప్రవేశం, నీరు మరియు విద్యుత్ అందుబాటులో ఉండాలి.",
    "hi": "1. मूल्य इस कोटेशन में दी गई तारीख तक मान्य हैं।\n"
          "2. सूची से बाहर का काम लिखित परिवर्तन आदेश के माध्यम से ही किया जाएगा।\n"
          "3. भुगतान इस कोटेशन की अनुसूची के अनुसार होंगे और रसीद द्वारा पुष्टि की जाएगी।\n"
          "4. कार्य समय के दौरान साइट तक पहुंच, पानी और बिजली उपलब्ध होनी चाहिए।",
}


def _db() -> Session:
    return session_factory()()


# Saved terms to start with: title, text, ticked on new quotations, ticked on new invoices. Changed under Settings →
# Documents. "{tax}" becomes the sentence that follows from the GST choice.
SAVED_TERMS = {
    "en": [
        ("Timeline", "Work starts once the first payment is received. The dates depend on approvals and access to the site.",
         True, False),
        ("Payment", "Payments are due as given in the payment schedule.", True, False),
        ("Payment", "Please pay by the due date and mention the invoice number.", False, True),
        ("Taxes", "{tax}", True, True),
        ("Changes", "Work that is not listed is quoted separately and starts after your written approval.", True, False),
        ("Validity", "The prices hold until the validity date of this quotation.", True, False),
    ],
    "te": [
        ("కాలక్రమం", "మొదటి చెల్లింపు అందిన తర్వాత పని మొదలవుతుంది. తేదీలు సకాలంలో అనుమతులు మరియు సైట్ ప్రవేశంపై ఆధారపడి ఉంటాయి.", True, False),
        ("చెల్లింపు", "చెల్లింపులు చెల్లింపు షెడ్యూల్ ప్రకారం చేయాలి.", True, False),
        ("చెల్లింపు", "దయచేసి గడువు తేదీలోగా చెల్లించి, ఇన్వాయిస్ సంఖ్యను పేర్కొనండి.", False, True),
        ("పన్నులు", "{tax}", True, True),
        ("మార్పులు", "జాబితాలో లేని పనికి విడిగా కొటేషన్ ఇస్తాము. మీ రాతపూర్వక ఆమోదం తర్వాత అది మొదలవుతుంది.", True, False),
        ("చెల్లుబాటు", "ఈ కొటేషన్ చెల్లుబాటు తేదీ వరకు ధరలు వర్తిస్తాయి.", True, False),
    ],
    "hi": [
        ("समय-सीमा", "पहला भुगतान मिलने के बाद काम शुरू होता है। तिथियाँ समय पर स्वीकृति और साइट तक पहुँच पर निर्भर हैं।", True, False),
        ("भुगतान", "भुगतान, भुगतान अनुसूची के अनुसार देय हैं।", True, False),
        ("भुगतान", "कृपया देय तिथि तक भुगतान करें और चालान संख्या लिखें।", False, True),
        ("कर", "{tax}", True, True),
        ("बदलाव", "जो काम सूची में नहीं है उसका कोटेशन अलग से दिया जाता है और वह आपकी लिखित स्वीकृति के बाद शुरू होता है।", True, False),
        ("वैधता", "कीमतें इस कोटेशन की वैधता तिथि तक मान्य हैं।", True, False),
    ],
}


def seed_config(db: Session) -> list[str]:
    from hyd.models import DocumentSequence, ProjectTemplate, Role, RolePermission, TermsItem, TermsTemplate

    done = []
    for key, preset in ROLE_PRESETS.items():
        role = db.scalar(select(Role).where(Role.key == key))
        if role is None:
            role = Role(key=key, label=preset["label"])
            db.add(role)
            db.flush()
            done.append(f"role:{key}")
        have = set(db.scalars(select(RolePermission.permission).where(RolePermission.role_id == role.id)))
        # The owner preset always holds the full catalog; other presets are only created, never re-expanded,
        # so administrator edits to them are preserved.
        wanted = set(PERMISSIONS) if key == "owner" else (set(preset["permissions"]) if not have else set())
        for perm in sorted(wanted - have):
            db.add(RolePermission(role_id=role.id, permission=perm))
    for key, prefix in DEFAULT_PREFIXES.items():
        if not db.scalar(select(DocumentSequence).where(DocumentSequence.key == key)):
            db.add(DocumentSequence(key=key, prefix=prefix, padding=4, next_value=1, reset_yearly=key in (
                "invoice", "receipt", "quotation", "credit_note")))
            done.append(f"sequence:{key}")
    if not db.scalar(select(TermsItem.id).limit(1)):
        for locale, terms in SAVED_TERMS.items():
            db.add_all(TermsItem(locale=locale, title=title, body=body, sort=i, on_quotation=quotation, on_invoice=invoice)
                       for i, (title, body, quotation, invoice) in enumerate(terms, 1))
        done.append("saved terms")
    if not db.scalar(select(ProjectTemplate).where(ProjectTemplate.name == "Standard interior fit-out")):
        db.add(ProjectTemplate(name="Standard interior fit-out", stages=GENERIC_STAGES))
        done.append("template:standard")
    for loc, body in DRAFT_TERMS.items():
        name = f"Standard terms ({loc})"
        if not db.scalar(select(TermsTemplate).where(TermsTemplate.name == name)):
            db.add(TermsTemplate(name=name, locale=loc, kind="quotation", body=body, status="draft"))
            done.append(f"terms:{loc}")
    db.commit()
    return done


def create_admin(db: Session, email: str, name: str, password: str) -> None:
    from hyd.models import Role, User, UserRole

    problems = password_problems(password)
    if problems:
        raise SystemExit("Password rejected: " + "; ".join(problems))
    if db.scalar(select(User).where(func.lower(User.email) == email.lower())):
        raise SystemExit("A user with this email already exists")
    seed_config(db)
    owner = db.scalar(select(Role).where(Role.key == "owner"))
    u = User(email=email.strip(), display_name=name.strip(), password_hash=hash_password(password))
    db.add(u)
    db.flush()
    db.add(UserRole(user_id=u.id, role_id=owner.id))
    db.commit()


def invite_admin(db: Session, email: str, name: str) -> str:
    """Create the first administrator, or renew their link while they have no password yet. Returns the link."""
    from hyd.core.security import new_token, token_hash
    from hyd.models import Role, User, UserRole

    seed_config(db)
    u = db.scalar(select(User).where(func.lower(User.email) == email.strip().lower()))
    if u is None:
        if db.scalar(select(func.count()).select_from(User)):
            raise SystemExit("Users already exist; invite people from the People screen")
        u = User(email=email.strip().lower(), display_name=name.strip())
        db.add(u)
        db.flush()
        db.add(UserRole(user_id=u.id, role_id=db.scalar(select(Role.id).where(Role.key == "owner"))))
    elif u.password_hash:
        raise SystemExit("This user already has a password")
    raw = new_token()
    u.invite_token_hash, u.invite_expires_at = token_hash(raw), utcnow() + timedelta(days=7)
    db.commit()
    return f"{get_settings().allowed_origins[0]}/accept-invite?token={raw}"


def dev_fixtures(db: Session, password: str) -> dict:
    """Synthetic data with neutral role labels. Refuses to run outside development/test."""
    from hyd.models import (
        Client,
        Organization,
        Project,
        ProjectMember,
        Property,
        Role,
        Room,
        Stage,
        Task,
        User,
        UserRole,
    )

    env = get_settings().environment
    if env not in ("development", "test"):
        raise SystemExit("dev-fixtures only runs when HYD_ENVIRONMENT is development or test")
    problems = password_problems(password)
    if problems:
        raise SystemExit("Password rejected: " + "; ".join(problems))
    seed_config(db)
    if db.scalar(select(Organization)) is None:
        db.add(Organization(legal_name="Sample Interiors (development)", display_name="Sample Interiors",
                            address="Sample address line, Sample City", phone="+91 00000 00000",
                            email="office@example.com"))
    users = {}
    for key in ROLE_PRESETS:
        email = f"{key}@example.com"
        u = db.scalar(select(User).where(User.email == email))
        if u is None:
            u = User(email=email, display_name=f"Sample {ROLE_PRESETS[key]['label']}",
                     password_hash=hash_password(password))
            db.add(u)
            db.flush()
            db.add(UserRole(user_id=u.id, role_id=db.scalar(select(Role.id).where(Role.key == key))))
        users[key] = u
    db.flush()
    if not db.scalar(select(Project).where(Project.code == "PRJ-SAMPLE")):
        c = Client(name="Sample Client", phone="+91 00000 00001", preferred_language="en")
        db.add(c)
        db.flush()
        prop = Property(client_id=c.id, label="Sample apartment", address="Sample site address, Sample City")
        db.add(prop)
        db.flush()
        pr = Project(code="PRJ-SAMPLE", title="Sample 2BHK interior", client_id=c.id, property_id=prop.id,
                     status="active", manager_user_id=users["manager"].id, start_date=date.today(),
                     target_handover=date.today() + timedelta(days=60), site_address=prop.address)
        db.add(pr)
        db.flush()
        for key in ("manager", "designer", "supervisor", "worker"):
            db.add(ProjectMember(project_id=pr.id, user_id=users[key].id, responsibility=key))
        for i, name in enumerate(("Living room", "Kitchen", "Master bedroom")):
            db.add(Room(project_id=pr.id, name=name, room_type="other", sort=i))
        for i, st in enumerate(GENERIC_STAGES):
            s = Stage(project_id=pr.id, name=st["name"], weight=Decimal(st["weight"]), sort=i)
            db.add(s)
            db.flush()
            for t in st["tasks"]:
                db.add(Task(project_id=pr.id, stage_id=s.id, title=t["title"], weight=Decimal(t["weight"]),
                            assignee_id=users["worker"].id, planned_start=date.today() + timedelta(days=i * 7),
                            planned_due=date.today() + timedelta(days=i * 7 + 6)))
    db.commit()
    return {k: u.email for k, u in users.items()}


def _prompt_password() -> str:
    pw = os.environ.get("HYD_ADMIN_PASSWORD")  # for non-interactive provisioning; never stored
    if pw:
        return pw
    first = getpass.getpass("Password (min 12 chars, 3 character classes): ")
    if first != getpass.getpass("Repeat password: "):
        raise SystemExit("Passwords do not match")
    return first


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="hyd", description="HYD Studio operations")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("migrate")
    sub.add_parser("seed-config")
    ca = sub.add_parser("create-admin")
    ca.add_argument("--email", required=True)
    ca.add_argument("--name", required=True)
    ia = sub.add_parser("invite-admin")
    ia.add_argument("--email", required=True)
    ia.add_argument("--name", required=True)
    sub.add_parser("dev-fixtures")
    sub.add_parser("worker")
    sub.add_parser("backup-upload")
    bd = sub.add_parser("backup-download")
    bd.add_argument("--key", help="backup to fetch; the newest when omitted")
    args = parser.parse_args(argv)
    get_settings().require_secret()

    if args.cmd == "migrate":
        from alembic import command
        from alembic.config import Config

        cfg = Config()
        cfg.set_main_option("script_location", str(MIGRATIONS_DIR))
        command.upgrade(cfg, "head")
        return
    if args.cmd == "worker":
        from hyd.services.jobs import run_worker

        run_worker()
        return
    if args.cmd in ("backup-upload", "backup-download"):
        from hyd.services import backups

        if args.cmd == "backup-upload":
            print(backups.upload(sys.stdin.buffer))
        else:
            print(f"Restoring from {backups.download(sys.stdout.buffer, args.key)}", file=sys.stderr)
        return
    db = _db()
    try:
        if args.cmd == "seed-config":
            print("\n".join(seed_config(db)) or "already seeded")
        elif args.cmd == "create-admin":
            create_admin(db, args.email, args.name, _prompt_password())
            print(f"Administrator created at {utcnow():%Y-%m-%d %H:%M} UTC. Enable MFA after first sign-in.")
        elif args.cmd == "invite-admin":
            print(invite_admin(db, args.email, args.name))
        elif args.cmd == "dev-fixtures":
            pw = os.environ.get("HYD_DEV_PASSWORD")
            if not pw:
                raise SystemExit("Set HYD_DEV_PASSWORD (development only) to the password for sample accounts")
            for role, email in dev_fixtures(db, pw).items():
                print(f"{role:12s} {email}")
    finally:
        db.close()


if __name__ == "__main__":
    main(sys.argv[1:])
