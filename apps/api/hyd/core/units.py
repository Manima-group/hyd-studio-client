"""Measurement math with canonical units and exact conversion factors.

Canonical units: length -> foot, area -> square foot. 1 ft = 12 in exactly; 1 ft = 0.3048 m exactly,
so 1 sq m = 1 / 0.09290304 sq ft exactly (kept as a Decimal ratio).
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

from hyd.core.money import D

FT_PER_M = Decimal(1) / Decimal("0.3048")
SQFT_PER_SQM = Decimal(1) / Decimal("0.09290304")
QUANTITY_PLACES = Decimal("0.0001")

Basis = Literal["sq_ft", "sq_m", "running_ft", "inch", "piece", "lot", "manual"]
BASES: dict[str, dict] = {
    "sq_ft": {"kind": "area", "needs": ["length", "width"]},
    "sq_m": {"kind": "area", "needs": ["length", "width"]},
    "running_ft": {"kind": "length", "needs": ["length"]},
    "inch": {"kind": "length", "needs": ["length"]},
    "piece": {"kind": "count", "needs": []},
    "lot": {"kind": "count", "needs": []},
    "manual": {"kind": "manual", "needs": []},
}


class MeasurementError(ValueError):
    def __init__(self, field: str, message: str, code: str = "more_than:0"):
        super().__init__(message)
        self.field = field
        self.code = code  # the web client has words for it, see ``field_code`` in core/errors.py


def feet(ft, inches) -> Decimal:
    ft, inches = D(ft or 0), D(inches or 0)
    if ft < 0:
        raise MeasurementError("feet", "must not be negative", "at_least:0")
    if inches < 0 or inches >= 12:
        raise MeasurementError("inches", "inches must be at least 0 and less than 12", "less_than:12")
    return ft + inches / Decimal(12)


@dataclass
class Segment:
    length_ft: Decimal | None = None
    length_in: Decimal | None = None
    width_ft: Decimal | None = None
    width_in: Decimal | None = None
    count: Decimal = Decimal(1)
    deduct: bool = False  # openings (doors/windows) subtract from the measured area


@dataclass
class MeasureResult:
    measured_area_sqft: Decimal | None
    billable_quantity: Decimal
    unit: str


def _q(v: Decimal) -> Decimal:
    return v.quantize(QUANTITY_PLACES)


def measure(basis: str, segments: list[Segment], *, repeat: Decimal = Decimal(1),
            manual_quantity: Decimal | None = None, manual_reason: str | None = None) -> MeasureResult:
    """Billable quantity for a work line. Never infers dimensions that were not entered."""
    if basis not in BASES:
        raise MeasurementError("basis", "unsupported unit basis", "invalid")
    repeat = D(repeat)
    if repeat <= 0:
        raise MeasurementError("repeat", "count must be positive")
    if basis == "manual":
        if manual_quantity is None or D(manual_quantity) <= 0:
            raise MeasurementError("manual_quantity", "verified quantity must be positive")
        if not (manual_reason or "").strip():
            raise MeasurementError("manual_reason", "reason required for a manual quantity", "required")
        return MeasureResult(None, _q(D(manual_quantity) * repeat), "manual")
    kind = BASES[basis]["kind"]
    if kind == "count":
        return MeasureResult(None, _q(repeat), basis)
    if not segments:
        raise MeasurementError("segments", "at least one measured segment is required", "required")
    total_len = Decimal(0)
    total_area = Decimal(0)
    for i, s in enumerate(segments):
        if s.length_ft is None and s.length_in is None:
            raise MeasurementError(f"segments.{i}.length", "length is required", "required")
        length = feet(s.length_ft, s.length_in)
        cnt = D(s.count)
        if cnt <= 0:
            raise MeasurementError(f"segments.{i}.count", "count must be positive")
        sign = Decimal(-1) if s.deduct else Decimal(1)
        if kind == "area":
            if s.width_ft is None and s.width_in is None:
                raise MeasurementError(f"segments.{i}.width", "width is required for area work", "required")
            width = feet(s.width_ft, s.width_in)
            if length <= 0 or width <= 0:
                raise MeasurementError(f"segments.{i}", "dimensions must be positive")
            total_area += sign * length * width * cnt
        else:
            if length <= 0:
                raise MeasurementError(f"segments.{i}.length", "length must be positive")
            total_len += sign * length * cnt
    if kind == "area":
        if total_area <= 0:
            raise MeasurementError("segments", "net area must be positive")
        area = total_area * repeat
        qty = area if basis == "sq_ft" else area / SQFT_PER_SQM
        return MeasureResult(_q(area), _q(qty), basis)
    if total_len <= 0:
        raise MeasurementError("segments", "net length must be positive")
    length = total_len * repeat
    qty = length if basis == "running_ft" else length * 12
    return MeasureResult(None, _q(qty), basis)


def sqm_to_sqft(v) -> Decimal:
    return D(v) * SQFT_PER_SQM


def sqft_to_sqm(v) -> Decimal:
    return D(v) / SQFT_PER_SQM
