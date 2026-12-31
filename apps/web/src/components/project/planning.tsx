"use client";

import { ListChecks } from "lucide-react";
import Link from "next/link";
import { useState, type FormEvent } from "react";

import { ActionButton, ACTIONS_ROW, clean, useForm, type Room, type Stage, type TabProps } from "@/components/project/common";
import {
  Button, Check, Empty, ErrorNote, Line, Loading, Modal, Panel, SelectField, StatusTag, TextArea, TextField, useAction, useLoad,
} from "@/components/ui";
import { Row, Table } from "@/components/ui/table";
import { api } from "@/lib/api";
import { fmtDate } from "@/lib/format";
import { useUsers } from "@/lib/hooks";
import { useI18n } from "@/lib/i18n";
import { useSession } from "@/lib/session";

export type Task = {
  id: string; project_id: string; stage_id: string; room_id: string | null; title: string; description: string | null;
  assignee_id: string | null; assignee_name: string | null; priority: string; weight: string; status: string;
  planned_start: string | null; planned_due: string | null; revised_due: string | null; revision_reason: string | null;
  effective_due: string | null; overdue: boolean; evidence_required: boolean; blocker_note: string | null;
  planned_workers: number | null; trade: string | null; predecessors: string[]; row_version: number;
};
type Template = { id: string; name: string; active: boolean };

export const PRIORITIES = ["low", "normal", "high", "urgent"];
export const ROOM_TYPES = ["living", "bedroom", "kitchen", "washroom", "balcony", "foyer", "utility", "dining", "study", "other"];

