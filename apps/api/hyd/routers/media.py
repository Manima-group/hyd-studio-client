"""Private media library, authorized streaming, the client publication gate and the document library."""

import uuid
from collections import OrderedDict
from collections.abc import Callable
from datetime import datetime
from threading import Lock

from fastapi import APIRouter, Depends, File, Form, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from hyd.config import get_settings
from hyd.core.bulk import load
from hyd.core.common import PageParams, notify, page_params, paginate, users_with_permission
from hyd.core.deps import Principal, audit, ensure_project, get_or_404, load_scoped, principal
from hyd.core.errors import Forbidden, NotFound, Validation
from hyd.core.serialize import dump
from hyd.core.workflow import advance
from hyd.db import get_db, utcnow
from hyd.models import DocumentRecord, MediaAsset, MediaDerivative, Publication, Room, SiteVisit, Stage, Task
from hyd.services.media import ALLOWED, store_upload
from hyd.services.storage import get_storage

router = APIRouter(tags=["media"])

# Kinds that carry financial evidence are restricted to finance roles even inside a project.
FINANCE_KINDS = {"bill", "generated"}
DOC_CATEGORIES = {"drawing", "contract", "specification", "warranty", "manual", "as_built", "permit", "other"}


def read_upload(file: UploadFile) -> bytes:
    """Read at most the configured limit (+1 byte, so oversize files are detected without loading them fully)."""
    s = get_settings()
    limit = max(s.upload_max_bytes, s.video_max_bytes)
    data = file.file.read(limit + 1)
    if len(data) > limit:
        raise Validation("The file is larger than allowed", code="upload_too_large")
    return data


def can_view_media(db: Session, p: Principal, m: MediaAsset) -> bool:
    if m.site_visit_id is not None:
        visit = db.get(SiteVisit, m.site_visit_id)
        if visit.enquiry_id and (visit.assigned_user_id == p.id
                                 or any(p.has(x) for x in ("crm.manage", "quote.manage", "quote.issue"))):
            return True
    if m.project_id is None:
        return m.kind == "logo" or p.has("admin.settings")
    try:
        ensure_project(db, p, m.project_id)
    except NotFound:
        return False
    if m.kind in FINANCE_KINDS:
        return any(p.has(x, m.project_id) for x in (
            "finance.view", "bills.submit", "bills.verify", "bills.review", "bills.approve", "invoices.manage",
            "payments.record", "payments.verify", "quote.manage", "quote.issue"))
    return True


def medias_out(db: Session, rows: list[MediaAsset]) -> list[dict]:
    variants: dict[uuid.UUID, list[str]] = {m.id: [] for m in rows}
    for mid, variant in db.execute(select(MediaDerivative.media_id, MediaDerivative.variant).where(
            MediaDerivative.media_id.in_(variants)).order_by(MediaDerivative.variant)):
        variants[mid].append(variant)
    return [dump(m, variants=variants[m.id], url=f"/api/v1/media/{m.id}/file",
                 thumb_url=f"/api/v1/media/{m.id}/file?variant=thumb" if "thumb" in variants[m.id] else None)
            for m in rows]


def media_out(db: Session, m: MediaAsset) -> dict:
    return medias_out(db, [m])[0]


class SmallFiles:
    """The thumbnails asked for last, kept in memory: a gallery needs dozens at once, each a trip to the file storage."""

    def __init__(self, total: int = 24 * 1024 * 1024, each: int = 64 * 1024):
        self.total, self.each, self.used = total, each, 0
        self.files: OrderedDict[str, bytes] = OrderedDict()
        self.lock = Lock()

    def get(self, key: str, read: Callable[[], bytes]) -> bytes:
        with self.lock:
            if key in self.files:
                self.files.move_to_end(key)
                return self.files[key]
        data = read()
        if len(data) <= self.each:
            with self.lock:
                if key not in self.files:
                    self.files[key] = data
                    self.used += len(data)
                while self.used > self.total:
                    self.used -= len(self.files.popitem(last=False)[1])
        return data


_small_files = SmallFiles()


