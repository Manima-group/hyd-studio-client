"""Server-controlled state machines. Every status change goes through ``advance``.

Status IDs are canonical (snake_case) and translated in the UI. Note: the client quotation flow has
exactly three client responses (approve, request_correction, request_new); there is deliberately no
client rejection state.
"""

from __future__ import annotations

from decimal import Decimal

from hyd.core.errors import InvalidState

MACHINES: dict[str, dict[str, set[str]]] = {
    "enquiry": {
        "new": {"contacted", "site_visit_scheduled", "lost", "cancelled"},
        "contacted": {"site_visit_scheduled", "lost", "cancelled"},
        # A declined or cancelled visit sends the lead back, so it can be rescheduled or closed.
        "site_visit_scheduled": {"site_visit_in_progress", "contacted", "site_visit_completed", "lost", "cancelled"},
        "site_visit_in_progress": {"site_visit_review", "contacted", "site_visit_completed", "lost", "cancelled"},
        # The lead waits here until someone other than the visitor approves the visit or sends it back.
        "site_visit_review": {"site_visit_completed", "site_visit_in_progress", "contacted", "lost", "cancelled"},
        # Capturing requirements and asking for an estimate are optional steps before the quotation.
        "site_visit_completed": {"site_visit_scheduled", "requirements_captured", "quotation_draft", "lost", "cancelled"},
        "requirements_captured": {"estimate_requested", "quotation_draft", "lost", "cancelled"},
        "estimate_requested": {"quotation_draft", "lost", "cancelled"},
        # These follow the quotation itself. The client's approval of it is what wins the lead.
        "quotation_draft": {"quotation_sent", "lost", "cancelled"},
        "quotation_sent": {"quotation_draft", "won", "lost", "cancelled"},
        "won": {"converted", "lost", "cancelled"},
        "converted": set(), "lost": {"contacted"}, "cancelled": set(),
    },
    "site_visit": {
        "scheduled": {"in_progress", "cancelled"},
        "in_progress": {"submitted", "declined", "cancelled"},
        "submitted": {"completed", "in_progress", "cancelled"},
        "completed": set(), "declined": set(), "cancelled": set(),
    },
    "survey": {
        "draft": {"submitted"},
        "submitted": {"verified", "returned"},
        "returned": {"submitted"},
        "verified": {"published", "superseded"},
        "published": {"superseded"},
        "superseded": set(),
    },
    "estimate": {
        "draft": {"submitted"},
        "submitted": {"approved", "returned"},
        "returned": {"submitted", "superseded"},
        "approved": {"superseded"},
        "superseded": set(),
    },
    "quotation": {
        "draft": {"review", "withdrawn"},
        "review": {"draft", "issued", "withdrawn"},
        "issued": {"accepted", "correction_requested", "new_requested", "expired", "withdrawn", "superseded"},
        "correction_requested": {"superseded", "withdrawn"},
        "new_requested": {"superseded", "withdrawn"},
        "accepted": {"converted"},
        "converted": set(), "expired": {"superseded"}, "withdrawn": {"superseded"}, "superseded": set(),
    },
    "project": {
        "quoting": {"planned", "cancelled"},  # a lead whose quotation is being agreed, not yet a project
        "planned": {"mobilizing", "on_hold", "cancelled"},
        "mobilizing": {"active", "on_hold", "cancelled"},
        "active": {"on_hold", "quality_inspection", "cancelled"},
        "on_hold": {"mobilizing", "active", "cancelled"},
        "quality_inspection": {"active", "handover_ready"},
        "handover_ready": {"quality_inspection", "handed_over"},
        "handed_over": {"archived"},
        "cancelled": {"archived"}, "archived": set(),
    },
    "design": {
        "draft": {"review"},
        "review": {"draft", "awaiting_client"},
        "awaiting_client": {"approved", "changes_requested"},
        "changes_requested": {"superseded"},
        "approved": {"superseded"},
        "superseded": set(),
    },
    "task": {
        "assigned": {"in_progress", "blocked", "submitted"},
        "in_progress": {"blocked", "submitted"},
        "blocked": {"in_progress"},
        "submitted": {"verified", "rework"},
        "rework": {"in_progress", "submitted", "blocked"},
        "verified": {"rework"},  # reopen (audited)
    },
    "material_request": {
        "requested": {"approved", "rejected", "cancelled"},
        "validated": {"approved", "rejected", "cancelled"},
        "approved": {"ordered", "cancelled"},
        "ordered": {"partially_received", "received", "cancelled"},
        "partially_received": {"received", "closed"},
        "received": {"closed", "returned"},
        "closed": set(), "returned": set(), "rejected": set(), "cancelled": set(),
    },
    "purchase_order": {
        "draft": {"approved", "cancelled"},
        "approved": {"ordered", "cancelled"},
        "ordered": {"partially_received", "received", "cancelled"},
        "partially_received": {"received", "closed"},
        "received": {"closed"},
        "closed": set(), "cancelled": set(),
    },
    "bill": {
        "draft": {"submitted"},
        "submitted": {"project_verified", "returned"},
        "project_verified": {"accounts_reviewed", "returned"},
        "accounts_reviewed": {"approved", "returned", "rejected"},
        "returned": {"submitted"},
        "approved": {"partially_paid", "paid", "reversed"},
        "partially_paid": {"paid", "reversed"},
        "paid": {"reversed"},
        "rejected": set(), "reversed": set(),
    },
    "invoice": {
        "draft": {"issued", "cancelled"},
        "issued": {"partially_paid", "paid", "cancelled"},
        "partially_paid": {"paid", "issued"},
        "paid": {"partially_paid"},
        "cancelled": set(),
    },
    "payment": {
        "pending": {"verified", "rejected"},
        "verified": {"reversal_pending"},
        "reversal_pending": {"reversed", "verified"},
        "rejected": set(), "reversed": set(),
    },
    "change_order": {
        "requested": {"impact_estimated", "cancelled"},
        "impact_estimated": {"owner_approved", "owner_returned", "cancelled"},
        "owner_returned": {"impact_estimated", "cancelled"},
        "owner_approved": {"client_approved", "client_declined"},
        "client_approved": {"applied"},
        "client_declined": set(), "applied": set(), "cancelled": set(),
    },
    "attendance_exception": {
        "open": {"approved", "rejected"},
        "approved": set(), "rejected": set(),
    },
    "snag": {
        "open": {"assigned"},
        "assigned": {"corrected"},
        "corrected": {"verified", "assigned"},
        "verified": {"closed"},
        "closed": set(),
    },
    "ticket": {
        "open": {"assigned"},
        "assigned": {"scheduled", "in_progress"},
        "scheduled": {"in_progress"},
        "in_progress": {"resolved"},
        "resolved": {"verified", "reopened"},
        "verified": {"closed", "reopened"},
        "closed": {"reopened"},
        "reopened": {"assigned"},
    },
    "publication": {
        "pending": {"published", "returned"},
        "published": {"withdrawn"},
        "returned": set(), "withdrawn": set(),
    },
}