function TaskForm({ project, stages, rooms, tasks, task, onDone }: {
  project: TabProps["project"]; stages: Stage[]; rooms: Room[]; tasks: Task[]; task?: Task; onDone: () => void;
}) {
  const { t } = useI18n();
  const users = useUsers();
  const { run, busy, fieldErrors } = useAction();
  const [f, set] = useForm({
    stage_id: task?.stage_id ?? stages[0]?.id ?? "", room_id: task?.room_id ?? "", title: task?.title ?? "", description: task?.description ?? "",
    assignee_id: task?.assignee_id ?? "", priority: task?.priority ?? "normal", weight: task?.weight ?? "1", planned_start: task?.planned_start ?? "",
    planned_due: task?.planned_due ?? "", revised_due: task?.revised_due ?? "", revision_reason: "", trade: task?.trade ?? "",
    planned_workers: task?.planned_workers ? String(task.planned_workers) : "", evidence_required: task?.evidence_required ?? false,
  });
  const [preds, setPreds] = useState<string[]>(task?.predecessors ?? []);
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    const { revised_due, revision_reason, stage_id, ...rest } = f;
    const body: Record<string, unknown> = { ...clean(rest), planned_workers: f.planned_workers ? Number(f.planned_workers) : null, predecessor_ids: preds };
    let r;
    if (task) {
      if (revised_due && revised_due !== task.revised_due) Object.assign(body, { revised_due, revision_reason });
      r = await run(() => api.patch(`/tasks/${task.id}`, { ...body, row_version: task.row_version }), t("common.saved"));
    } else {
      r = await run(() => api.post(`/projects/${project.id}/tasks`, { ...body, stage_id }), t("tasks.created"));
    }
    if (r) onDone();
  };
  return (
    <form onSubmit={submit} className="grid gap-3 sm:grid-cols-2">
      <TextField className="sm:col-span-2" label={t("tasks.title_field")} required value={f.title} onChange={set("title")} error={fieldErrors.title} />
      {!task ? <SelectField label={t("tasks.stage")} required value={f.stage_id} onChange={set("stage_id")}
        options={stages.map((s) => ({ value: s.id, label: s.name }))} /> : null}
      <SelectField label={t("tasks.room")} value={f.room_id} onChange={set("room_id")} placeholder={t("common.none")}
        options={rooms.map((r) => ({ value: r.id, label: r.name }))} />
      <SelectField label={t("tasks.assignee")} value={f.assignee_id} onChange={set("assignee_id")} placeholder={t("common.unassigned")}
        options={users.map((u) => ({ value: u.id, label: u.display_name }))} error={fieldErrors.assignee_id} />
      <SelectField label={t("tasks.priority")} value={f.priority} onChange={set("priority")}
        options={PRIORITIES.map((p) => ({ value: p, label: t(`priority.${p}`) }))} />
      <TextField label={t("tasks.weight")} type="number" min="0.01" step="0.01" value={f.weight} onChange={set("weight")} hint={t("tasks.weight_hint")} />
      <TextField label={t("tasks.trade")} value={f.trade} onChange={set("trade")} />
      <TextField label={t("tasks.planned_start")} type="date" value={f.planned_start} onChange={set("planned_start")} />
      <TextField label={t("tasks.planned_due")} type="date" value={f.planned_due} onChange={set("planned_due")} />
      <TextField label={t("tasks.planned_workers")} type="number" min="0" value={f.planned_workers} onChange={set("planned_workers")} />
      {task ? <>
        <TextField label={t("tasks.revised_due")} type="date" value={f.revised_due} onChange={set("revised_due")} />
        <TextField label={t("tasks.revision_reason")} value={f.revision_reason} required={Boolean(f.revised_due && f.revised_due !== task.revised_due)}
          onChange={set("revision_reason")} error={fieldErrors.revision_reason} />
      </> : null}
      <TextArea className="sm:col-span-2" label={t("common.description")} value={f.description} onChange={set("description")} />
      <Check label={t("tasks.evidence_required")} checked={Boolean(f.evidence_required)} onChange={set("evidence_required")} />
      {tasks.filter((x) => x.id !== task?.id).length ? (
        <fieldset className="sm:col-span-2">
          <legend className="field-label">{t("tasks.predecessors")}</legend>
          <div className="grid max-h-40 gap-0.5 overflow-auto rounded-lg border border-line p-2 sm:grid-cols-2">
            {tasks.filter((x) => x.id !== task?.id).map((x) => (
              <Check key={x.id} label={x.title} checked={preds.includes(x.id)}
                onChange={(e) => setPreds(e.target.checked ? [...preds, x.id] : preds.filter((p) => p !== x.id))} />
            ))}
          </div>
          {fieldErrors.predecessor_ids ? <p className="text-[11px] text-bad">{fieldErrors.predecessor_ids}</p> : null}
        </fieldset>
      ) : null}
      <Button type="submit" busy={busy} className="sm:col-span-2">{task ? t("common.save") : t("common.create")}</Button>
    </form>
  );
}