def stream_media(db: Session, m: MediaAsset, variant: str | None, download: bool = False) -> Response:
    if m.status == "quarantined":
        raise Validation("This file is quarantined pending a security review", code="media_quarantined")
    key, mime, name, keep = m.storage_key, m.mime, m.original_name or f"{m.id}", 300
    if variant in ("web", "thumb"):
        d = db.scalar(select(MediaDerivative).where(MediaDerivative.media_id == m.id,
                                                    MediaDerivative.variant == variant))
        if d is not None:
            key, mime, keep = d.storage_key, d.mime, 86_400  # a smaller copy never changes
    db.close()  # reading the file can take a while; the connection is free for others in the meantime
    data = _small_files.get(key, lambda: get_storage().get(key))
    disp = "attachment" if download else "inline"
    safe_name = "".join(c for c in name if c.isalnum() or c in "._- ")[:120] or "file"
    return Response(data, media_type=mime, headers={
        "Content-Disposition": f'{disp}; filename="{safe_name}"', "Cache-Control": f"private, max-age={keep}",
        "X-Content-Type-Options": "nosniff", "Content-Security-Policy": "default-src 'none'; sandbox"})


def _check_links(db: Session, pid: uuid.UUID, room_id, stage_id, task_id) -> None:
    for model, oid in ((Room, room_id), (Stage, stage_id), (Task, task_id)):
        if oid is not None:
            obj = db.get(model, oid)
            if obj is None or obj.project_id != pid:
                raise Validation(f"{model.__name__} does not belong to this project", code="wrong_project")


@router.post("/projects/{pid}/media", status_code=201)
def upload_media(pid: uuid.UUID, file: UploadFile = File(...), kind: str = Form("photo"),
                 caption: str | None = Form(None), room_id: uuid.UUID | None = Form(None),
                 stage_id: uuid.UUID | None = Form(None), task_id: uuid.UUID | None = Form(None),
                 taken_at: datetime | None = Form(None), request_publication: bool = Form(False),
                 p: Principal = Depends(principal), db: Session = Depends(get_db)):
    if kind not in ALLOWED or kind in ("logo", "bill"):
        raise Validation("Unsupported upload category", code="upload_kind")
    authority = ensure_project(db, p, pid, "media.upload", "design.manage", "survey.edit", "quality.manage")
    _check_links(db, pid, room_id, stage_id, task_id)
    if caption and len(caption) > 2000:
        raise Validation("Caption is too long", {"caption": "too_long:2000"}, code="caption_too_long")
    m = store_upload(db, data=read_upload(file), filename=file.filename, kind=kind, project_id=pid,
                     uploaded_by=p.id, caption=caption, room_id=room_id, stage_id=stage_id, task_id=task_id)
    m.taken_at = taken_at
    if request_publication and kind == "photo":
        _request_publication(db, p, pid, m.id, "photo", caption, None)
    audit(db, "media.uploaded", "media", m.id, actor=p, authority=authority, project_id=pid, kind=kind,
          size=m.size_bytes)
    db.commit()
    return media_out(db, m)


@router.get("/projects/{pid}/media")
def list_media(pid: uuid.UUID, kind: str | None = None, room_id: uuid.UUID | None = None,
               stage_id: uuid.UUID | None = None, params: PageParams = Depends(page_params),
               p: Principal = Depends(principal), db: Session = Depends(get_db)):
    ensure_project(db, p, pid)
    stmt = select(MediaAsset).where(MediaAsset.project_id == pid, MediaAsset.status != "superseded",
                                    MediaAsset.kind.not_in(FINANCE_KINDS)).order_by(MediaAsset.created_at.desc())
    if kind:
        stmt = stmt.where(MediaAsset.kind == kind)
    if room_id:
        stmt = stmt.where(MediaAsset.room_id == room_id)
    if stage_id:
        stmt = stmt.where(MediaAsset.stage_id == stage_id)
    out = paginate(db, stmt, params, bulk=lambda rows: medias_out(db, rows))
    published = set(db.scalars(select(Publication.media_id).where(Publication.project_id == pid,
                                                                  Publication.status == "published",
                                                                  Publication.media_id.in_([i["id"] for i in out["items"]]))))
    for item in out["items"]:
        item["client_visible"] = uuid.UUID(item["id"]) in published
    return out


