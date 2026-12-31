"""Who decides on a request from site for materials or tools, and what they need to know to decide."""

import uuid
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from hyd.core.common import users_with_permission
from hyd.models import MaterialRequest, MaterialRequestLine

WAITING = ("requested", "validated")  # "validated" only occurs on requests from before the direct approval


def request_approvers(db: Session, mr: MaterialRequest) -> set[uuid.UUID]:
    """Every request goes straight to the administrators: people with both purchase and owner approval.

    Nobody decides on their own request. An administrator's own request goes to another administrator, or to someone
    else who approves purchases; only when there is no such person may they decide themselves."""
    buyers = set(users_with_permission(db, "materials.approve", mr.project_id))
    admins = buyers & set(users_with_permission(db, "estimate.approve", mr.project_id))
    me = {mr.requested_by}
    return (admins - me) or (buyers - me if mr.requested_by in admins or not admins else set()) or (admins & me)


def requested_before(db: Session, mr: MaterialRequest, line: MaterialRequestLine) -> Decimal | None:
    """How much of the same item other requests on this project already asked for."""
    same = (MaterialRequestLine.material_id == line.material_id if line.material_id
            else func.lower(func.trim(MaterialRequestLine.description)) == line.description.strip().lower())
    return db.scalar(
        select(func.sum(func.coalesce(MaterialRequestLine.approved_quantity, MaterialRequestLine.quantity)))
        .join(MaterialRequest, MaterialRequest.id == MaterialRequestLine.request_id)
        .where(MaterialRequest.project_id == mr.project_id, MaterialRequest.id != mr.id,
               MaterialRequest.status.not_in(("rejected", "cancelled")), MaterialRequestLine.unit == line.unit, same))
