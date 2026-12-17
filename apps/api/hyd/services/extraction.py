"""Local, deterministic bill extraction. No LLM, no cloud OCR, no runtime model downloads.

Pipeline:
1. PDF with a text layer -> pdfplumber text.
2. Image or scanned PDF -> OCR only when ``HYD_OCR_MODE`` allows it:
   - ``off`` (default, strict no-ML): no OCR; the user enters fields manually beside the original.
   - ``legacy``: local Tesseract legacy engine (``--oem 0``), needs legacy-capable traineddata.
   - ``lstm``: local pretrained Tesseract LSTM; enable only after owner confirmation.
   Images are pre-processed with OpenCV (grayscale, deskew, threshold, denoise) before OCR.
3. Rule-based parsing (regex + Decimal) with per-field confidence and arithmetic checks.
Fields that are not found are returned as missing; nothing is invented. Results are a draft only.
"""

from __future__ import annotations

import io
import re
import uuid
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation

from hyd.config import get_settings

AMOUNT = r"(?:₹|rs\.?|inr)?\s*([0-9]{1,3}(?:,[0-9]{2,3})*(?:\.[0-9]{1,2})?|[0-9]+(?:\.[0-9]{1,2})?)"
MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], start=1)}


@dataclass
class Field:
    value: str | None
    confidence: str  # high|medium|low|missing
    source: str | None = None

    def as_dict(self):
        return {"value": self.value, "confidence": self.confidence, "source": self.source}


def _money(s: str) -> Decimal | None:
    try:
        return Decimal(s.replace(",", ""))
    except InvalidOperation:
        return None


def _date(text: str) -> tuple[str | None, str | None]:
    for m in re.finditer(r"\b(\d{1,2})[./-](\d{1,2})[./-](\d{2,4})\b", text):
        d, mo, y = (int(x) for x in m.groups())
        y = y + 2000 if y < 100 else y
        try:
            return date(y, mo, d).isoformat(), m.group(0)  # Indian bills: day first
        except ValueError:
            continue
    for m in re.finditer(r"\b(\d{1,2})[\s-]([A-Za-z]{3})[A-Za-z]*[\s,-]+(\d{4})\b", text):
        mo = MONTHS.get(m.group(2).lower())
        if mo:
            try:
                return date(int(m.group(3)), mo, int(m.group(1))).isoformat(), m.group(0)
            except ValueError:
                continue
    return None, None


def _labelled_amount(text: str, labels: list[str]) -> tuple[Decimal | None, str | None]:
    for lab in labels:
        # An optional rate such as "9%" or "@ 18 %" may sit between the label and the amount.
        rx = re.compile(rf"{lab}[^\n0-9₹]{{0,25}}(?:@?\s*\d{{1,2}}(?:\.\d+)?\s*%[^\n0-9₹]{{0,10}})?{AMOUNT}(?!\s*%)",
                        re.IGNORECASE)
        found = rx.findall(text)
        if found:
            val = _money(found[-1])
            if val is not None:
                return val, lab
    return None, None


def parse_bill_text(text: str, known_vendors: list[str] | None = None) -> dict:
    fields: dict[str, Field] = {}
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    lowered = text.lower()

    vendor = None
    for v in known_vendors or []:
        if v and v.lower() in lowered:
            vendor = Field(v, "high", "vendor_master")
            break
    if vendor is None and lines:
        first = next((ln for ln in lines[:3] if len(ln) > 3 and not re.search(r"\d{4,}", ln)), None)
        vendor = Field(first, "low", "first_line") if first else Field(None, "missing")
    fields["vendor"] = vendor

    m = re.search(r"(?:invoice|bill|inv)\s*(?:no|number|#)\.?\s*[:\-]?\s*([A-Za-z0-9/\-]{2,30})", text, re.IGNORECASE)
    fields["bill_number"] = Field(m.group(1), "medium", "label") if m else Field(None, "missing")

    d, src = _date(text)
    fields["bill_date"] = Field(d, "medium", src) if d else Field(None, "missing")

    total, lab = _labelled_amount(text, ["grand total", "net amount", "total amount", "amount payable", "total"])
    subtotal, _ = _labelled_amount(text, ["sub ?total", "taxable value", "taxable amount"])
    cgst, _ = _labelled_amount(text, ["cgst"])
    sgst, _ = _labelled_amount(text, ["sgst"])
    igst, _ = _labelled_amount(text, ["igst"])
    tax = None
    if igst is not None or cgst is not None or sgst is not None:
        tax = (igst or Decimal(0)) + (cgst or Decimal(0)) + (sgst or Decimal(0))
    else:
        tax, _ = _labelled_amount(text, ["gst", "tax"])

    checks: list[str] = []
    conf_total = "medium" if total is not None else "missing"
    if total is not None and subtotal is not None and tax is not None:
        if abs(subtotal + tax - total) <= Decimal("1.00"):
            conf_total = "high"
            checks.append("subtotal_plus_tax_matches_total")
        else:
            conf_total = "low"
            checks.append("subtotal_plus_tax_mismatch")
    fields["total"] = Field(str(total) if total is not None else None, conf_total, lab)
    fields["subtotal"] = Field(str(subtotal), "medium", "label") if subtotal is not None else Field(None, "missing")
    fields["tax"] = Field(str(tax), "medium", "label") if tax is not None else Field(None, "missing")
    m = re.search(r"\b(\d{2}[A-Z]{5}\d{4}[A-Z][A-Z\d]Z[A-Z\d])\b", text)
    fields["vendor_gstin"] = Field(m.group(1), "high", "pattern") if m else Field(None, "missing")
    return {"fields": {k: v.as_dict() for k, v in fields.items()}, "checks": checks}