@router.get("/media/{mid}")
def get_media(mid: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    m = get_or_404(db, MediaAsset, mid, "File")
    if not can_view_media(db, p, m):
        raise NotFound("File")
    return media_out(db, m)


@router.get("/media/{mid}/file")
def get_media_file(mid: uuid.UUID, variant: str | None = None, download: bool = False,
                   p: Principal = Depends(principal), db: Session = Depends(get_db)):
    m = get_or_404(db, MediaAsset, mid, "File")
    if not can_view_media(db, p, m):
        raise NotFound("File")
    if m.kind in FINANCE_KINDS and variant is None:
        audit(db, "media.original_viewed", "media", m.id, actor=p, project_id=m.project_id, kind=m.kind)
        db.commit()
    return stream_media(db, m, variant, download)


class MediaPatch(BaseModel):
    caption: str | None = Field(default=None, max_length=2000)
    room_id: uuid.UUID | None = None
    stage_id: uuid.UUID | None = None
    tags: list[str] | None = Field(default=None, max_length=20)


@router.patch("/media/{mid}")
def update_media(mid: uuid.UUID, body: MediaPatch, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    m, authority = load_scoped(db, p, MediaAsset, mid, "media.upload", "updates.publish", what="File")
    if m.kind in FINANCE_KINDS:
        raise Forbidden()
    if m.uploaded_by != p.id and not p.has("updates.publish", m.project_id):
        raise Forbidden("Only the uploader or a publisher can edit this file", code="not_the_uploader")
    _check_links(db, m.project_id, body.room_id, body.stage_id, None)
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(m, k, [t.strip()[:40] for t in v if t.strip()] if k == "tags" else v)
    audit(db, "media.updated", "media", m.id, actor=p, authority=authority, project_id=m.project_id)
    db.commit()
    return media_out(db, m)


# ---------------------------------------------------------------- publication gate
def _request_publication(db: Session, p: Principal, pid: uuid.UUID, media_id, kind: str, title, body) -> Publication:
    if media_id and db.scalar(select(Publication.id).where(Publication.media_id == media_id,
                                                           Publication.status.in_(["pending", "published"]))):
        raise Validation("This file is already pending or published", code="already_requested")
    pub = Publication(project_id=pid, kind=kind, media_id=media_id, title=title, body=body, requested_by=p.id)
    db.add(pub)
    db.flush()
    notify(db, users_with_permission(db, "updates.publish", pid), "publication.requested",
           "Client update awaiting approval", link=f"/publications/{pub.id}", project_id=pid, exclude=p.id)
    return pub


class PublicationIn(BaseModel):
    kind: str = Field(default="photo", pattern="^(photo|update|document)$")
    media_id: uuid.UUID | None = None
    title: str | None = Field(default=None, max_length=200)
    body: str | None = Field(default=None, max_length=4000)


@router.post("/projects/{pid}/publications", status_code=201)
def request_publication(pid: uuid.UUID, body: PublicationIn, p: Principal = Depends(principal),
                        db: Session = Depends(get_db)):
    authority = ensure_project(db, p, pid, "media.upload", "updates.publish")
    if body.media_id:
        m = get_or_404(db, MediaAsset, body.media_id, "File")
        if m.project_id != pid or m.kind in FINANCE_KINDS or m.status != "active":
            raise Validation("This file cannot be shared with the client", code="not_for_client")
    elif not (body.body or "").strip():
        raise Validation("Add a file or a message to publish", {"body": "required"}, code="publish_empty")
    pub = _request_publication(db, p, pid, body.media_id, body.kind, body.title, body.body)
    audit(db, "publication.requested", "publication", pub.id, actor=p, authority=authority, project_id=pid)
    db.commit()
    return dump(pub)


@router.get("/projects/{pid}/publications")
def list_publications(pid: uuid.UUID, status: str | None = None, p: Principal = Depends(principal),
                      db: Session = Depends(get_db)):
    ensure_project(db, p, pid)
    stmt = select(Publication).where(Publication.project_id == pid).order_by(Publication.created_at.desc())
    if status:
        stmt = stmt.where(Publication.status == status)
    rows = db.scalars(stmt.limit(300)).all()
    files = {m["id"]: m for m in medias_out(db, list(load(db, MediaAsset, (x.media_id for x in rows)).values()))}
    return [dump(x, media=files.get(str(x.media_id))) for x in rows]


class PublishDecision(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    body: str | None = Field(default=None, max_length=4000)


@router.post("/publications/{pub_id}/publish")
def publish(pub_id: uuid.UUID, body: PublishDecision, p: Principal = Depends(principal),
            db: Session = Depends(get_db)):
    pub, authority = load_scoped(db, p, Publication, pub_id, "updates.publish")
    if pub.media_id:
        m = db.get(MediaAsset, pub.media_id)
        if m.status != "active" or m.scan_status != "clean":
            raise Validation("Only clean, active files can be published", code="media_not_publishable")
    advance("publication", pub, "published", "publish")
    if body.title is not None:
        pub.title = body.title
    if body.body is not None:
        pub.body = body.body
    pub.published_by, pub.published_at = p.id, utcnow()
    audit(db, "publication.published", "publication", pub.id, actor=p, authority=authority,
          project_id=pub.project_id, media=str(pub.media_id) if pub.media_id else None)
    db.commit()
    return dump(pub)


class ReasonIn(BaseModel):
    reason: str = Field(min_length=1, max_length=2000)


@router.post("/publications/{pub_id}/return")
def return_publication(pub_id: uuid.UUID, body: ReasonIn, p: Principal = Depends(principal),
                       db: Session = Depends(get_db)):
    pub, authority = load_scoped(db, p, Publication, pub_id, "updates.publish")
    advance("publication", pub, "returned", "return")
    pub.withdrawn_reason = body.reason
    if pub.requested_by:
        notify(db, [pub.requested_by], "publication.returned", "Client update returned", body=body.reason,
               link=f"/publications/{pub.id}", project_id=pub.project_id)
    audit(db, "publication.returned", "publication", pub.id, actor=p, authority=authority,
          project_id=pub.project_id, reason=body.reason)
    db.commit()
    return dump(pub)


@router.post("/publications/{pub_id}/withdraw")
def withdraw_publication(pub_id: uuid.UUID, body: ReasonIn, p: Principal = Depends(principal),
                         db: Session = Depends(get_db)):
    pub, authority = load_scoped(db, p, Publication, pub_id, "updates.publish")
    advance("publication", pub, "withdrawn", "withdraw")
    pub.withdrawn_reason = body.reason
    audit(db, "publication.withdrawn", "publication", pub.id, actor=p, authority=authority,
          project_id=pub.project_id, reason=body.reason)
    db.commit()
    return dump(pub)


# ---------------------------------------------------------------- document library
@router.get("/projects/{pid}/documents")
def list_documents(pid: uuid.UUID, include_history: bool = False, p: Principal = Depends(principal),
                   db: Session = Depends(get_db)):
    ensure_project(db, p, pid)
    rows = db.scalars(select(DocumentRecord).where(DocumentRecord.project_id == pid)
                      .order_by(DocumentRecord.title, DocumentRecord.version.desc())).all()
    if not include_history:
        replaced = {d.previous_id for d in rows if d.previous_id}
        rows = [d for d in rows if d.id not in replaced]
    files = {m["id"]: m for m in medias_out(db, list(load(db, MediaAsset, (d.media_id for d in rows)).values()))}
    return [dump(d, media=files[str(d.media_id)]) for d in rows]


@router.post("/projects/{pid}/documents", status_code=201)
def upload_document(pid: uuid.UUID, file: UploadFile = File(...), title: str = Form(..., min_length=1, max_length=200),
                    category: str = Form("other"), client_visible: bool = Form(False),
                    previous_id: uuid.UUID | None = Form(None), room_id: uuid.UUID | None = Form(None),
                    p: Principal = Depends(principal), db: Session = Depends(get_db)):
    authority = ensure_project(db, p, pid, "design.manage", "projects.manage", "handover.finalize")
    if category not in DOC_CATEGORIES:
        raise Validation("Unknown document category", {"category": "invalid"}, code="unknown_choice")
    if client_visible and not p.has("updates.publish", pid):
        raise Forbidden("Publishing to the client requires publication rights", code="cannot_publish")
    _check_links(db, pid, room_id, None, None)
    version = 1
    if previous_id:
        prev = get_or_404(db, DocumentRecord, previous_id, "Document")
        if prev.project_id != pid:
            raise NotFound("Document")
        if db.scalar(select(DocumentRecord.id).where(DocumentRecord.previous_id == prev.id)):
            raise Validation("A newer version already exists", code="stale_version")
        version = prev.version + 1
        db.get(MediaAsset, prev.media_id).status = "superseded"
    kind = "drawing" if category in ("drawing", "as_built") else "document"
    m = store_upload(db, data=read_upload(file), filename=file.filename, kind=kind, project_id=pid,
                     uploaded_by=p.id, room_id=room_id)
    d = DocumentRecord(project_id=pid, title=title.strip(), category=category, version=version, media_id=m.id,
                       room_id=room_id, client_visible=client_visible, previous_id=previous_id, uploaded_by=p.id)
    db.add(d)
    db.flush()
    audit(db, "document.uploaded", "document", d.id, actor=p, authority=authority, project_id=pid,
          version=version, client_visible=client_visible)
    db.commit()
    return dump(d, media=media_out(db, m))


class DocVisibility(BaseModel):
    client_visible: bool


@router.post("/documents/{did}/visibility")
def set_doc_visibility(did: uuid.UUID, body: DocVisibility, p: Principal = Depends(principal),
                       db: Session = Depends(get_db)):
    d, authority = load_scoped(db, p, DocumentRecord, did, "updates.publish", what="Document")
    d.client_visible = body.client_visible
    audit(db, "document.visibility", "document", d.id, actor=p, authority=authority, project_id=d.project_id,
          client_visible=body.client_visible)
    db.commit()
    return dump(d)

