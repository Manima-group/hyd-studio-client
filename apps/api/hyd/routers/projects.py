import uuid
from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, Header
from pydantic import BaseModel, Field
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from hyd.core.bulk import group, load, names_of
from hyd.core.common import PageParams, idem_lookup, idem_store, like, notify, page_params, paginate, users_with_permission
from hyd.core.deps import (
    Principal,
    audit,
    ensure_independent,
    ensure_project,
    get_or_404,
    load_scoped,
    principal,
    visible_project_filter,
)
from hyd.core.errors import Validation
from hyd.core.serialize import dump
from hyd.core.workflow import advance, detect_cycle, weighted_progress
from hyd.db import get_db, utcnow
from hyd.models import (
    AttendanceSession,
    Baseline,
    Client,
    DailyReport,
    Delivery,
    HandoverChecklist,
    MediaAsset,
    Project,
    ProjectMember,
    ProjectTemplate,
    Publication,
    Room,
    Stage,
    Task,
    TaskDependency,
    TaskEvent,
    User,
    WorkUpdate,
)
from hyd.services.office_team import join_project
from hyd.services.overview import verified_progress
from hyd.services.site_location import SiteLocationIn, directions_url, set_location

router = APIRouter(tags=["projects"])

ROOM_TYPES = {"living", "bedroom", "kitchen", "washroom", "balcony", "foyer", "utility", "dining", "study", "other"}


def projects_out(db: Session, rows: list[Project], p: Principal) -> list[dict]:
    clients = load(db, Client, (pr.client_id for pr in rows))
    managers = names_of(db, (pr.manager_user_id for pr in rows))
    money = {"contract_value", "contract_net", "contract_tax"}
    return [dump(pr, exclude=set() if p.has("finance.view", pr.id) else money, client_name=clients[pr.client_id].name,
                 manager_name=managers.get(pr.manager_user_id), directions_url=directions_url(pr)) for pr in rows]


def project_out(db: Session, pr: Project, p: Principal) -> dict:
    return projects_out(db, [pr], p)[0]


# ---------------------------------------------------------------- projects
@router.get("/projects")
def list_projects(status: str | None = None, q: str | None = None, manager_id: uuid.UUID | None = None,
                  params: PageParams = Depends(page_params), p: Principal = Depends(principal),
                  db: Session = Depends(get_db)):
    stmt = (select(Project).join(Client, Client.id == Project.client_id)
            .where(visible_project_filter(db, p, Project.id)).order_by(Project.created_at.desc()))
    if status:
        stmt = stmt.where(Project.status.in_(status.split(",")))
    else:
        stmt = stmt.where(Project.status != "quoting")  # still a lead; found under Quotations
    if q:
        stmt = stmt.where(or_(Project.title.ilike(like(q)), Project.code.ilike(like(q)), Client.name.ilike(like(q))))
    if manager_id:
        stmt = stmt.where(Project.manager_user_id == manager_id)
    page = paginate(db, stmt, params, bulk=lambda rows: projects_out(db, rows, p))
    done = verified_progress(db, [uuid.UUID(x["id"]) for x in page["items"]])
    for x in page["items"]:
        x["verified_progress"] = str(done.get(uuid.UUID(x["id"]), 0))
    return page


class ProjectIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    client_id: uuid.UUID
    property_id: uuid.UUID | None = None
    manager_user_id: uuid.UUID | None = None
    site_address: str | None = None
    start_date: date | None = None
    target_handover: date | None = None
    manager_contact_phone: str | None = Field(default=None, max_length=30)
    notes: str | None = None


