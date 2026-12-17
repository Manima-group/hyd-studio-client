"""Point-in-time attendance policy. GPS is evidence, never proof; doubtful signals go to manual review."""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

EARTH_RADIUS_M = 6_371_008.8


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_RADIUS_M * math.asin(math.sqrt(a))


@dataclass
class Policy:
    latitude: float
    longitude: float
    radius_m: float
    max_accuracy_m: float
    max_age_seconds: int
    window_start: time | None = None
    window_end: time | None = None
    active_from: datetime | None = None
    active_to: datetime | None = None
    timezone: str = "Asia/Kolkata"


@dataclass
class Reading:
    latitude: float | None
    longitude: float | None
    accuracy_m: float | None
    captured_at: datetime | None
    permission: str  # granted | denied | unavailable
    offline: bool = False


@dataclass
class Evaluation:
    passed: bool
    reasons: list[str]
    distance_m: float | None


def evaluate(policy: Policy, reading: Reading, received_at: datetime) -> Evaluation:
    reasons: list[str] = []
    distance = None
    if reading.permission != "granted":
        reasons.append("permission_" + reading.permission)
    if reading.latitude is None or reading.longitude is None:
        reasons.append("no_location")
    else:
        if not (-90 <= reading.latitude <= 90 and -180 <= reading.longitude <= 180):
            reasons.append("invalid_coordinate")
        else:
            distance = haversine_m(policy.latitude, policy.longitude, reading.latitude, reading.longitude)
            if distance > policy.radius_m:
                reasons.append("outside_geofence")
    if reading.accuracy_m is None or reading.accuracy_m <= 0:
        reasons.append("accuracy_unknown")
    elif reading.accuracy_m > policy.max_accuracy_m:
        reasons.append("inaccurate")
    if reading.captured_at is None:
        reasons.append("capture_time_missing")
    else:
        age = (received_at - reading.captured_at).total_seconds()
        if age > policy.max_age_seconds:
            reasons.append("stale")
        if age < -120:
            reasons.append("clock_inconsistent")
    if reading.offline:
        reasons.append("offline_capture")
    local = received_at.astimezone(ZoneInfo(policy.timezone))
    if policy.window_start and policy.window_end:
        start = policy.window_start
        end = policy.window_end
        if not (start <= local.time() <= end):
            reasons.append("outside_working_window")
    if policy.active_from and received_at < policy.active_from:
        reasons.append("site_not_active")
    if policy.active_to and received_at > policy.active_to + timedelta(days=1):
        reasons.append("site_not_active")
    return Evaluation(passed=not reasons, reasons=reasons, distance_m=distance)