function RoomsStages({ project, rooms, stages, reload }: { project: TabProps["project"]; rooms: Room[]; stages: Stage[]; reload: () => void }) {
  const { t } = useI18n();
  const { can } = useSession();
  const manage = can("tasks.manage", project.id) || can("projects.manage", project.id);
  const { run, busy } = useAction();
  const [room, setRoom, setRoomF] = useForm({ name: "", floor: "", room_type: "living" });
  const [stage, setStage, setStageF] = useForm({ name: "", weight: "1", milestone_review: false });
  const templates = useLoad((s) => (manage ? api.get<Template[]>("/project-templates", s) : Promise.resolve([])), [manage]);
  const [tpl, setTpl] = useState("");
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <Panel title={t("planning.rooms")}>
        {rooms.length === 0 ? <Empty>{t("planning.no_rooms")}</Empty> : rooms.map((r) => (
          <Line key={r.id} title={r.name} hint={[t(`room_type.${r.room_type}`), r.floor].filter(Boolean).join(" · ")} />
        ))}
        {manage ? (
          <form className="mt-3 grid gap-2 sm:grid-cols-[1fr_120px_140px_auto] sm:items-end" onSubmit={async (e) => {
            e.preventDefault();
            if (await run(() => api.post(`/projects/${project.id}/rooms`, { ...clean(room), sort: rooms.length }), t("common.saved"))) {
              setRoomF({ name: "", floor: "", room_type: "living" }); reload();
            }
          }}>
            <TextField label={t("planning.room_name")} required value={room.name} onChange={setRoom("name")} />
            <TextField label={t("planning.floor")} value={room.floor} onChange={setRoom("floor")} />
            <SelectField label={t("planning.room_type")} value={room.room_type} onChange={setRoom("room_type")}
              options={ROOM_TYPES.map((r) => ({ value: r, label: t(`room_type.${r}`) }))} />
            <Button type="submit" busy={busy}>{t("common.add")}</Button>
          </form>
        ) : null}
      </Panel>
      <Panel title={t("planning.stages")}>
        {stages.length === 0 ? <Empty>{t("projects.no_stages")}</Empty> : stages.map((s) => (
          <Line key={s.id} title={s.name} hint={`${t("tasks.weight")}: ${s.weight}${s.milestone_review ? ` · ${t("planning.milestone_review")}` : ""}`}
            right={s.milestone_review && s.milestone_status === "open" && can("milestones.verify", project.id) ? (
              <ActionButton path={`/stages/${s.id}/milestone-review`} label={t("planning.mark_milestone_reviewed")} onDone={reload} />
            ) : s.milestone_status !== "open" ? <StatusTag status={s.milestone_status} /> : null} />
        ))}
        {manage ? (
          <>
            <form className="mt-3 grid gap-2 sm:grid-cols-[1fr_90px_auto] sm:items-end" onSubmit={async (e) => {
              e.preventDefault();
              if (await run(() => api.post(`/projects/${project.id}/stages`, { ...stage, sort: stages.length }), t("common.saved"))) {
                setStageF({ name: "", weight: "1", milestone_review: false }); reload();
              }
            }}>
              <TextField label={t("planning.stage_name")} required value={stage.name} onChange={setStage("name")} />
              <TextField label={t("tasks.weight")} type="number" min="0.01" step="0.01" required value={stage.weight} onChange={setStage("weight")} />
              <Button type="submit" busy={busy}>{t("common.add")}</Button>
              <Check label={t("planning.milestone_review")} checked={Boolean(stage.milestone_review)} onChange={setStage("milestone_review")} />
            </form>
            {stages.length === 0 && (templates.data ?? []).length ? (
              <form className="mt-3 grid gap-2 border-t border-line pt-3 sm:grid-cols-[1fr_auto] sm:items-end" onSubmit={async (e) => {
                e.preventDefault();
                if (await run(() => api.post(`/projects/${project.id}/apply-template`, { template_id: tpl }), t("planning.template_applied"))) reload();
              }}>
                <SelectField label={t("planning.apply_template")} required value={tpl} onChange={(e) => setTpl(e.target.value)} placeholder={t("common.choose")}
                  options={(templates.data ?? []).filter((x) => x.active).map((x) => ({ value: x.id, label: x.name }))} />
                <Button type="submit" busy={busy}>{t("common.apply")}</Button>
              </form>
            ) : null}
          </>
        ) : null}
      </Panel>
    </div>
  );
}

type TaskRow = Task & { stage_name?: string; project_code?: string; project_title?: string };

