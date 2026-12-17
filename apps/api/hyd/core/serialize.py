from __future__ import annotations

import uuid
from datetime import date, datetime, time
from decimal import Decimal

from sqlalchemy import inspect

INTERNAL_COST_FIELDS = {"cost_rate", "material_cost_rate", "labour_cost_rate", "cost_impact", "labour_rate"}
NEVER = {"password_hash", "mfa_secret", "invite_token_hash", "reset_token_hash", "token_hash", "code_hash",
         "csrf_token", "storage_key"}


def jsonable(v):
    if isinstance(v, Decimal):
        return str(v)
    if isinstance(v, uuid.UUID):
        return str(v)
    if isinstance(v, datetime | date | time):
        return v.isoformat()
    if isinstance(v, dict):
        return {k: jsonable(x) for k, x in v.items()}
    if isinstance(v, list | tuple):
        return [jsonable(x) for x in v]
    return v


def dump(obj, *, exclude: set[str] | frozenset = frozenset(), include_costs: bool = True, **extra) -> dict:
    out = {}
    for attr in inspect(obj).mapper.column_attrs:
        k = attr.key
        if k in NEVER or k in exclude or (not include_costs and k in INTERNAL_COST_FIELDS):
            continue
        out[k] = jsonable(getattr(obj, k))
    out.update({k: jsonable(v) for k, v in extra.items()})
    return out


def pick(obj, fields: list[str]) -> dict:
    return {f: jsonable(getattr(obj, f)) for f in fields}
