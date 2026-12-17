"""Pure calculation rules: money, measurements, geofencing and workflow."""

from datetime import UTC, datetime, time, timedelta
from decimal import Decimal

import pytest

from hyd.core.geo import Policy, Reading, evaluate, haversine_m
from hyd.core.money import LineInput, compute_document, split_share
from hyd.core.units import MeasurementError, Segment, feet, measure, sqft_to_sqm, sqm_to_sqft
from hyd.core.workflow import MACHINES, InvalidState, advance, can, detect_cycle, weighted_progress

D = Decimal


# ---------------------------------------------------------------- money
def test_room_area_times_rate():
    res = measure("sq_ft", [Segment(length_ft=D(17), width_ft=D(30))])
    assert res.billable_quantity == D("510")
    doc = compute_document([LineInput(quantity=res.billable_quantity, rate=D(120))], tax_mode="none")
    assert doc.total == D("61200.00")


def test_package_with_gst_and_thirty_percent_invoice():
    doc = compute_document([LineInput(quantity=D(2000), rate=D(500), tax_rate=D(18))], tax_mode="exclusive")
    assert (doc.net, doc.tax, doc.total) == (D("1000000.00"), D("180000.00"), D("1180000.00"))
    net, tax = split_share(doc.net, doc.tax, D(0), D(0), percent=D(30))
    assert net + tax == D("354000.00")
    # A verified part-payment of 1,000 leaves 3,53,000 outstanding on that invoice.
    assert net + tax - D(1000) == D("353000.00")


def test_final_invoice_takes_exact_remainder():
    doc = compute_document([LineInput(quantity=D(3), rate=D("333.33"), tax_rate=D(18))], tax_mode="exclusive")
    a = split_share(doc.net, doc.tax, D(0), D(0), percent=D("33.333"))
    b = split_share(doc.net, doc.tax, a[0], a[1], percent=D("33.333"))
    c = split_share(doc.net, doc.tax, a[0] + b[0], a[1] + b[1], final=True)
    assert a[0] + b[0] + c[0] == doc.net and a[1] + b[1] + c[1] == doc.tax


def test_inclusive_tax_backs_out_tax():
    doc = compute_document([LineInput(quantity=D(1), rate=D(118), tax_rate=D(18))], tax_mode="inclusive")
    assert doc.total == D("118.00") and doc.tax == D("18.00") and doc.net == D("100.00")


def test_document_discount_is_allocated_and_reconciles():
    lines = [LineInput(quantity=D(1), rate=D(100), tax_rate=D(18)), LineInput(quantity=D(1), rate=D(200), tax_rate=D(5))]
    doc = compute_document(lines, tax_mode="exclusive", discount_amount=D(30))
    assert sum(ln.doc_discount for ln in doc.lines) == D("30.00")
    assert doc.net == D("270.00")
    assert doc.total == doc.net + doc.tax


def test_invalid_discount_rejected():
    with pytest.raises(ValueError):
        compute_document([LineInput(quantity=D(1), rate=D(10))], tax_mode="none", discount_percent=D(120))


# ---------------------------------------------------------------- units
def test_feet_and_inches():
    assert feet(10, 6) == D("10.5")
    with pytest.raises(MeasurementError):
        feet(10, 12)


def test_openings_are_deducted():
    res = measure("sq_ft", [Segment(length_ft=D(12), width_ft=D(10)), Segment(length_ft=D(3), width_ft=D(7),
                                                                             deduct=True)])
    assert res.billable_quantity == D("99")


def test_manual_quantity_requires_reason():
    with pytest.raises(MeasurementError):
        measure("manual", [], manual_quantity=D(5))
    assert measure("manual", [], manual_quantity=D(5), manual_reason="Verified count").billable_quantity == D(5)


def test_metric_conversion_round_trip():
    assert abs(sqm_to_sqft(sqft_to_sqm(D(510))) - D(510)) < D("0.0001")


def test_missing_dimensions_are_not_invented():
    with pytest.raises(MeasurementError):
        measure("sq_ft", [Segment(length_ft=D(10))])


# ---------------------------------------------------------------- geofence
NOW = datetime(2026, 12, 17, 5, 0, tzinfo=UTC)  # 10:30 IST
SITE = Policy(latitude=17.385, longitude=78.4867, radius_m=150, max_accuracy_m=60, max_age_seconds=180,
              window_start=time(8), window_end=time(20))


def test_haversine_known_distance():
    assert 110_000 < haversine_m(17.0, 78.0, 18.0, 78.0) < 112_000


def test_inside_geofence_passes():
    ev = evaluate(SITE, Reading(17.3851, 78.4868, 20, NOW - timedelta(seconds=10), "granted"), NOW)
    assert ev.passed and ev.reasons == []


@pytest.mark.parametrize("reading,reason", [
    (Reading(17.40, 78.4867, 20, NOW, "granted"), "outside_geofence"),
    (Reading(17.3851, 78.4868, 500, NOW, "granted"), "inaccurate"),
    (Reading(17.3851, 78.4868, None, NOW, "granted"), "accuracy_unknown"),
    (Reading(17.3851, 78.4868, 20, NOW - timedelta(minutes=10), "granted"), "stale"),
    (Reading(None, None, None, None, "denied"), "permission_denied"),
    (Reading(91, 78.4868, 20, NOW, "granted"), "invalid_coordinate"),
    (Reading(17.3851, 78.4868, 20, NOW, "granted", offline=True), "offline_capture"),
])
def test_exceptions_are_reasoned(reading, reason):
    ev = evaluate(SITE, reading, NOW)
    assert not ev.passed and reason in ev.reasons


def test_outside_working_window():
    ev = evaluate(SITE, Reading(17.3851, 78.4868, 20, NOW.replace(hour=17), "granted"), NOW.replace(hour=17))
    assert "outside_working_window" in ev.reasons


# ---------------------------------------------------------------- workflow
def test_no_client_reject_state_exists():
    states = set(MACHINES["quotation"]) | {t for v in MACHINES["quotation"].values() for t in v}
    assert not any("reject" in s for s in states)
    assert can("quotation", "issued", "accepted")
    assert can("quotation", "issued", "correction_requested")
    assert can("quotation", "issued", "new_requested")


def test_advance_rejects_illegal_transition():
    class Obj:
        status = "draft"

    with pytest.raises(InvalidState):
        advance("bill", Obj(), "approved")


def test_weighted_progress_only_counts_verified():
    pct = weighted_progress([(D(1), [(D(1), True), (D(1), False)]), (D(3), [(D(1), True)]), (D(5), [])])
    assert pct == D("87.50")


def test_dependency_cycle_detection():
    assert detect_cycle({"a": {"b"}, "b": {"c"}, "c": {"a"}})
    assert not detect_cycle({"a": {"b"}, "b": {"c"}})
