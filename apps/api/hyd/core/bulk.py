"""Reading related rows for a whole page of records in one query, instead of one query per record.

Serializers take a list: ``bills_out(db, bills)``. Inside, ``load`` fetches parents (client, project, user) by id and
``group`` fetches children (lines, allocations) by the id of their parent. ``tests/test_query_counts.py`` fails when
a list starts to need more queries as it gets longer.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager

from sqlalchemy import func, select
from sqlalchemy.orm import Session

_MEMO = "read_memo"


def load(db: Session, model, ids: Iterable) -> dict:
    """Rows of ``model`` by id. Ids may repeat or be None."""
    wanted = {i for i in ids if i is not None}
    if not wanted:
        return {}
    return {o.id: o for o in db.scalars(select(model).where(model.id.in_(wanted)))}


def group(db: Session, column, parents: Iterable[uuid.UUID], *order) -> dict[uuid.UUID, list]:
    """Child rows by parent id, for the child's foreign key ``column``. Parents without children give an empty list."""
    out: dict[uuid.UUID, list] = defaultdict(list)
    wanted = set(parents)
    if wanted:
        for row in db.scalars(select(column.class_).where(column.in_(wanted)).order_by(*order)):
            out[getattr(row, column.key)].append(row)
    return out


def counts(db: Session, column, parents: Iterable[uuid.UUID], *where) -> dict[uuid.UUID, int]:
    """How many child rows each parent has. Parents without any are left out."""
    wanted = set(parents)
    if not wanted:
        return {}
    return dict(db.execute(select(column, func.count()).where(column.in_(wanted), *where).group_by(column)).all())


def names_of(db: Session, user_ids: Iterable) -> dict[uuid.UUID, str]:
    from hyd.models import User

    wanted = {i for i in user_ids if i is not None}
    if not wanted:
        return {}
    return dict(db.execute(select(User.id, User.display_name).where(User.id.in_(wanted))).all())


@contextmanager
def read_memo(db: Session) -> Iterator[None]:
    """Within this block ``once`` keeps its answers. Only for requests that read: a change to roles or members inside
    the block would not be seen."""
    if _MEMO in db.info:
        yield
        return
    db.info[_MEMO] = {}
    try:
        yield
    finally:
        db.info.pop(_MEMO, None)


def memo_active(db: Session) -> bool:
    return _MEMO in db.info


def once[T](db: Session, key, read: Callable[[], T]) -> T:
    memo = db.info.get(_MEMO)
    if memo is None:
        return read()
    if key not in memo:
        memo[key] = read()
    return memo[key]
