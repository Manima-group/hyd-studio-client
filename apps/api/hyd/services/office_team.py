"""Accounts and procurement work for every project, not for one site.

Access still goes by membership, so that anybody can be taken off a project. The office team is put on each new project,
and a person who joins the office team is put on the projects that are running, instead of leaving it to be remembered.
"""

from __future__ import annotations

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from hyd.core.common import users_with_permission
from hyd.core.deps import Principal
from hyd.models import Project, ProjectMember, Role, RolePermission, User

OFFICE = ("invoices.manage", "procurement.manage")
OVER = ("cancelled", "archived")


def join_project(db: Session, pr: Project, p: Principal) -> None:
    """Puts the office team on a new project."""
    team = {uid for perm in OFFICE for uid in users_with_permission(db, perm, invited=True)}
    db.flush()
    have = set(db.scalars(select(ProjectMember.user_id).where(ProjectMember.project_id == pr.id)))
    for uid in team - have:
        db.add(ProjectMember(project_id=pr.id, user_id=uid, responsibility="office", added_by=p.id))


def join_running(db: Session, u: User, role: Role, p: Principal) -> None:
    """Puts a person who was given an office role on the projects they were never on. One they were taken off stays off."""
    office = db.scalar(select(RolePermission.id).where(
        RolePermission.role_id == role.id, or_(*(RolePermission.permission == perm for perm in OFFICE))).limit(1))
    if office is None:
        return
    known = select(ProjectMember.project_id).where(ProjectMember.user_id == u.id)
    for pid in db.scalars(select(Project.id).where(Project.status.not_in(OVER), Project.id.not_in(known))).all():
        db.add(ProjectMember(project_id=pid, user_id=u.id, responsibility="office", added_by=p.id))