def can(machine: str, current: str, target: str) -> bool:
    return target in MACHINES[machine].get(current, set())


def advance(machine: str, obj, target: str, action: str | None = None) -> str:
    current = obj.status
    if not can(machine, current, target):
        raise InvalidState(current, action or target)
    obj.status = target
    return current


def weighted_progress(stages: list[tuple[Decimal, list[tuple[Decimal, bool]]]]) -> Decimal:
    """sum(stage weight x verified completion) / sum(stage weights).

    ``stages`` = [(stage_weight, [(task_weight, verified), ...]), ...]. Empty stages count as 0
    completion but still carry weight only if they have tasks; stages without tasks are excluded so
    they cannot inflate or deflate progress. Returns a percentage (0-100, 2dp).
    """
    total_w = Decimal(0)
    acc = Decimal(0)
    for stage_w, tasks in stages:
        if stage_w < 0:
            raise ValueError("stage weight must be non-negative")
        tw = sum((w for w, _ in tasks), Decimal(0))
        if not tasks or tw <= 0 or stage_w == 0:
            continue
        done = sum((w for w, ok in tasks if ok), Decimal(0))
        total_w += stage_w
        acc += stage_w * done / tw
    if total_w == 0:
        return Decimal("0.00")
    return (acc * 100 / total_w).quantize(Decimal("0.01"))


def detect_cycle(edges: dict[str, set[str]]) -> bool:
    """True if the predecessor graph (task -> predecessors) has a cycle."""
    white, grey, black = 0, 1, 2
    color: dict[str, int] = {}

    def visit(n: str) -> bool:
        color[n] = grey
        for m in edges.get(n, ()):
            c = color.get(m, white)
            if c == grey or (c == white and visit(m)):
                return True
        color[n] = black
        return False

    return any(color.get(n, white) == white and visit(n) for n in list(edges))
