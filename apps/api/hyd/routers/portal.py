"""Client portal API. Project-scoped access via link token + secret code; no conventional client accounts.

Nothing about the project is revealed before the code is verified. Every read is restricted to the grant's
project and to client-safe, published records. Quotation decisions are exactly APPROVE, REQUEST_CORRECTION
and REQUEST_NEW_QUOTATION — there is no rejection action.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, Header, Request, Response, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import and_, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from hyd.config import get_settings
from hyd.core.common import idem_lookup, idem_store, next_number, notify, setting, users_with_permission
from hyd.core.deps import CLIENT_COOKIE, SAFE_METHODS, audit
from hyd.core.errors import AppError, Conflict, Forbidden, NotFound, Unauthenticated, Validation
from hyd.core.security import constant_eq, new_token, token_hash
from hyd.core.serialize import jsonable, pick
from hyd.core.workflow import advance
from hyd.db import get_db, utcnow
from hyd.models import (
    AcceptanceRecord,
    AccessAttempt,
    AccessGrant,
    ChangeOrder,
    ChangeOrderLine,
    Client,
    ClientFeedback,
    ClientSession,
    CreditNote,
    DecisionRequest,
    DesignVersion,
    DocumentRecord,
    HandoverChecklist,
    HandoverItem,
    Invoice,
    InvoiceLine,
    MediaAsset,
    Organization,
    Payment,
    PaymentAllocation,
    Project,
    Publication,
    Quotation,
    QuotationResponse,
    QuotationVersion,
    Receipt,
    ServiceTicket,
    Stage,
    SurveyPublication,
    Task,
    User,
    WarrantyItem,
    WorkUpdate,
)
from hyd.routers.client_access import code_hash
from hyd.routers.estimates import apply_client_co_decision
from hyd.routers.media import read_upload, stream_media
from hyd.routers.quotes import accept_version, client_safe, pdf_response
from hyd.services.documents import with_paid_stamp
from hyd.services.invoicing import credit_notes_of
from hyd.services.media import store_upload
from hyd.services.storage import get_storage

router = APIRouter(prefix="/portal", tags=["client-portal"])

GENERIC = "The access link or code is not valid"
SOURCE_WINDOW = timedelta(minutes=15)
SOURCE_MAX_FAILURES = 30
QUOTE_ACTIONS = ("APPROVE", "REQUEST_CORRECTION", "REQUEST_NEW_QUOTATION")
CLIENT_QUOTE_STATES = ("issued", "correction_requested", "new_requested", "accepted", "converted", "expired",
                       "superseded")


class TooMany(AppError):
    status = 429

    def __init__(self):
        super().__init__("too_many_attempts", "Too many attempts. Wait a few minutes and try again.")


def _source(request: Request) -> str:
    ip = request.client.host if request.client else "unknown"
    return token_hash(f"src:{ip}")


# ---------------------------------------------------------------- verification
class VerifyIn(BaseModel):
    token: str = Field(min_length=10, max_length=200)
    code: str = Field(min_length=4, max_length=20)


@router.post("/verify")
def verify(body: VerifyIn, request: Request, response: Response, db: Session = Depends(get_db)):
    s = get_settings()
    now = utcnow()
    src = _source(request)
    recent = db.scalar(select(func.count()).select_from(AccessAttempt).where(
        AccessAttempt.source_hash == src, AccessAttempt.success.is_(False),
        AccessAttempt.created_at > now - SOURCE_WINDOW))
    if recent >= SOURCE_MAX_FAILURES:
        raise TooMany()
    g = db.scalar(select(AccessGrant).where(AccessGrant.token_hash == token_hash(body.token)))
    if g is not None and g.locked_until and g.locked_until > now:
        db.add(AccessAttempt(grant_id=g.id, source_hash=src, success=False))
        db.commit()
        raise TooMany()
    if g is not None:  # one at a time: a family may open the link together, and every wrong code has to count
        db.refresh(g, with_for_update=True)
        if g.locked_until and g.locked_until > now:
            raise TooMany()
    ok = (g is not None and g.status == "active" and g.expires_at > now
          and constant_eq(code_hash(g.id, body.code), g.code_hash))
    db.add(AccessAttempt(grant_id=g.id if g else None, source_hash=src, success=ok))
    if not ok:
        if g is not None:
            g.failed_attempts += 1
            if g.failed_attempts >= s.client_max_failed_attempts:
                g.locked_until = now + timedelta(minutes=s.client_lockout_minutes)
                g.failed_attempts = 0
                audit(db, "client_access.locked", "access_grant", g.id, grant_id=g.id, project_id=g.project_id)
        db.commit()
        raise Unauthenticated(GENERIC, code="wrong_access_code")
    g.failed_attempts, g.locked_until, g.last_used_at = 0, None, now
    raw, csrf = new_token(), new_token(24)
    minutes = g.session_minutes
    expires = min(now + timedelta(minutes=minutes), g.expires_at)
    sess = ClientSession(grant_id=g.id, project_id=g.project_id, token_hash=token_hash(raw), csrf_token=csrf,
                         expires_at=expires, grant_rotation_marker=g.rotated_at)
    db.add(sess)
    audit(db, "client_access.verified", "access_grant", g.id, grant_id=g.id, project_id=g.project_id)
    db.commit()
    response.set_cookie(CLIENT_COOKIE, raw, max_age=int((expires - now).total_seconds()), httponly=True,
                        secure=s.cookie_secure, samesite="strict", path="/api/v1/portal")
    response.headers["Cache-Control"] = "no-store"
    return {"csrf_token": csrf, "expires_at": expires.isoformat()}


@dataclass
class ClientCtx:
    session: ClientSession
    grant: AccessGrant

    @property
    def project_id(self) -> uuid.UUID:
        return self.grant.project_id


def client(request: Request, db: Session = Depends(get_db)) -> ClientCtx:
    raw = request.cookies.get(CLIENT_COOKIE)
    if not raw:
        raise Unauthenticated("Enter your access code to continue", code="portal_signed_out")
    sess = db.scalar(select(ClientSession).where(ClientSession.token_hash == token_hash(raw)))
    now = utcnow()
    if sess is None or sess.revoked_at is not None or sess.expires_at <= now:
        raise Unauthenticated("Your session has ended. Enter your access code again.", code="portal_signed_out")
    g = db.get(AccessGrant, sess.grant_id)
    if (g is None or g.status != "active" or g.expires_at <= now or g.project_id != sess.project_id
            or g.rotated_at != sess.grant_rotation_marker):
        raise Unauthenticated("Your session has ended. Enter your access code again.", code="portal_signed_out")
    if request.method not in SAFE_METHODS and not constant_eq(request.headers.get("x-csrf-token", ""),
                                                              sess.csrf_token):
        raise Forbidden("Security check failed. Reload the page.", code="csrf_failed")
    return ClientCtx(session=sess, grant=g)


@router.get("/session")
def session_info(c: ClientCtx = Depends(client)):
    return {"csrf_token": c.session.csrf_token, "expires_at": c.session.expires_at.isoformat()}


@router.post("/logout")
def logout(response: Response, c: ClientCtx = Depends(client), db: Session = Depends(get_db)):
    c.session.revoked_at = utcnow()
    db.commit()
    response.delete_cookie(CLIENT_COOKIE, path="/api/v1/portal")
    return {"ok": True}


# ---------------------------------------------------------------- helpers
def _media_ref(mid) -> dict | None:
    if not mid:
        return None
    return {"id": str(mid), "url": f"/api/v1/portal/media/{mid}?variant=web",
            "thumb_url": f"/api/v1/portal/media/{mid}?variant=thumb",
            "original_url": f"/api/v1/portal/media/{mid}"}


def _client_media_ids(db: Session, c: ClientCtx) -> set[uuid.UUID]:
    pid = c.project_id
    ids = set(db.scalars(select(Publication.media_id).where(Publication.project_id == pid,
                                                            Publication.status == "published",
                                                            Publication.media_id.is_not(None))))
    ids |= set(db.scalars(select(DocumentRecord.media_id).where(DocumentRecord.project_id == pid,
                                                                DocumentRecord.client_visible.is_(True))))
    for v in db.scalars(select(DesignVersion).where(DesignVersion.project_id == pid, DesignVersion.status.in_(
            ["awaiting_client", "approved", "changes_requested"]))):
        ids |= {uuid.UUID(str(x)) for x in v.media_ids}
    for co in db.scalars(select(ChangeOrder).where(ChangeOrder.project_id == pid, ChangeOrder.status.in_(
            ["owner_approved", "client_approved", "client_declined", "applied"]))):
        ids |= {uuid.UUID(str(x)) for x in co.media_ids}
    ids |= set(db.scalars(select(MediaAsset.id).where(MediaAsset.project_id == pid,
                                                      MediaAsset.uploaded_by_grant == c.grant.id)))
    cl = db.scalar(select(HandoverChecklist).where(HandoverChecklist.project_id == pid))
    if cl and cl.package_media_id:
        ids.add(cl.package_media_id)
    return ids


@router.get("/media/{mid}")
def portal_media(mid: uuid.UUID, variant: str | None = None, download: bool = False,
                 c: ClientCtx = Depends(client), db: Session = Depends(get_db)):
    m = db.get(MediaAsset, mid)
    if m is None or m.project_id != c.project_id or mid not in _client_media_ids(db, c):
        raise NotFound("File")
    return stream_media(db, m, variant, download)


def _org(db: Session) -> dict:
    org = db.scalar(select(Organization))
    if org is None:
        return {}
    return {"display_name": org.display_name, "phone": org.phone, "email": org.email,
            "logo_url": "/api/v1/public/logo" if org.logo_media_id else None}


# ---------------------------------------------------------------- dashboard
@router.get("/project")
def project(c: ClientCtx = Depends(client), db: Session = Depends(get_db)):
    pr = db.get(Project, c.project_id)
    manager = db.get(User, pr.manager_user_id) if pr.manager_user_id else None
    # Per stage the client sees what was verified when the progress was last published, never what has happened since.
    verified_at = (select(func.max(WorkUpdate.reviewed_at))
                   .where(WorkUpdate.task_id == Task.id, WorkUpdate.decision == "verified").correlate(Task).scalar_subquery())
    shown = and_(Task.status == "verified", verified_at <= (pr.published_progress_at or pr.created_at))
    done = dict(db.execute(
        select(Task.stage_id, func.coalesce(func.sum(Task.weight).filter(shown), 0) * 100 / func.sum(Task.weight))
        .where(Task.project_id == pr.id).group_by(Task.stage_id)).tuples().all())
    stages = []
    for s in db.scalars(select(Stage).where(Stage.project_id == pr.id).order_by(Stage.sort)):
        window = db.execute(select(func.min(Task.planned_start), func.max(func.coalesce(Task.revised_due,
                                                                                        Task.planned_due)))
                            .where(Task.stage_id == s.id)).one()
        stages.append({"id": str(s.id), "name": s.name, "planned_start": window[0], "planned_end": window[1],
                       "milestone_status": s.milestone_status, "completion": round(done.get(s.id) or 0)})
    decisions = db.scalar(select(func.count()).select_from(DecisionRequest).where(
        DecisionRequest.project_id == pr.id, DecisionRequest.status == "pending"))
    quotes_pending = db.scalar(select(func.count()).select_from(QuotationVersion).where(
        QuotationVersion.project_id == pr.id, QuotationVersion.status == "issued"))
    return jsonable({
        "project": {"code": pr.code, "title": pr.title, "status": pr.status, "site_address": pr.site_address,
                    "start_date": pr.start_date, "target_handover": pr.target_handover,
                    "revised_handover": pr.revised_handover, "progress": pr.published_progress,
                    "progress_updated_at": pr.published_progress_at},
        "manager": {"name": manager.display_name if manager else None, "phone": pr.manager_contact_phone},
        "organization": _org(db), "stages": stages,
        "pending": {"decisions": decisions, "quotations": quotes_pending},
        "deadlines": _deadlines(db, pr.id), "payments": _payment_summary(db, pr),
        "access": {"label": c.grant.label, "session_expires_at": c.session.expires_at},
    })


def _deadlines(db: Session, pid: uuid.UUID) -> list[dict]:
    out = []
    for d in db.scalars(select(DecisionRequest).where(DecisionRequest.project_id == pid,
                                                      DecisionRequest.status == "pending")):
        out.append({"kind": "decision", "title": d.title, "due": d.due_date, "ref": str(d.id)})
    for v in db.scalars(select(QuotationVersion).where(QuotationVersion.project_id == pid,
                                                       QuotationVersion.status == "issued")):
        out.append({"kind": "quotation", "title": f"{v.issued_snapshot.get('number')} R{v.revision}",
                    "due": v.valid_until, "ref": str(v.id)})
    for inv in db.scalars(select(Invoice).where(Invoice.project_id == pid,
                                                Invoice.status.in_(["issued", "partially_paid"]))):
        out.append({"kind": "invoice", "title": inv.number, "due": inv.due_date, "ref": str(inv.id),
                    "amount": inv.payable - inv.paid})
    return sorted(out, key=lambda x: (x["due"] is None, x["due"] or date.max))


def _payment_summary(db: Session, pr: Project) -> dict:
    invoices = db.scalars(select(Invoice).where(Invoice.project_id == pr.id,
                                                Invoice.status.in_(["issued", "partially_paid", "paid"]))).all()
    invoiced = sum((i.payable for i in invoices), Decimal(0))
    paid = sum((i.paid for i in invoices), Decimal(0))
    return {"contract_value": pr.contract_value, "invoiced": invoiced, "verified_paid": paid,
            "outstanding": invoiced - paid}


@router.get("/updates")
def updates(c: ClientCtx = Depends(client), db: Session = Depends(get_db)):
    rows = db.scalars(select(Publication).where(Publication.project_id == c.project_id,
                                                Publication.status == "published")
                      .order_by(Publication.published_at.desc()).limit(300))
    out = []
    for x in rows:
        m = db.get(MediaAsset, x.media_id) if x.media_id else None
        out.append({"id": str(x.id), "kind": x.kind, "title": x.title, "body": x.body,
                    "published_at": x.published_at, "media": _media_ref(x.media_id),
                    "caption": m.caption if m else None, "mime": m.mime if m else None,
                    "taken_at": m.taken_at if m else None})
    return jsonable(out)


@router.get("/measurements")
def measurements(c: ClientCtx = Depends(client), db: Session = Depends(get_db)):
    pub = db.scalar(select(SurveyPublication).where(SurveyPublication.project_id == c.project_id,
                                                    SurveyPublication.withdrawn_at.is_(None))
                    .order_by(SurveyPublication.created_at.desc()))
    return jsonable({"published_at": pub.created_at, "snapshot": pub.snapshot} if pub else None)


# ---------------------------------------------------------------- quotations
def _quote_out(db: Session, v: QuotationVersion, pr: Project) -> dict:
    resp = db.scalar(select(QuotationResponse).where(QuotationResponse.version_id == v.id))
    expired = v.valid_until is not None and v.valid_until < date.today()
    actionable = v.status == "issued" and not expired and resp is None and pr.accepted_quotation_version_id is None
    return {"id": str(v.id), "revision": v.revision, "status": "expired" if v.status == "issued" and expired
            else v.status, "valid_until": v.valid_until, "issued_at": v.issued_at, "row_version": v.row_version,
            "snapshot": client_safe(v.issued_snapshot), "has_pdf": v.document_media_id is not None,
            "allowed_actions": list(QUOTE_ACTIONS) if actionable else [],
            "response": pick(resp, ["action", "note", "requested_discount_percent", "created_at", "staff_reply"])
            if resp else None}


@router.get("/quotations")
def quotations(c: ClientCtx = Depends(client), db: Session = Depends(get_db)):
    pr = db.get(Project, c.project_id)
    rows = db.scalars(select(QuotationVersion).where(QuotationVersion.project_id == pr.id,
                                                     QuotationVersion.status.in_(CLIENT_QUOTE_STATES),
                                                     QuotationVersion.issued_snapshot.is_not(None))
                      .order_by(QuotationVersion.quotation_id, QuotationVersion.revision.desc()))
    return jsonable([_quote_out(db, v, pr) for v in rows])


def _client_quote(db: Session, c: ClientCtx, vid: uuid.UUID) -> QuotationVersion:
    v = db.get(QuotationVersion, vid)
    if v is None or v.project_id != c.project_id or v.status not in CLIENT_QUOTE_STATES or not v.issued_snapshot:
        raise NotFound("Quotation")
    return v


@router.get("/quotations/{vid}/pdf")
def quotation_pdf(vid: uuid.UUID, inline: bool = False, c: ClientCtx = Depends(client),
                  db: Session = Depends(get_db)):
    v = _client_quote(db, c, vid)
    if not v.document_media_id:
        raise NotFound("Document")
    m = db.get(MediaAsset, v.document_media_id)
    q = db.get(Quotation, v.quotation_id)
    return pdf_response(get_storage().get(m.storage_key), f"{q.number}_R{v.revision}.pdf", inline)


class QuoteResponseIn(BaseModel):
    action: Literal["APPROVE", "REQUEST_CORRECTION", "REQUEST_NEW_QUOTATION"]
    row_version: int
    note: str | None = Field(default=None, max_length=4000)
    referenced_line_ids: list[uuid.UUID] = Field(default_factory=list, max_length=200)
    proposed_total: Decimal | None = Field(default=None, ge=0)
    # Asking for a discount is a correction request that names a percentage; it is not a fourth action.
    requested_discount_percent: Decimal | None = Field(default=None, gt=0, lt=100, decimal_places=2)
    confirm: bool = False


@router.post("/quotations/{vid}/respond")
def respond_quotation(vid: uuid.UUID, body: QuoteResponseIn, c: ClientCtx = Depends(client),
                      idempotency_key: str | None = Header(default=None), db: Session = Depends(get_db)):
    scope = f"grant:{c.grant.id}:quote_respond:{vid}"
    if (prev := idem_lookup(db, scope, idempotency_key)) is not None:
        return prev
    v = _client_quote(db, c, vid)
    if v.row_version != body.row_version:
        raise Conflict("stale_version", "This quotation was updated. Reload to see the latest revision.")
    if db.scalar(select(QuotationResponse.id).where(QuotationResponse.version_id == v.id)):
        raise Conflict("already_responded", "A response was already recorded for this revision")
    pr = db.get(Project, v.project_id)
    asked = body.requested_discount_percent
    if asked is not None and body.action != "REQUEST_CORRECTION":
        raise Validation("A discount is asked for as a correction", {"requested_discount_percent": "invalid"},
                         code="unknown_choice")
    if body.action == "APPROVE":
        if not body.confirm:
            raise Validation("Confirm that you approve this exact revision", {"confirm": "required"}, code="confirm_needed")
        accept_version(db, v, grant_id=c.grant.id, session_id=c.session.id, note=body.note,
                       confirmation=f"Approved revision {v.revision} via private client access "
                                    f"({c.grant.label}); document sha256 {v.document_sha256}")
    else:
        if v.status != "issued":
            raise Validation("Only the current issued revision can receive a response", code="quote_not_open")
        if v.valid_until and v.valid_until < date.today():
            raise Validation("This quotation has expired; request a new quotation from the team",
                             code="quote_expired")
        if asked is None and not (body.note or "").strip():
            raise Validation("Describe what should change", {"note": "required"}, code="explain_needed")
        valid_lines = {str(x) for x in (ln.get("id") for ln in v.issued_snapshot.get("lines", [])) if x}
        if any(str(x) not in valid_lines for x in body.referenced_line_ids):
            raise Validation("Referenced items do not belong to this quotation", {"referenced_line_ids": "invalid"},
                             code="wrong_project")
        target = "correction_requested" if body.action == "REQUEST_CORRECTION" else "new_requested"
        advance("quotation", v, target, body.action.lower())
        resp = QuotationResponse(id=uuid.uuid4(), version_id=v.id, project_id=v.project_id, action=body.action,
                                 note=body.note, proposed_total=body.proposed_total, requested_discount_percent=asked,
                                 referenced_line_ids=[str(x) for x in body.referenced_line_ids],
                                 grant_id=c.grant.id, client_session_id=c.session.id,
                                 document_sha256=v.document_sha256)
        db.add(resp)
        percent = f"{asked.normalize():f}%" if asked is not None else None
        detail = " · ".join(x for x in (percent, db.get(Client, pr.client_id).name, v.issued_snapshot.get("number"),
                                        (body.note or "").strip()[:200]) if x)
        kind, title = (("quotation.discount_request", f"Client asked for a {percent} discount") if percent else
                       ("quotation.client_request", "Client requested a quotation change"))
        notify(db, users_with_permission(db, "quote.manage", pr.id) + users_with_permission(db, "quote.issue", pr.id),
               kind, title, body=detail, link=f"/quotation-requests/{resp.id}", project_id=pr.id)
    try:
        db.flush()
    except IntegrityError as e:
        db.rollback()
        raise Conflict("already_responded", "A response was already recorded for this revision") from e
    audit(db, f"quotation.client_{body.action.lower()}", "quotation_version", v.id, grant_id=c.grant.id,
          project_id=v.project_id, revision=v.revision)
    out = jsonable(_quote_out(db, v, pr))
    idem_store(db, scope, idempotency_key, out)
    db.commit()
    return out


# ---------------------------------------------------------------- invoices, payments, receipts
@router.get("/invoices")
def invoices(c: ClientCtx = Depends(client), db: Session = Depends(get_db)):
    out = []
    sent = db.scalars(select(Invoice).where(Invoice.project_id == c.project_id,
                                            Invoice.status.in_(["issued", "partially_paid", "paid"]))
                      .order_by(Invoice.invoice_date)).all()
    notes = credit_notes_of(db, [i.id for i in sent])
    for inv in sent:
        lines = [pick(ln, ["description", "net", "tax_rate", "tax"])
                 for ln in db.scalars(select(InvoiceLine).where(InvoiceLine.invoice_id == inv.id))]
        overdue = inv.status != "paid" and inv.due_date and inv.due_date < date.today()
        out.append({**pick(inv, ["id", "number", "kind", "label", "status", "invoice_date", "due_date", "net", "tax",
                                 "total", "credited", "paid", "payment_instructions"]),
                    "balance": inv.payable - inv.paid, "overdue": bool(overdue), "lines": lines,
                    "credit_notes": [pick(n, ["id", "number", "note_date", "total", "reason"])
                                     for n in notes[inv.id] if n.status == "issued"]})
    payments = []
    for pay in db.scalars(select(Payment).where(Payment.project_id == c.project_id, Payment.kind == "payment",
                                                Payment.status == "verified").order_by(Payment.paid_on)):
        rc = db.scalar(select(Receipt).where(Receipt.payment_id == pay.id, Receipt.status == "valid"))
        allocs = db.execute(select(Invoice.number, PaymentAllocation.amount)
                            .join(Invoice, Invoice.id == PaymentAllocation.invoice_id)
                            .where(PaymentAllocation.payment_id == pay.id)).all()
        payments.append({**pick(pay, ["id", "amount", "method", "paid_on"]),
                         "receipt": {"id": str(rc.id), "number": rc.number} if rc else None,
                         "allocations": [{"invoice": n, "amount": a} for n, a in allocs]})
    pr = db.get(Project, c.project_id)
    return jsonable({"summary": _payment_summary(db, pr), "invoices": out, "payments": payments})


@router.get("/invoices/{iid}/pdf")
def invoice_pdf(iid: uuid.UUID, inline: bool = False, c: ClientCtx = Depends(client), db: Session = Depends(get_db)):
    inv = db.get(Invoice, iid)
    if (inv is None or inv.project_id != c.project_id or inv.status not in ("issued", "partially_paid", "paid")
            or not inv.document_media_id):
        raise NotFound("Invoice")
    m = db.get(MediaAsset, inv.document_media_id)
    return pdf_response(with_paid_stamp(db, inv, get_storage().get(m.storage_key)), f"{inv.number}.pdf", inline)


@router.get("/credit-notes/{cid}/pdf")
def credit_note_pdf(cid: uuid.UUID, inline: bool = False, c: ClientCtx = Depends(client), db: Session = Depends(get_db)):
    n = db.get(CreditNote, cid)
    if n is None or n.project_id != c.project_id or n.status != "issued" or not n.document_media_id:
        raise NotFound("Credit note")
    return pdf_response(get_storage().get(db.get(MediaAsset, n.document_media_id).storage_key), f"{n.number}.pdf", inline)


@router.get("/receipts/{rid}/pdf")
def receipt_pdf(rid: uuid.UUID, inline: bool = False, c: ClientCtx = Depends(client), db: Session = Depends(get_db)):
    rc = db.get(Receipt, rid)
    if rc is None or rc.project_id != c.project_id or rc.status != "valid" or not rc.document_media_id:
        raise NotFound("Receipt")
    m = db.get(MediaAsset, rc.document_media_id)
    return pdf_response(get_storage().get(m.storage_key), f"{rc.number}.pdf", inline)


# ---------------------------------------------------------------- design and change-order decisions
def _decision_out(db: Session, d: DecisionRequest) -> dict:
    out = {**pick(d, ["id", "kind", "title", "description", "due_date", "status", "response_note", "responded_at",
                      "row_version"]), "media": [], "change_order": None}
    if d.design_version_id:
        v = db.get(DesignVersion, d.design_version_id)
        out["media"] = [_media_ref(x) for x in v.media_ids]
        out["design"] = {"version": v.version, "notes": v.notes, "status": v.status}
    if d.change_order_id:
        co = db.get(ChangeOrder, d.change_order_id)
        lines = [pick(ln, ["description", "unit", "quantity", "rate"])
                 for ln in db.scalars(select(ChangeOrderLine).where(ChangeOrderLine.change_order_id == co.id))]
        out["change_order"] = {"number": co.number, "kind": co.kind, "net_impact": co.net_impact,
                               "tax_impact": co.tax_impact, "total_impact": co.net_impact + co.tax_impact,
                               "schedule_impact_days": co.schedule_impact_days, "lines": lines}
        out["media"] = [_media_ref(x) for x in co.media_ids]
    out["allowed_actions"] = (["approve", "decline"] if d.kind == "change_order" else ["approve", "changes_requested"]
                              ) if d.status == "pending" else []
    return out


@router.get("/decisions")
def decisions(c: ClientCtx = Depends(client), db: Session = Depends(get_db)):
    rows = db.scalars(select(DecisionRequest).where(DecisionRequest.project_id == c.project_id,
                                                    DecisionRequest.status != "withdrawn")
                      .order_by(DecisionRequest.status != "pending", DecisionRequest.due_date.nulls_last()))
    return jsonable([_decision_out(db, d) for d in rows])


class DecisionIn(BaseModel):
    decision: Literal["approve", "changes_requested", "decline"]
    note: str | None = Field(default=None, max_length=4000)
    row_version: int
    confirm: bool = False


@router.post("/decisions/{did}/respond")
def respond_decision(did: uuid.UUID, body: DecisionIn, c: ClientCtx = Depends(client),
                     idempotency_key: str | None = Header(default=None), db: Session = Depends(get_db)):
    scope = f"grant:{c.grant.id}:decision:{did}"
    if (prev := idem_lookup(db, scope, idempotency_key)) is not None:
        return prev
    d = db.get(DecisionRequest, did)
    if d is None or d.project_id != c.project_id:
        raise NotFound("Decision")
    if d.row_version != body.row_version:
        raise Conflict("stale_version", "This request was updated. Reload and review it again.")
    if d.status != "pending":
        raise Conflict("already_responded", "A response was already recorded")
    allowed = {"approve", "decline"} if d.kind == "change_order" else {"approve", "changes_requested"}
    if body.decision not in allowed:
        raise Validation("This response is not available for this request", {"decision": "invalid"}, code="unknown_choice")
    if body.decision == "approve" and not body.confirm:
        raise Validation("Confirm your approval", {"confirm": "required"}, code="confirm_needed")
    if body.decision != "approve" and not (body.note or "").strip():
        raise Validation("Add a note explaining the change", {"note": "required"}, code="explain_needed")
    now = utcnow()
    if d.kind == "change_order":
        co = db.get(ChangeOrder, d.change_order_id)
        apply_client_co_decision(db, co, body.decision, body.note, c.grant.id)
        notify(db, users_with_permission(db, "changeorder.approve", d.project_id), "change_order.client_decision",
               f"Client {'approved' if body.decision == 'approve' else 'declined'} {co.number}",
               link=f"/change-orders/{co.id}", project_id=d.project_id)
    else:
        if d.design_version_id:
            v = db.get(DesignVersion, d.design_version_id)
            advance("design", v, "approved" if body.decision == "approve" else "changes_requested", body.decision)
            v.client_feedback, v.decided_at, v.decided_grant_id = body.note, now, c.grant.id
        d.status = "approved" if body.decision == "approve" else "changes_requested"
        d.response_note, d.responded_at, d.grant_id = body.note, now, c.grant.id
        notify(db, users_with_permission(db, "design.manage", d.project_id), "decision.client_response",
               f"Client responded: {d.title}", body=body.note,
               link=f"/designs/{d.design_version_id}" if d.design_version_id else f"/decisions/{d.id}",
               project_id=d.project_id)
    if body.decision == "approve":
        db.add(AcceptanceRecord(project_id=d.project_id, kind="change_order" if d.kind == "change_order" else "design",
                                reference_id=d.change_order_id or d.design_version_id or d.id, grant_id=c.grant.id,
                                note=body.note, confirmation_text=f"Approved '{d.title}' via private client access "
                                                                   f"({c.grant.label})"))
    audit(db, f"decision.client_{body.decision}", "decision_request", d.id, grant_id=c.grant.id,
          project_id=d.project_id)
    db.flush()
    out = jsonable(_decision_out(db, d))
    idem_store(db, scope, idempotency_key, out)
    db.commit()
    return out


# ---------------------------------------------------------------- documents, feedback, reference uploads
@router.get("/documents")
def documents(c: ClientCtx = Depends(client), db: Session = Depends(get_db)):
    rows = db.scalars(select(DocumentRecord).where(DocumentRecord.project_id == c.project_id,
                                                   DocumentRecord.client_visible.is_(True))
                      .order_by(DocumentRecord.category, DocumentRecord.title)).all()
    replaced = {d.previous_id for d in rows if d.previous_id}
    out = []
    for d in rows:
        if d.id in replaced:
            continue
        m = db.get(MediaAsset, d.media_id)
        out.append({**pick(d, ["id", "title", "category", "version", "created_at"]), "mime": m.mime,
                    "media": _media_ref(d.media_id)})
    return jsonable(out)


class FeedbackIn(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    media_ids: list[uuid.UUID] = Field(default_factory=list, max_length=10)


@router.get("/feedback")
def list_feedback(c: ClientCtx = Depends(client), db: Session = Depends(get_db)):
    rows = db.scalars(select(ClientFeedback).where(ClientFeedback.project_id == c.project_id)
                      .order_by(ClientFeedback.created_at.desc()).limit(200))
    return jsonable([{**pick(f, ["id", "message", "status", "response", "created_at"]),
                      "media": [_media_ref(x) for x in f.media_ids]} for f in rows])


@router.post("/feedback", status_code=201)
def send_feedback(body: FeedbackIn, c: ClientCtx = Depends(client), db: Session = Depends(get_db)):
    for mid in body.media_ids:
        m = db.get(MediaAsset, mid)
        if m is None or m.project_id != c.project_id or m.uploaded_by_grant != c.grant.id:
            raise Validation("Attach only photos you uploaded", {"media_ids": "invalid"}, code="wrong_project")
    f = ClientFeedback(project_id=c.project_id, grant_id=c.grant.id, message=body.message,
                       media_ids=[str(x) for x in body.media_ids])
    db.add(f)
    db.flush()
    pr = db.get(Project, c.project_id)
    notify(db, [pr.manager_user_id] + users_with_permission(db, "projects.manage", pr.id), "client.feedback",
           "New message from the client", body=body.message[:300], link=f"/client-messages/{f.id}",
           project_id=pr.id)
    audit(db, "client.feedback", "client_feedback", f.id, grant_id=c.grant.id, project_id=pr.id)
    db.commit()
    return jsonable(pick(f, ["id", "message", "status", "created_at"]))


@router.post("/uploads", status_code=201)
def upload_reference(file: UploadFile = File(...), caption: str | None = Form(None, max_length=1000),
                     c: ClientCtx = Depends(client), db: Session = Depends(get_db)):
    limit = int(setting(db, "uploads.client_reference_max_per_day") or 20)
    today = db.scalar(select(func.count()).select_from(MediaAsset).where(
        MediaAsset.uploaded_by_grant == c.grant.id, MediaAsset.created_at > utcnow() - timedelta(days=1)))
    if today >= limit:
        raise TooMany()
    m = store_upload(db, data=read_upload(file), filename=file.filename, kind="reference", project_id=c.project_id,
                     grant_id=c.grant.id, caption=caption)
    pr = db.get(Project, c.project_id)
    notify(db, [pr.manager_user_id] + users_with_permission(db, "design.manage", pr.id), "client.reference_upload",
           "Client uploaded a reference photo", link=f"/client-uploads/{m.id}", project_id=pr.id)
    audit(db, "client.reference_uploaded", "media", m.id, grant_id=c.grant.id, project_id=pr.id)
    db.commit()
    return {"id": str(m.id), "media": _media_ref(m.id), "caption": m.caption}


@router.get("/uploads")
def my_uploads(c: ClientCtx = Depends(client), db: Session = Depends(get_db)):
    rows = db.scalars(select(MediaAsset).where(MediaAsset.project_id == c.project_id,
                                               MediaAsset.uploaded_by_grant.is_not(None))
                      .order_by(MediaAsset.created_at.desc()).limit(200))
    return jsonable([{"id": str(m.id), "caption": m.caption, "created_at": m.created_at,
                      "media": _media_ref(m.id)} for m in rows])


# ---------------------------------------------------------------- handover, warranty, service
@router.get("/handover")
def handover(c: ClientCtx = Depends(client), db: Session = Depends(get_db)):
    pr = db.get(Project, c.project_id)
    cl = db.scalar(select(HandoverChecklist).where(HandoverChecklist.project_id == pr.id))
    items = []
    if cl:
        items = [{"label": i.label, "done": i.done, "waived": i.waived}
                 for i in db.scalars(select(HandoverItem).where(HandoverItem.checklist_id == cl.id)
                                     .order_by(HandoverItem.sort))]
    accepted = db.scalar(select(AcceptanceRecord).where(AcceptanceRecord.project_id == pr.id,
                                                        AcceptanceRecord.kind == "handover"))
    warranty = [pick(w, ["id", "title", "coverage", "start_date", "end_date", "care_instructions"])
                for w in db.scalars(select(WarrantyItem).where(WarrantyItem.project_id == pr.id)
                                    .order_by(WarrantyItem.end_date))]
    return jsonable({
        "project_status": pr.status, "checklist": items, "finalized": bool(cl and cl.status == "finalized"),
        "package": _media_ref(cl.package_media_id) if cl and cl.package_media_id else None,
        "can_accept": pr.status == "handover_ready" and accepted is None,
        "accepted_at": accepted.created_at if accepted else None, "warranty": warranty,
    })


class AcceptIn(BaseModel):
    confirm: bool
    note: str | None = Field(default=None, max_length=2000)


@router.post("/handover/accept")
def accept_handover(body: AcceptIn, c: ClientCtx = Depends(client), db: Session = Depends(get_db)):
    pr = db.get(Project, c.project_id)
    if not body.confirm:
        raise Validation("Confirm the walkthrough and acceptance", {"confirm": "required"}, code="confirm_needed")
    if pr.status != "handover_ready":
        raise Validation("Handover is not ready for acceptance yet", code="handover_not_ready")
    if db.scalar(select(AcceptanceRecord.id).where(AcceptanceRecord.project_id == pr.id,
                                                   AcceptanceRecord.kind == "handover")):
        raise Conflict("already_responded", "Handover acceptance was already recorded")
    db.add(AcceptanceRecord(project_id=pr.id, kind="handover", grant_id=c.grant.id, note=body.note,
                            confirmation_text=f"Client confirmed handover via private client access "
                                              f"({c.grant.label})"))
    cl = db.scalar(select(HandoverChecklist).where(HandoverChecklist.project_id == pr.id))
    if cl:
        item = db.scalar(select(HandoverItem).where(HandoverItem.checklist_id == cl.id,
                                                    HandoverItem.key == "client_acceptance"))
        if item and not item.done:
            item.done, item.done_at, item.note = True, utcnow(), "Confirmed by the client in the portal"
    notify(db, users_with_permission(db, "handover.finalize", pr.id), "handover.client_accepted",
           "Client accepted the handover", link=f"/projects/{pr.id}/handover", project_id=pr.id)
    audit(db, "handover.client_accepted", "project", pr.id, grant_id=c.grant.id, project_id=pr.id)
    db.commit()
    return {"ok": True}


class TicketIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=4000)
    warranty_item_id: uuid.UUID | None = None


@router.get("/tickets")
def tickets(c: ClientCtx = Depends(client), db: Session = Depends(get_db)):
    rows = db.scalars(select(ServiceTicket).where(ServiceTicket.project_id == c.project_id)
                      .order_by(ServiceTicket.created_at.desc()))
    return jsonable([pick(t, ["id", "number", "title", "description", "status", "scheduled_for", "resolution",
                              "chargeable", "charge_amount", "created_at"]) for t in rows])


@router.post("/tickets", status_code=201)
def raise_ticket(body: TicketIn, c: ClientCtx = Depends(client), db: Session = Depends(get_db)):
    pr = db.get(Project, c.project_id)
    if pr.status not in ("handed_over", "archived"):
        raise Validation("Service requests open after handover; message the team for anything before that",
                         code="not_handed_over")
    if body.warranty_item_id:
        w = db.get(WarrantyItem, body.warranty_item_id)
        if w is None or w.project_id != pr.id:
            raise Validation("Unknown warranty item", {"warranty_item_id": "invalid"}, code="unknown_choice")
    t = ServiceTicket(project_id=pr.id, warranty_item_id=body.warranty_item_id, number=next_number(db,
                      "service_ticket"), title=body.title, description=body.description,
                      raised_by_grant=c.grant.id)
    db.add(t)
    db.flush()
    notify(db, users_with_permission(db, "warranty.manage", pr.id), "service.ticket_raised",
           f"Service request {t.number}", body=body.title, link=f"/service/{t.id}", project_id=pr.id)
    audit(db, "service.ticket_raised", "service_ticket", t.id, grant_id=c.grant.id, project_id=pr.id)
    db.commit()
    return jsonable(pick(t, ["id", "number", "title", "status", "created_at"]))