@router.post("/projects", status_code=201)
def create_project(body: ProjectIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    from hyd.core.common import next_number

    authority = p.require("projects.manage")
    get_or_404(db, Client, body.client_id)
    pr = Project(code=next_number(db, "project"), **body.model_dump())
    pr.manager_user_id = pr.manager_user_id or p.id
    db.add(pr)
    db.flush()
    for uid in {p.id, pr.manager_user_id}:
        db.add(ProjectMember(project_id=pr.id, user_id=uid, responsibility="management", added_by=p.id))
    join_project(db, pr, p)
    audit(db, "project.created", "project", pr.id, actor=p, authority=authority, project_id=pr.id)
    db.commit()
    return project_out(db, pr, p)


@router.get("/projects/{pid}")
def get_project(pid: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    ensure_project(db, p, pid)
    return project_out(db, db.get(Project, pid), p)


class ProjectPatch(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    property_id: uuid.UUID | None = None
    manager_user_id: uuid.UUID | None = None
    site_address: str | None = None
    start_date: date | None = None
    target_handover: date | None = None
    manager_contact_phone: str | None = None
    notes: str | None = None
    row_version: int | None = None


@router.patch("/projects/{pid}")
def update_project(pid: uuid.UUID, body: ProjectPatch, p: Principal = Depends(principal),
                   db: Session = Depends(get_db)):
    authority = ensure_project(db, p, pid, "projects.manage")
    pr = db.get(Project, pid)
    data = body.model_dump(exclude_unset=True)
    ver = data.pop("row_version", None)
    if ver is not None and ver != pr.row_version:
        from hyd.core.errors import Conflict

        raise Conflict("stale_revision", "This project was changed by someone else")
    if "target_handover" in data and pr.accepted_quotation_version_id:
        raise Validation("After contract acceptance, handover dates change through a change order or revised baseline",
                         code="handover_date_fixed")
    for k, v in data.items():
        setattr(pr, k, v)
    audit(db, "project.updated", "project", pr.id, actor=p, authority=authority, project_id=pr.id, changes=data)
    db.commit()
    return project_out(db, pr, p)


@router.put("/projects/{pid}/site-location")
def set_project_location(pid: uuid.UUID, body: SiteLocationIn, p: Principal = Depends(principal),
                         db: Session = Depends(get_db)):
    """The exact place of the site. Everyone on the project gets directions to it."""
    authority = ensure_project(db, p, pid, "projects.manage")
    pr = db.get(Project, pid)
    set_location(pr, body.location)
    pr.site_address = body.address
    audit(db, "project.site_location_set", "project", pr.id, actor=p, authority=authority, project_id=pr.id)
    db.commit()
    return project_out(db, pr, p)


class ProjectTransition(BaseModel):
    to: str
    reason: str | None = Field(default=None, max_length=1000)


@router.post("/projects/{pid}/transitions")
def transition_project(pid: uuid.UUID, body: ProjectTransition, p: Principal = Depends(principal),
                       db: Session = Depends(get_db)):
    authority = ensure_project(db, p, pid, "projects.manage")
    pr = db.get(Project, pid)
    if pr.status == "quoting":
        raise Validation("Start or close it from its enquiry", code="stage_set_by_quotation")
    if body.to == "handed_over":
        raise Validation("Handover is completed through the handover checklist", code="use_handover")
    if body.to in ("on_hold", "cancelled") and not body.reason:
        raise Validation("A reason is required", {"reason": "required"}, code="reason_required")
    if body.to == "cancelled":
        p.require("estimate.approve", project_id=pid)  # owner-level authority
    if body.to == "handover_ready":
        from hyd.routers.quality import readiness_blockers

        blockers = readiness_blockers(db, pid, final=False)
        if "snags_open" in blockers:
            raise Validation("Mandatory snags must be closed before handover readiness", code="snags_open")
        if blockers:
            raise Validation("Mandatory handover items are incomplete", {"blockers": ",".join(blockers)},
                             code="handover_blocked")
    old = advance("project", pr, body.to)
    if body.to == "cancelled":
        pr.closed_reason = body.reason
    audit(db, "project.transition", "project", pr.id, actor=p, authority=authority, project_id=pid, frm=old,
          to=body.to, reason=body.reason)
    db.commit()
    return project_out(db, pr, p)


# ---------------------------------------------------------------- members
@router.get("/projects/{pid}/members")
def list_members(pid: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    ensure_project(db, p, pid)
    rows = db.execute(select(ProjectMember, User).join(User, User.id == ProjectMember.user_id)
                      .where(ProjectMember.project_id == pid, ProjectMember.removed_at.is_(None))).all()
    return [{"id": str(m.id), "user_id": str(u.id), "display_name": u.display_name, "trade": u.trade,
             "phone": u.phone if p.has("projects.manage", pid) else None, "responsibility": m.responsibility}
            for m, u in rows]


class MemberIn(BaseModel):
    user_id: uuid.UUID
    responsibility: str | None = Field(default=None, max_length=80)


@router.post("/projects/{pid}/members", status_code=201)
def add_member(pid: uuid.UUID, body: MemberIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    if not p.has("admin.users"):
        ensure_project(db, p, pid, "projects.manage")
    u = get_or_404(db, User, body.user_id)
    exists = db.scalar(select(ProjectMember).where(ProjectMember.project_id == pid, ProjectMember.user_id == u.id,
                                                   ProjectMember.removed_at.is_(None)))
    if exists:
        return {"id": str(exists.id)}
    m = ProjectMember(project_id=pid, user_id=u.id, responsibility=body.responsibility, added_by=p.id)
    db.add(m)
    u.permission_version += 1
    db.flush()
    audit(db, "project.member_added", "project", pid, actor=p, project_id=pid, user=str(u.id))
    notify(db, [u.id], "project.assigned", "You were added to a project", link=f"/projects/{pid}", project_id=pid)
    db.commit()
    return {"id": str(m.id)}


@router.post("/projects/{pid}/members/{user_id}/remove")
def remove_member(pid: uuid.UUID, user_id: uuid.UUID, p: Principal = Depends(principal),
                  db: Session = Depends(get_db)):
    if not p.has("admin.users"):
        ensure_project(db, p, pid, "projects.manage")
    m = db.scalar(select(ProjectMember).where(ProjectMember.project_id == pid, ProjectMember.user_id == user_id,
                                              ProjectMember.removed_at.is_(None)))
    if m is None:
        raise Validation("Not a member", code="not_a_member")
    m.removed_at, m.removed_by = utcnow(), p.id
    db.get(User, user_id).permission_version += 1
    audit(db, "project.member_removed", "project", pid, actor=p, project_id=pid, user=str(user_id))
    db.commit()
    return {"ok": True}


# ---------------------------------------------------------------- rooms
class RoomIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    floor: str | None = Field(default=None, max_length=40)
    room_type: str = "other"
    notes: str | None = None
    sort: int = 0


@router.get("/projects/{pid}/rooms")
def list_rooms(pid: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    ensure_project(db, p, pid)
    return [dump(r) for r in db.scalars(select(Room).where(Room.project_id == pid).order_by(Room.sort, Room.name))]


@router.post("/projects/{pid}/rooms", status_code=201)
def add_room(pid: uuid.UUID, body: RoomIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    authority = ensure_project(db, p, pid, "projects.manage", "survey.edit", "tasks.manage")
    if body.room_type not in ROOM_TYPES:
        raise Validation("Unknown room type", {"room_type": body.room_type}, code="unknown_choice")
    r = Room(project_id=pid, **body.model_dump())
    db.add(r)
    db.flush()
    audit(db, "room.created", "room", r.id, actor=p, authority=authority, project_id=pid)
    db.commit()
    return dump(r)


@router.patch("/rooms/{rid}")
def update_room(rid: uuid.UUID, body: RoomIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    r, authority = load_scoped(db, p, Room, rid, "projects.manage", "survey.edit", "tasks.manage")
    if body.room_type not in ROOM_TYPES:
        raise Validation("Unknown room type", {"room_type": body.room_type}, code="unknown_choice")
    for k, v in body.model_dump().items():
        setattr(r, k, v)
    audit(db, "room.updated", "room", r.id, actor=p, authority=authority, project_id=r.project_id)
    db.commit()
    return dump(r)


# ---------------------------------------------------------------- stages & template
class StageIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    weight: Decimal = Field(ge=0)
    sort: int = 0
    milestone_review: bool = False


@router.get("/projects/{pid}/stages")
def list_stages(pid: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    ensure_project(db, p, pid)
    return [dump(s) for s in db.scalars(select(Stage).where(Stage.project_id == pid).order_by(Stage.sort))]


@router.post("/projects/{pid}/stages", status_code=201)
def add_stage(pid: uuid.UUID, body: StageIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    authority = ensure_project(db, p, pid, "tasks.manage")
    s = Stage(project_id=pid, **body.model_dump())
    db.add(s)
    db.flush()
    audit(db, "stage.created", "stage", s.id, actor=p, authority=authority, project_id=pid)
    db.commit()
    return dump(s)


@router.patch("/stages/{sid}")
def update_stage(sid: uuid.UUID, body: StageIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    s, authority = load_scoped(db, p, Stage, sid, "tasks.manage")
    before = dump(s)
    for k, v in body.model_dump().items():
        setattr(s, k, v)
    audit(db, "stage.updated", "stage", s.id, actor=p, authority=authority, project_id=s.project_id,
          before={"weight": before["weight"]}, after={"weight": str(body.weight)})
    db.commit()
    return dump(s)


class ApplyTemplate(BaseModel):
    template_id: uuid.UUID


@router.post("/projects/{pid}/apply-template")
def apply_template(pid: uuid.UUID, body: ApplyTemplate, p: Principal = Depends(principal),
                   db: Session = Depends(get_db)):
    authority = ensure_project(db, p, pid, "tasks.manage")
    t = get_or_404(db, ProjectTemplate, body.template_id)
    base = db.scalar(select(Stage.sort).where(Stage.project_id == pid).order_by(Stage.sort.desc()).limit(1)) or 0
    created = 0
    for i, st in enumerate(t.stages, start=1):
        stage = Stage(project_id=pid, name=st["name"], weight=Decimal(str(st.get("weight", 1))), sort=base + i,
                      milestone_review=bool(st.get("milestone_review", False)))
        db.add(stage)
        db.flush()
        for task in st.get("tasks", []):
            db.add(Task(project_id=pid, stage_id=stage.id, title=task["title"],
                        weight=Decimal(str(task.get("weight", 1))), evidence_required=bool(task.get("evidence", False)),
                        trade=task.get("trade")))
            created += 1
    audit(db, "project.template_applied", "project", pid, actor=p, authority=authority, project_id=pid,
          template=str(t.id))
    db.commit()
    return {"stages": len(t.stages), "tasks": created}


@router.post("/stages/{sid}/milestone-review")
def review_milestone(sid: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    s, authority = load_scoped(db, p, Stage, sid, "milestones.verify")
    pending = db.scalar(select(Task.id).where(Task.stage_id == s.id, Task.status != "verified").limit(1))
    if pending:
        raise Validation("All tasks in the stage must be verified first", code="tasks_unverified")
    s.milestone_status, s.milestone_reviewed_by = "reviewed", p.id
    audit(db, "stage.milestone_reviewed", "stage", s.id, actor=p, authority=authority, project_id=s.project_id)
    db.commit()
    return dump(s)


# ---------------------------------------------------------------- tasks
def _tasks_out(db: Session, tasks: list[Task]) -> list[dict]:
    before = group(db, TaskDependency.task_id, (t.id for t in tasks))
    names = names_of(db, (t.assignee_id for t in tasks))
    out = []
    for t in tasks:
        due = t.revised_due or t.planned_due
        out.append(dump(t, predecessors=[str(d.predecessor_id) for d in before[t.id]],
                        overdue=bool(due and due < date.today() and t.status != "verified"), effective_due=due,
                        assignee_name=names.get(t.assignee_id)))
    return out


def _task_out(db: Session, t: Task) -> dict:
    return _tasks_out(db, [t])[0]


@router.get("/projects/{pid}/tasks")
def list_tasks(pid: uuid.UUID, status: str | None = None, mine: bool = False, stage_id: uuid.UUID | None = None,
               room_id: uuid.UUID | None = None, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    ensure_project(db, p, pid)
    stmt = select(Task).where(Task.project_id == pid).order_by(Task.planned_due.nulls_last(), Task.title)
    # Workers see only their own assignments.
    if mine or not (p.has("tasks.manage", pid) or p.has("tasks.verify", pid) or p.has("projects.manage", pid)):
        stmt = stmt.where(Task.assignee_id == p.id)
    if status:
        stmt = stmt.where(Task.status.in_(status.split(",")))
    if stage_id:
        stmt = stmt.where(Task.stage_id == stage_id)
    if room_id:
        stmt = stmt.where(Task.room_id == room_id)
    return _tasks_out(db, db.scalars(stmt).all())


@router.get("/my/tasks")
def my_tasks(p: Principal = Depends(principal), db: Session = Depends(get_db)):
    stmt = (select(Task, Project).join(Project, Project.id == Task.project_id)
            .where(Task.assignee_id == p.id, Task.status != "verified",
                   Project.status.not_in(["archived", "cancelled", "handed_over"]))
            .order_by(Task.planned_due.nulls_last()))
    rows = db.execute(stmt.limit(300)).all()
    return [out | {"project_title": pr.title, "project_code": pr.code}
            for (_, pr), out in zip(rows, _tasks_out(db, [t for t, _ in rows]), strict=True)]


class TaskIn(BaseModel):
    stage_id: uuid.UUID
    room_id: uuid.UUID | None = None
    title: str = Field(min_length=1, max_length=200)
    description: str | None = None
    assignee_id: uuid.UUID | None = None
    priority: str = Field(default="normal", pattern="^(low|normal|high|urgent)$")
    weight: Decimal = Field(default=Decimal("1"), gt=0)
    planned_start: date | None = None
    planned_due: date | None = None
    evidence_required: bool = False
    planned_workers: int | None = Field(default=None, ge=0)
    trade: str | None = Field(default=None, max_length=60)
    predecessor_ids: list[uuid.UUID] = []


def _check_assignee(db: Session, pid: uuid.UUID, uid: uuid.UUID | None) -> None:
    if uid and not db.scalar(select(ProjectMember.id).where(ProjectMember.project_id == pid,
                                                            ProjectMember.user_id == uid,
                                                            ProjectMember.removed_at.is_(None))):
        raise Validation("Assignee must be a member of the project", {"assignee_id": "not_member"}, code="not_a_member")


def _set_predecessors(db: Session, t: Task, pred_ids: list[uuid.UUID]) -> None:
    for d in db.scalars(select(TaskDependency).where(TaskDependency.task_id == t.id)):
        db.delete(d)
    db.flush()
    for pid_ in set(pred_ids):
        other = db.get(Task, pid_)
        if other is None or other.project_id != t.project_id:
            raise Validation("Predecessor must be a task in the same project", {"predecessor_ids": str(pid_)},
                             code="wrong_project")
        db.add(TaskDependency(task_id=t.id, predecessor_id=pid_))
    db.flush()
    edges: dict[str, set[str]] = {}
    for d in db.scalars(select(TaskDependency).join(Task, Task.id == TaskDependency.task_id)
                        .where(Task.project_id == t.project_id)):
        edges.setdefault(str(d.task_id), set()).add(str(d.predecessor_id))
    if detect_cycle(edges):
        raise Validation("These dependencies would create a circular chain", code="dependency_cycle")


@router.post("/projects/{pid}/tasks", status_code=201)
def create_task(pid: uuid.UUID, body: TaskIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    authority = ensure_project(db, p, pid, "tasks.manage")
    stage = get_or_404(db, Stage, body.stage_id)
    if stage.project_id != pid:
        raise Validation("Stage belongs to another project", code="wrong_project")
    if body.room_id and get_or_404(db, Room, body.room_id).project_id != pid:
        raise Validation("Room belongs to another project", code="wrong_project")
    if body.planned_start and body.planned_due and body.planned_due < body.planned_start:
        raise Validation("Due date is before start date", {"planned_due": "invalid"}, code="end_before_start")
    _check_assignee(db, pid, body.assignee_id)
    data = body.model_dump(exclude={"predecessor_ids"})
    t = Task(project_id=pid, **data)
    db.add(t)
    db.flush()
    _set_predecessors(db, t, body.predecessor_ids)
    if t.assignee_id:
        notify(db, [t.assignee_id], "task.assigned", f"New task: {t.title}", link=f"/tasks/{t.id}", project_id=pid,
               exclude=p.id)
    audit(db, "task.created", "task", t.id, actor=p, authority=authority, project_id=pid)
    db.commit()
    return _task_out(db, t)


class TaskPatch(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = None
    room_id: uuid.UUID | None = None
    assignee_id: uuid.UUID | None = None
    priority: str | None = Field(default=None, pattern="^(low|normal|high|urgent)$")
    weight: Decimal | None = Field(default=None, gt=0)
    planned_start: date | None = None
    planned_due: date | None = None
    revised_due: date | None = None
    revision_reason: str | None = None
    evidence_required: bool | None = None
    planned_workers: int | None = Field(default=None, ge=0)
    trade: str | None = None
    predecessor_ids: list[uuid.UUID] | None = None
    row_version: int | None = None


@router.patch("/tasks/{tid}")
def update_task(tid: uuid.UUID, body: TaskPatch, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    t, authority = load_scoped(db, p, Task, tid, "tasks.manage")
    data = body.model_dump(exclude_unset=True)
    ver = data.pop("row_version", None)
    if ver is not None and ver != t.row_version:
        from hyd.core.errors import Conflict

        raise Conflict("stale_revision", "This task was changed by someone else")
    if "revised_due" in data and not (data.get("revision_reason") or "").strip():
        raise Validation("A reason is required to revise a due date", {"revision_reason": "required"}, code="reason_required")
    if "assignee_id" in data:
        _check_assignee(db, t.project_id, data["assignee_id"])
    preds = data.pop("predecessor_ids", None)
    for k, v in data.items():
        setattr(t, k, v)
    if preds is not None:
        _set_predecessors(db, t, preds)
    if "revised_due" in data:
        db.add(TaskEvent(task_id=t.id, actor_id=p.id, reason=f"due revised to {data['revised_due']}: "
                         f"{data['revision_reason']}"))
    if data.get("assignee_id"):
        notify(db, [t.assignee_id], "task.assigned", f"Task assigned: {t.title}", link=f"/tasks/{t.id}",
               project_id=t.project_id, exclude=p.id)
    audit(db, "task.updated", "task", t.id, actor=p, authority=authority, project_id=t.project_id, changes=data)
    db.commit()
    return _task_out(db, t)


@router.get("/tasks/{tid}")
def get_task(tid: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    t, _ = load_scoped(db, p, Task, tid)
    if t.assignee_id != p.id and not (p.has("tasks.manage", t.project_id) or p.has("tasks.verify", t.project_id)
                                      or p.has("projects.manage", t.project_id)):
        from hyd.core.errors import NotFound

        raise NotFound("Task")
    updates = [dump(u) for u in db.scalars(select(WorkUpdate).where(WorkUpdate.task_id == t.id)
                                            .order_by(WorkUpdate.created_at.desc()))]
    events = [dump(e) for e in db.scalars(select(TaskEvent).where(TaskEvent.task_id == t.id)
                                           .order_by(TaskEvent.created_at.desc()))]
    return _task_out(db, t) | {"updates": updates, "events": events}


class WorkUpdateIn(BaseModel):
    status: str = Field(pattern="^(in_progress|blocked|submitted)$")
    note: str | None = Field(default=None, max_length=4000)
    media_ids: list[uuid.UUID] = []
    on_behalf_of: uuid.UUID | None = None


@router.post("/tasks/{tid}/updates", status_code=201)
def submit_update(tid: uuid.UUID, body: WorkUpdateIn, p: Principal = Depends(principal),
                  idempotency_key: str | None = Header(default=None), db: Session = Depends(get_db)):
    scope = f"{p.id}:task_update:{tid}"
    if (prev := idem_lookup(db, scope, idempotency_key)) is not None:
        return prev
    t, _ = load_scoped(db, p, Task, tid)
    if body.on_behalf_of:
        authority = p.require("tasks.verify", project_id=t.project_id)  # supervisor submits for team
        if body.on_behalf_of != t.assignee_id:
            raise Validation("On-behalf submissions must be for the assigned worker", code="not_the_assignee")
    else:
        authority = p.require("tasks.submit", project_id=t.project_id)
        if t.assignee_id != p.id:
            from hyd.core.errors import Forbidden

            raise Forbidden("Only the assignee can submit updates for this task", code="not_the_assignee")
    if body.status == "blocked" and not body.note:
        raise Validation("Describe the blocker", {"note": "required"}, code="blocker_needed")
    for mid in body.media_ids:
        m = get_or_404(db, MediaAsset, mid)
        if m.project_id != t.project_id:
            raise Validation("Evidence belongs to another project", code="wrong_project")
    if body.status == "submitted" and t.evidence_required and not body.media_ids:
        raise Validation("Photo evidence is required for this task", {"media_ids": "required"},
                         code="evidence_required")
    current = t.status
    if current != body.status:
        advance("task", t, body.status, "update")
    if body.status in ("in_progress", "submitted") and t.actual_start is None:
        t.actual_start = utcnow()
    t.blocker_note = body.note if body.status == "blocked" else None
    wu = WorkUpdate(project_id=t.project_id, task_id=t.id, submitted_by=p.id, on_behalf_of=body.on_behalf_of,
                    reported_status=body.status, note=body.note, media_ids=[str(m) for m in body.media_ids],
                    decision="pending" if body.status == "submitted" else "noted")
    db.add(wu)
    db.add(TaskEvent(task_id=t.id, actor_id=p.id, from_status=current, to_status=body.status, reason=body.note))
    db.flush()
    if body.status in ("submitted", "blocked"):
        notify(db, users_with_permission(db, "tasks.verify", t.project_id), f"task.{body.status}",
               f"{'Work submitted' if body.status == 'submitted' else 'Blocker reported'}: {t.title}",
               link=f"/tasks/{t.id}", project_id=t.project_id, exclude=p.id)
    audit(db, "task.update_submitted", "task", t.id, actor=p, authority=authority, project_id=t.project_id,
          status=body.status, on_behalf_of=body.on_behalf_of)
    out = dump(wu)
    idem_store(db, scope, idempotency_key, out)
    db.commit()
    return out


class ReviewIn(BaseModel):
    reason: str | None = Field(default=None, max_length=2000)


@router.post("/work-updates/{wid}/verify")
def verify_update(wid: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    wu, authority = load_scoped(db, p, WorkUpdate, wid, "tasks.verify")
    t = db.get(Task, wu.task_id)
    ensure_independent(p, wu.submitted_by, wu.on_behalf_of, t.assignee_id, what="this work")
    if wu.decision != "pending" or t.status != "submitted":
        raise Validation("This submission is not awaiting verification", code="invalid_state")
    advance("task", t, "verified", "verify")
    wu.decision, wu.reviewed_by, wu.reviewed_at = "verified", p.id, utcnow()
    t.actual_end = utcnow()
    db.add(TaskEvent(task_id=t.id, actor_id=p.id, from_status="submitted", to_status="verified"))
    notify(db, [t.assignee_id], "task.verified", f"Work verified: {t.title}", link=f"/tasks/{t.id}",
           project_id=t.project_id)
    audit(db, "task.verified", "task", t.id, actor=p, authority=authority, project_id=t.project_id)
    db.commit()
    return _task_out(db, t)


@router.post("/work-updates/{wid}/return")
def return_update(wid: uuid.UUID, body: ReviewIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    wu, authority = load_scoped(db, p, WorkUpdate, wid, "tasks.verify")
    t = db.get(Task, wu.task_id)
    if not body.reason:
        raise Validation("A reason is required", {"reason": "required"}, code="reason_required")
    ensure_independent(p, wu.submitted_by, t.assignee_id, what="this work")
    if wu.decision != "pending" or t.status != "submitted":
        raise Validation("This submission is not awaiting verification", code="invalid_state")
    advance("task", t, "rework", "return")
    wu.decision, wu.reviewed_by, wu.reviewed_at, wu.review_reason = "returned", p.id, utcnow(), body.reason
    db.add(TaskEvent(task_id=t.id, actor_id=p.id, from_status="submitted", to_status="rework", reason=body.reason))
    notify(db, [t.assignee_id], "task.returned", f"Rework needed: {t.title}", body=body.reason,
           link=f"/tasks/{t.id}", project_id=t.project_id)
    audit(db, "task.returned", "task", t.id, actor=p, authority=authority, project_id=t.project_id,
          reason=body.reason)
    db.commit()
    return _task_out(db, t)


@router.post("/tasks/{tid}/reopen")
def reopen_task(tid: uuid.UUID, body: ReviewIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    t, authority = load_scoped(db, p, Task, tid, "tasks.verify", "tasks.manage")
    if not body.reason:
        raise Validation("A reason is required to reopen verified work", {"reason": "required"}, code="reason_required")
    advance("task", t, "rework", "reopen")
    t.actual_end = None
    db.add(TaskEvent(task_id=t.id, actor_id=p.id, from_status="verified", to_status="rework", reason=body.reason))
    stage = db.get(Stage, t.stage_id)
    stage.milestone_status = "open"
    audit(db, "task.reopened", "task", t.id, actor=p, authority=authority, project_id=t.project_id,
          reason=body.reason)
    db.commit()
    return _task_out(db, t)


# ---------------------------------------------------------------- progress & timeline
def compute_progress(db: Session, pid: uuid.UUID) -> tuple[Decimal, list[dict]]:
    stages = db.scalars(select(Stage).where(Stage.project_id == pid).order_by(Stage.sort)).all()
    by_stage = group(db, Task.stage_id, (s.id for s in stages))
    data, detail = [], []
    for s in stages:
        tasks = by_stage[s.id]
        pairs = [(t.weight, t.status == "verified") for t in tasks]
        data.append((s.weight, pairs))
        tw = sum((w for w, _ in pairs), Decimal(0))
        done = sum((w for w, ok in pairs if ok), Decimal(0))
        detail.append({"stage_id": str(s.id), "name": s.name, "weight": str(s.weight), "tasks": len(tasks),
                       "verified_tasks": sum(1 for _, ok in pairs if ok),
                       "completion": str((done * 100 / tw).quantize(Decimal("0.01")) if tw else Decimal("0.00")),
                       "milestone_status": s.milestone_status})
    return weighted_progress(data), detail


@router.get("/projects/{pid}/progress")
def project_progress(pid: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    ensure_project(db, p, pid)
    pct, detail = compute_progress(db, pid)
    pr = db.get(Project, pid)
    return {"verified_progress": str(pct), "published_progress": str(pr.published_progress),
            "published_at": pr.published_progress_at.isoformat() if pr.published_progress_at else None,
            "stages": detail}


@router.post("/projects/{pid}/progress/publish")
def publish_progress(pid: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    authority = ensure_project(db, p, pid, "updates.publish")
    pct, _ = compute_progress(db, pid)
    pr = db.get(Project, pid)
    before = pr.published_progress
    pr.published_progress, pr.published_progress_at = pct, utcnow()
    db.add(Publication(project_id=pid, kind="progress", title="progress", body=str(pct), status="published",
                       requested_by=p.id, published_by=p.id, published_at=utcnow()))
    audit(db, "progress.published", "project", pid, actor=p, authority=authority, project_id=pid,
          before=before, after=pct)
    db.commit()
    return {"published_progress": str(pct)}


@router.get("/projects/{pid}/timeline")
def timeline(pid: uuid.UUID, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    ensure_project(db, p, pid)
    stages = db.scalars(select(Stage).where(Stage.project_id == pid).order_by(Stage.sort)).all()
    tasks: dict[str, list] = {str(s.id): [] for s in stages}
    for t in _tasks_out(db, db.scalars(select(Task).where(Task.stage_id.in_([s.id for s in stages]))
                                       .order_by(Task.planned_start.nulls_last())).all()):
        tasks[t["stage_id"]].append(t)
    out = [dump(s, tasks=tasks[str(s.id)]) for s in stages]
    pr = db.get(Project, pid)
    baselines = [dump(b) for b in db.scalars(select(Baseline).where(Baseline.project_id == pid)
                                             .order_by(Baseline.version))]
    return {"project": {"start_date": pr.start_date, "target_handover": pr.target_handover,
                        "revised_handover": pr.revised_handover}, "stages": out,
            "baselines": baselines if p.has("finance.view", pid) else []}


# ---------------------------------------------------------------- daily reports
class DailyIn(BaseModel):
    report_date: date
    summary: str = Field(min_length=1, max_length=6000)
    blockers: str | None = Field(default=None, max_length=4000)
    tomorrow_plan: str | None = Field(default=None, max_length=4000)


@router.post("/projects/{pid}/daily-reports", status_code=201)
def submit_daily(pid: uuid.UUID, body: DailyIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    authority = ensure_project(db, p, pid, "reports.daily")
    from datetime import datetime, time, timedelta
    from zoneinfo import ZoneInfo

    tz = ZoneInfo("Asia/Kolkata")
    start = datetime.combine(body.report_date, time.min, tz)
    end = start + timedelta(days=1)
    facts = {
        "task_updates": len(db.scalars(select(WorkUpdate.id).where(
            WorkUpdate.project_id == pid, WorkUpdate.created_at >= start, WorkUpdate.created_at < end)).all()),
        "verified_tasks": len(db.scalars(select(WorkUpdate.id).where(
            WorkUpdate.project_id == pid, WorkUpdate.decision == "verified", WorkUpdate.reviewed_at >= start,
            WorkUpdate.reviewed_at < end)).all()),
        "attendance_sessions": len(db.scalars(select(AttendanceSession.id).where(
            AttendanceSession.project_id == pid, AttendanceSession.started_at >= start,
            AttendanceSession.started_at < end)).all()),
        "deliveries": len(db.scalars(select(Delivery.id).where(Delivery.project_id == pid,
                                                               Delivery.received_on == body.report_date)).all()),
        "blocked_tasks": len(db.scalars(select(Task.id).where(Task.project_id == pid, Task.status == "blocked")).all()),
    }
    r = DailyReport(project_id=pid, author_id=p.id, auto_facts=facts, **body.model_dump())
    db.add(r)
    db.flush()
    notify(db, users_with_permission(db, "updates.publish", pid), "daily_report.submitted",
           f"Daily report {body.report_date}", link=f"/daily-reports/{r.id}", project_id=pid, exclude=p.id)
    audit(db, "daily_report.submitted", "daily_report", r.id, actor=p, authority=authority, project_id=pid)
    db.commit()
    return dump(r)


@router.get("/projects/{pid}/daily-reports")
def list_daily(pid: uuid.UUID, params: PageParams = Depends(page_params), p: Principal = Depends(principal),
               db: Session = Depends(get_db)):
    ensure_project(db, p, pid, "reports.daily", "updates.publish")
    stmt = select(DailyReport).where(DailyReport.project_id == pid).order_by(DailyReport.report_date.desc())
    return paginate(db, stmt, params, dump)


class DailyReview(BaseModel):
    decision: str = Field(pattern="^(approved|returned)$")
    note: str | None = None
    client_summary: str | None = Field(default=None, max_length=2000)
    publish: bool = False


@router.post("/daily-reports/{rid}/review")
def review_daily(rid: uuid.UUID, body: DailyReview, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    r, authority = load_scoped(db, p, DailyReport, rid, "updates.publish")
    if r.status != "submitted":
        raise Validation("Report already reviewed", code="invalid_state")
    ensure_independent(p, r.author_id, what="this report")
    if body.decision == "returned" and not body.note:
        raise Validation("A note is required when returning", {"note": "required"}, code="reason_required")
    r.status, r.reviewed_by, r.review_note = body.decision, p.id, body.note
    if body.decision == "approved" and body.publish:
        if not (body.client_summary or "").strip():
            raise Validation("Write the client-facing summary to publish", {"client_summary": "required"},
                             code="client_summary_needed")
        r.client_summary, r.published_at = body.client_summary, utcnow()
        db.add(Publication(project_id=r.project_id, kind="update", daily_report_id=r.id,
                           title=str(r.report_date), body=body.client_summary, status="published",
                           requested_by=r.author_id, published_by=p.id, published_at=utcnow()))
    audit(db, "daily_report.reviewed", "daily_report", r.id, actor=p, authority=authority, project_id=r.project_id,
          decision=body.decision, published=body.publish)
    db.commit()
    return dump(r)


# ---------------------------------------------------------------- handover checklist bootstrap
def ensure_checklist(db: Session, pid: uuid.UUID) -> HandoverChecklist:
    from hyd.models import HandoverItem

    cl = db.scalar(select(HandoverChecklist).where(HandoverChecklist.project_id == pid))
    if cl:
        return cl
    cl = HandoverChecklist(project_id=pid)
    db.add(cl)
    db.flush()
    defaults = [
        ("contracted_work", "Contracted work complete"), ("final_inspection", "Final inspection completed"),
        ("electrical_plumbing", "Electrical and plumbing checks"), ("carpentry_finish", "Carpentry and finishing checks"),
        ("snags_resolved", "All mandatory snags resolved"), ("walkthrough", "Client walkthrough"),
        ("reconciliation", "Payment reconciliation per agreed terms"), ("client_acceptance", "Client acceptance"),
        ("warranty_docs", "Warranty and maintenance documents"),
    ]
    for i, (k, label) in enumerate(defaults):
        db.add(HandoverItem(checklist_id=cl.id, key=k, label=label, mandatory=True, sort=i))
    db.flush()
    return cl