export function TaskTable({ tasks, onEdit }: { tasks: TaskRow[]; onEdit?: (x: Task) => void }) {
  const { t, locale } = useI18n();
  const { can } = useSession();
  return (
    <Table label={t("planning.tasks")} head={[t("tasks.task"), t("common.assignee"), t("common.due_date"), t("common.status"), ""]}>
      {tasks.map((x) => (
        <Row key={x.id} item={x.id} title={<Link className="hover:underline" href={`/tasks/${x.id}`}>{x.title}</Link>}
          hint={<>{[x.project_title, x.stage_name].filter(Boolean).join(" · ")}{["high", "urgent"].includes(x.priority) ? <span className="tag-warn ml-1">{t(`priority.${x.priority}`)}</span> : null}
            {x.blocker_note ? <span className="block text-bad">{x.blocker_note}</span> : null}</>}>
          <td>{x.assignee_name ?? t("common.unassigned")}</td>
          <td className={`whitespace-nowrap ${x.overdue ? "text-bad" : ""}`}>{x.effective_due ? fmtDate(x.effective_due, locale) : "—"}{x.overdue ? ` · ${t("tasks.overdue")}` : ""}</td>
          <td><StatusTag status={x.status} /></td>
          <td><div className={ACTIONS_ROW}>
            {x.status === "submitted" && can("tasks.verify", x.project_id) ? <Link className="btn-primary min-h-8 px-2.5 text-xs" href={`/tasks/${x.id}`}>{t("tasks.review")}</Link>
              : <Link className="btn-secondary min-h-8 px-2.5 text-xs" aria-label={`${t("portal.open")}: ${x.title}`} href={`/tasks/${x.id}`}>{t("portal.open")}</Link>}
            {onEdit ? <Button variant="ghost" className="min-h-8 px-2 text-xs" onClick={() => onEdit(x)}>{t("common.edit")}</Button> : null}
          </div></td>
        </Row>
      ))}
    </Table>
  );
}

export function PlanningTab({ project }: TabProps) {
  const { t } = useI18n();
  const { can } = useSession();
  const [status, setStatus] = useState("");
  const [editing, setEditing] = useState<Task | "new" | null>(null);
  const rooms = useLoad((s) => api.get<Room[]>(`/projects/${project.id}/rooms`, s), [project.id]);
  const stages = useLoad((s) => api.get<Stage[]>(`/projects/${project.id}/stages`, s), [project.id]);
  const tasks = useLoad((s) => api.get<Task[]>(`/projects/${project.id}/tasks${status ? `?status=${status}` : ""}`, s), [project.id, status]);
  const reloadAll = () => { rooms.reload(); stages.reload(); tasks.reload(); };
  const manage = can("tasks.manage", project.id);
  const err = rooms.error || stages.error || tasks.error;
  if (err) return <ErrorNote error={err} onRetry={reloadAll} />;
  if (!rooms.data || !stages.data || !tasks.data) return <Loading />;
  const byStage = stages.data.map((s) => ({ stage: s, tasks: tasks.data!.filter((x) => x.stage_id === s.id) }));
  return (
    <div className="grid gap-4">
      <Panel title={t("planning.tasks")} icon={ListChecks} sub={t("planning.intro")} actions={<>
        <SelectField label={t("common.status")} className="w-44" value={status} onChange={(e) => setStatus(e.target.value)} placeholder={t("common.all")}
          options={["assigned", "in_progress", "blocked", "submitted", "rework", "verified"].map((s) => ({ value: s, label: t(`status.${s}`) }))} />
        {manage && stages.data.length ? <Button className="self-end" onClick={() => setEditing("new")}>{t("tasks.new")}</Button> : null}
      </>}>
        {tasks.data.length === 0 ? <Empty>{t("tasks.none")}</Empty> :
          <TaskTable tasks={byStage.flatMap((g) => g.tasks.map((x) => ({ ...x, stage_name: g.stage.name })))} onEdit={manage ? setEditing : undefined} />}
      </Panel>
      <RoomsStages project={project} rooms={rooms.data} stages={stages.data} reload={reloadAll} />
      <Modal open={editing !== null} onClose={() => setEditing(null)} title={editing === "new" ? t("tasks.new") : t("tasks.edit")} wide>
        {editing !== null ? <TaskForm project={project} stages={stages.data} rooms={rooms.data} tasks={tasks.data}
          task={editing === "new" ? undefined : editing} onDone={() => { setEditing(null); tasks.reload(); }} /> : null}
      </Modal>
    </div>
  );
}
