"""Who may create and change whom.

There can be any number of owners. Everybody with ``admin.users`` (owners and admins, unless changed in People) creates and
changes people, within two limits: only an owner can add, change or remove an owner, and nobody can hand out access that
they do not have themselves. At least one owner who can sign in always remains.
"""

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from hyd.core.common import users_with_permission
from hyd.core.deps import Principal
from hyd.core.errors import Forbidden, Validation
from hyd.models import Role, RolePermission, User, UserRole

OWNER = "owner"


def role_permissions(db: Session, role_id: uuid.UUID) -> set[str]:
    return set(db.scalars(select(RolePermission.permission).where(RolePermission.role_id == role_id)))


def owners(db: Session) -> set[uuid.UUID]:
    return set(db.scalars(select(UserRole.user_id).join(Role, Role.id == UserRole.role_id)
                          .where(Role.key == OWNER, UserRole.revoked_at.is_(None))))


def may_change(db: Session, p: Principal, u: User) -> None:
    """Refuses unless ``p`` may change this person. Changes to owners wait for each other, so that two owners who remove one
    another at the same moment cannot both succeed."""
    if u.id not in owners(db):
        return
    if OWNER not in p.roles:
        raise Forbidden("Only an owner can add, change or remove an owner", code="owners_only")
    db.scalar(select(Role.id).where(Role.key == OWNER).with_for_update())


def may_give(p: Principal, permissions: set[str], owner: bool = False) -> None:
    if OWNER in p.roles:
        return
    if owner:
        raise Forbidden("Only an owner can add, change or remove an owner", code="owners_only")
    if permissions - p.permissions:
        raise Forbidden("You can only give access that you have yourself", code="beyond_own_access")


def owner_remains(db: Session) -> None:
    """Call after a change and before the commit."""
    db.flush()
    if not owners(db) & set(users_with_permission(db, "admin.users")):
        raise Validation("At least one owner who can sign in must remain", code="last_admin")