def _preprocess(img_bytes: bytes) -> bytes:
    import cv2
    import numpy as np

    arr = np.frombuffer(img_bytes, dtype=np.uint8)
    img = cv2.imdecode(arr, cv2.IMREAD_GRAYSCALE)
    if img is None:
        raise ValueError("unreadable image")
    h, w = img.shape
    scale = 1800 / max(h, w)
    if scale > 1.2 or scale < 0.8:
        img = cv2.resize(img, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    img = cv2.fastNlMeansDenoising(img, h=10)
    coords = np.column_stack(np.where(img < 128))
    if len(coords) > 50:
        angle = cv2.minAreaRect(coords)[-1]
        angle = -(90 + angle) if angle < -45 else -angle
        if 0.3 < abs(angle) < 15:
            M = cv2.getRotationMatrix2D((img.shape[1] / 2, img.shape[0] / 2), angle, 1.0)  # noqa: N806
            img = cv2.warpAffine(img, M, (img.shape[1], img.shape[0]), flags=cv2.INTER_CUBIC,
                                 borderMode=cv2.BORDER_REPLICATE)
    img = cv2.adaptiveThreshold(img, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 31, 15)
    ok, buf = cv2.imencode(".png", img)
    return buf.tobytes()


def _ocr(img_bytes: bytes, mode: str) -> str:
    import pytesseract
    from PIL import Image

    s = get_settings()
    pytesseract.pytesseract.tesseract_cmd = s.tesseract_cmd
    oem = "0" if mode == "legacy" else "1"
    image = Image.open(io.BytesIO(_preprocess(img_bytes)))
    return pytesseract.image_to_string(image, lang="eng", config=f"--oem {oem} --psm 6",
                                       timeout=s.job_timeout_seconds)


def extract_text(data: bytes, mime: str) -> tuple[str, str]:
    """Returns (text, engine)."""
    mode = get_settings().ocr_mode
    if mime == "application/pdf":
        import pdfplumber

        with pdfplumber.open(io.BytesIO(data)) as pdf:
            text = "\n".join((p.extract_text() or "") for p in pdf.pages[: get_settings().pdf_max_pages])
        if text.strip():
            return text, "pdf_text"
        return "", "pdf_no_text_layer"
    if mode == "off":
        return "", "manual_entry_required"
    return _ocr(data, mode), f"tesseract_{mode}"


def run_extraction(job_id: str) -> None:
    from hyd.db import session_factory, utcnow
    from hyd.models import BillExtractionJob, MediaAsset, Vendor
    from hyd.services.storage import get_storage

    db = session_factory()()
    try:
        job = db.get(BillExtractionJob, uuid.UUID(job_id))
        if job is None or job.status == "done":
            return
        job.status, job.attempts = "running", job.attempts + 1
        db.commit()
        try:
            media = db.get(MediaAsset, job.media_id)
            data = get_storage().get(media.storage_key)
            text, engine = extract_text(data, media.mime)
            vendors = [v for (v,) in db.query(Vendor.name).filter(Vendor.active.is_(True)).all()]
            parsed = parse_bill_text(text, vendors) if text else {"fields": {}, "checks": []}
            job.engine, job.fields, job.raw_text_chars = engine, parsed, len(text)
            job.status = "done"
        except Exception as e:  # noqa: BLE001 - recorded on the job for review
            job.status, job.error = "failed", type(e).__name__
        job.updated_at = utcnow()
        db.commit()
    finally:
        db.close()
