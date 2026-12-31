"""Upload validation, malware scanning, EXIF stripping and derivative generation."""

from __future__ import annotations

import io
import logging
import socket
import struct
import uuid
from dataclasses import dataclass

from PIL import Image, ImageOps, UnidentifiedImageError
from sqlalchemy.orm import Session

from hyd.config import get_settings
from hyd.core.errors import Validation
from hyd.core.security import sha256_bytes
from hyd.models import MediaAsset, MediaDerivative
from hyd.services.storage import get_storage

log = logging.getLogger("hyd.media")

IMAGE_MIMES = {"image/jpeg", "image/png", "image/webp"}
ALLOWED = {
    "photo": IMAGE_MIMES | {"video/mp4", "video/quicktime"},
    "reference": IMAGE_MIMES,
    "drawing": IMAGE_MIMES | {"application/pdf"},
    "document": IMAGE_MIMES | {"application/pdf"},
    "bill": IMAGE_MIMES | {"application/pdf"},
    "evidence": IMAGE_MIMES | {"application/pdf"},
    "logo": {"image/png", "image/jpeg"},
}
EICAR = b"X5O!P%@AP[4\\PZX54(P^)7CC)7}$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*"


def sniff(data: bytes) -> str | None:
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data.startswith(b"%PDF-"):
        return "application/pdf"
    if data[4:8] == b"ftyp":
        brand = data[8:12]
        return "video/quicktime" if brand == b"qt  " else "video/mp4"
    return None


def scan(data: bytes) -> str:
    """Returns clean|infected|error. Uses ClamAV (clamd INSTREAM) when configured; otherwise a
    conservative built-in check that rejects test signatures and executable payloads."""
    s = get_settings()
    if EICAR in data or data.startswith((b"MZ", b"\x7fELF")):
        return "infected"
    if not s.clamav_host:
        return "clean"
    try:
        with socket.create_connection((s.clamav_host, s.clamav_port), timeout=30) as sock:
            sock.sendall(b"zINSTREAM\0")
            for i in range(0, len(data), 65536):
                chunk = data[i:i + 65536]
                sock.sendall(struct.pack("!L", len(chunk)) + chunk)
            sock.sendall(struct.pack("!L", 0))
            reply = sock.recv(4096).decode(errors="ignore")
        return "clean" if reply.rstrip("\0").endswith("OK") else "infected"
    except OSError:
        log.warning("clamav_unavailable")
        return "error"


@dataclass
class Prepared:
    data: bytes
    mime: str
    width: int | None = None
    height: int | None = None
    pages: int | None = None


def _clean_image(data: bytes, mime: str) -> Prepared:
    s = get_settings()
    Image.MAX_IMAGE_PIXELS = s.image_max_pixels
    try:
        with Image.open(io.BytesIO(data)) as probe:
            probe.verify()
        img = Image.open(io.BytesIO(data))
        if img.width * img.height > s.image_max_pixels:
            raise Validation("Image dimensions are too large", code="image_too_large")
        img = ImageOps.exif_transpose(img)  # apply orientation, then drop all metadata (incl. GPS)
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError, SyntaxError) as e:
        raise Validation("The image could not be read", code="invalid_image") from e
    out = io.BytesIO()
    if mime == "image/png":
        img.save(out, format="PNG", optimize=True)
    elif mime == "image/webp":
        img.save(out, format="WEBP", quality=92)
    else:
        img.convert("RGB").save(out, format="JPEG", quality=92, optimize=True)
    return Prepared(out.getvalue(), mime, img.width, img.height)


def _check_pdf(data: bytes) -> Prepared:
    from pypdf import PdfReader
    from pypdf.errors import PdfReadError

    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise Validation("Password-protected PDFs are not accepted", code="pdf_encrypted")
        pages = len(reader.pages)
    except PdfReadError as e:
        raise Validation("The PDF could not be read", code="invalid_pdf") from e
    if pages > get_settings().pdf_max_pages:
        raise Validation("The PDF has too many pages", code="pdf_too_many_pages")
    lowered = data.lower()
    if any(tok in lowered for tok in (b"/javascript", b"/launch", b"/embeddedfile")):
        raise Validation("The PDF contains active content and was rejected", code="pdf_active_content")
    return Prepared(data, "application/pdf", pages=pages)


def store_upload(db: Session, *, data: bytes, filename: str | None, kind: str, project_id: uuid.UUID | None,
                 uploaded_by: uuid.UUID | None = None, grant_id: uuid.UUID | None = None, caption: str | None = None,
                 preserve_original: bool = False, **links) -> MediaAsset:
    s = get_settings()
    if kind not in ALLOWED:
        raise Validation("Unsupported upload category", code="upload_kind")
    if not data:
        raise Validation("The file is empty", code="upload_empty")
    mime = sniff(data)
    if mime is None or mime not in ALLOWED[kind]:
        raise Validation("This file type is not allowed here", code="upload_type")
    limit = s.video_max_bytes if mime.startswith("video/") else s.upload_max_bytes
    if len(data) > limit:
        raise Validation("The file is larger than allowed", code="upload_too_large")
    verdict = scan(data)
    if verdict == "infected":
        log.warning("upload_rejected_malware", extra={"kind": kind})
        raise Validation("The file failed the security scan", code="upload_malware")
    if verdict == "error":  # a configured scanner that cannot be reached fails closed
        raise Validation("Uploads are paused because the security scanner is unavailable. Try again shortly.",
                         code="upload_scan_unavailable")
    if mime in IMAGE_MIMES:
        prepared = _clean_image(data, mime)
        if preserve_original:  # bills: keep the exact evidence privately; derivatives are sanitized
            prepared = Prepared(data, mime, prepared.width, prepared.height)
    elif mime == "application/pdf":
        prepared = _check_pdf(data)
    else:
        prepared = Prepared(data, mime)
    media_id = uuid.uuid4()
    key = f"{project_id or 'org'}/{kind}/{media_id}"
    get_storage().put(key, prepared.data, prepared.mime)
    asset = MediaAsset(
        id=media_id, project_id=project_id, kind=kind, storage_key=key, original_name=(filename or "")[:255] or None,
        mime=prepared.mime, size_bytes=len(prepared.data), sha256=sha256_bytes(data), width=prepared.width,
        height=prepared.height, pages=prepared.pages, scan_status="clean" if verdict == "clean" else "error",
        status="active" if verdict == "clean" else "quarantined", caption=caption, uploaded_by=uploaded_by,
        uploaded_by_grant=grant_id, **links,
    )
    db.add(asset)
    db.flush()
    if prepared.mime in IMAGE_MIMES:
        from hyd.services.jobs import enqueue_after_commit

        enqueue_after_commit(db, "hyd.services.media:make_derivatives", str(asset.id))
    return asset


def make_derivatives(media_id: str) -> None:
    from hyd.db import session_factory

    db = session_factory()()
    try:
        asset = db.get(MediaAsset, uuid.UUID(media_id))
        if asset is None or asset.mime not in IMAGE_MIMES:
            return
        storage = get_storage()
        src = Image.open(io.BytesIO(storage.get(asset.storage_key)))
        src = ImageOps.exif_transpose(src).convert("RGB")
        for variant, size in (("web", 1600), ("thumb", 360)):
            if db.query(MediaDerivative).filter_by(media_id=asset.id, variant=variant).first():
                continue
            im = src.copy()
            im.thumbnail((size, size))
            buf = io.BytesIO()
            im.save(buf, format="WEBP", quality=80, method=4)  # about half the size of a JPEG that looks the same
            key = f"{asset.storage_key}.{variant}.webp"
            storage.put(key, buf.getvalue(), "image/webp")
            db.add(MediaDerivative(media_id=asset.id, variant=variant, storage_key=key, mime="image/webp",
                                   width=im.width, height=im.height))
        db.commit()
    finally:
        db.close()


def store_generated(db: Session, *, data: bytes, filename: str, project_id: uuid.UUID | None,
                    created_by: uuid.UUID | None) -> MediaAsset:
    media_id = uuid.uuid4()
    key = f"{project_id or 'org'}/generated/{media_id}.pdf"
    get_storage().put(key, data, "application/pdf")
    asset = MediaAsset(id=media_id, project_id=project_id, kind="generated", storage_key=key, original_name=filename,
                       mime="application/pdf", size_bytes=len(data), sha256=sha256_bytes(data), scan_status="clean",
                       status="active", uploaded_by=created_by)
    db.add(asset)
    db.flush()
    return asset
