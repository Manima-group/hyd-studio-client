"use client";

import { useState, type FormEvent } from "react";

import { ActionButton, clean, useForm, type TabProps } from "@/components/project/common";
import { SiteLocation } from "@/components/site-location";
import { TodoPanel } from "@/components/todo-panel";
import {
  Button, Empty, ErrorNote, Line, Loading, Metric, Metrics, Modal, Panel, Progress, SelectField, StatusTag, TextArea, TextField, useAction, useLoad,
} from "@/components/ui";
import { api } from "@/lib/api";
import { fmtDate, fmtDateTime, inr } from "@/lib/format";
import { useUsers } from "@/lib/hooks";
import { useI18n } from "@/lib/i18n";
import { useSession } from "@/lib/session";

export const PROJECT_NEXT: Record<string, string[]> = {
  planned: ["mobilizing", "on_hold", "cancelled"],
  mobilizing: ["active", "on_hold", "cancelled"],
  active: ["on_hold", "quality_inspection", "cancelled"],
  on_hold: ["mobilizing", "active", "cancelled"],
  quality_inspection: ["active", "handover_ready"],
  handover_ready: ["quality_inspection"],
  handed_over: ["archived"],
  cancelled: ["archived"],
  archived: [],
};

type ProgressOut = {
  verified_progress: string; published_progress: string; published_at: string | null;
  stages: { stage_id: string; name: string; weight: string; tasks: number; verified_tasks: number; completion: string; milestone_status: string }[];
};
type Member = { id: string; user_id: string; display_name: string; trade: string | null; phone: string | null; responsibility: string | null };
type Finance = Record<string, string | boolean>;

function EditProject({ project, onDone }: TabProps & { onDone: () => void }) {
  const { t } = useI18n();
  const users = useUsers();
  const { run, busy, fieldErrors } = useAction();
  const [f, set] = useForm({
    title: project.title, manager_user_id: project.manager_user_id ?? "",
    start_date: project.start_date ?? "", target_handover: project.target_handover ?? "",
    manager_contact_phone: project.manager_contact_phone ?? "", notes: project.notes ?? "",
  });
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    const r = await run(() => api.patch(`/projects/${project.id}`, { ...clean(f), row_version: project.row_version }), t("saved.project"));
    if (r) onDone();
  };
  return (
    <form onSubmit={submit} className="grid gap-3 sm:grid-cols-2">
      <TextField className="sm:col-span-2" label={t("projects.title_field")} required value={f.title} onChange={set("title")} error={fieldErrors.title} />
      <SelectField label={t("projects.manager")} value={f.manager_user_id} onChange={set("manager_user_id")} placeholder={t("common.choose")}
        options={users.map((u) => ({ value: u.id, label: u.display_name }))} />
      <TextField label={t("projects.manager_phone")} type="tel" value={f.manager_contact_phone} onChange={set("manager_contact_phone")} />
      <TextField label={t("projects.start_date")} type="date" value={f.start_date} onChange={set("start_date")} />
      <TextField label={t("projects.target_handover")} type="date" value={f.target_handover} onChange={set("target_handover")} />
      <TextArea className="sm:col-span-2" label={t("common.notes")} value={f.notes} onChange={set("notes")} />
      <Button type="submit" busy={busy} className="sm:col-span-2">{t("common.save")}</Button>
    </form>
  );
}

function Transition({ project, reload }: TabProps) {
  const { t } = useI18n();
  const { run, busy } = useAction();
  const [to, setTo] = useState("");
  const [reason, setReason] = useState("");
  const targets = PROJECT_NEXT[project.status] ?? [];
  if (!targets.length) return null;
  const needsReason = ["on_hold", "cancelled"].includes(to);
  return (
    <form className="grid gap-2 sm:grid-cols-[200px_1fr_auto] sm:items-end" onSubmit={async (e) => {
      e.preventDefault();
      if (await run(() => api.post(`/projects/${project.id}/transitions`, { to, reason: reason || null }), t("projects.status_changed"))) {
        setTo(""); setReason(""); reload();
      }
    }}>
      <SelectField label={t("projects.move_to")} value={to} required onChange={(e) => setTo(e.target.value)} placeholder={t("common.choose")}
        options={targets.map((s) => ({ value: s, label: t(`status.${s}`) }))} />
      <TextField label={t("common.reason")} value={reason} required={needsReason} onChange={(e) => setReason(e.target.value)} />
      <Button type="submit" busy={busy} disabled={!to}>{t("common.apply")}</Button>
    </form>
  );
}

function Members({ project }: TabProps) {
  const { t } = useI18n();
  const { can } = useSession();
  const users = useUsers();
  const { run, busy } = useAction();
  const list = useLoad((s) => api.get<Member[]>(`/projects/${project.id}/members`, s), [project.id]);
  const [f, set, setF] = useForm({ user_id: "", responsibility: "" });
  const manage = can("projects.manage", project.id);
  return (
    <Panel title={t("projects.team")}>
      {list.error ? <ErrorNote error={list.error} /> : !list.data ? <Loading /> : list.data.length === 0 ? <Empty>{t("projects.no_team")}</Empty> :
        list.data.map((m) => (
          <Line key={m.id} title={m.display_name} hint={[m.responsibility, m.trade, m.phone].filter(Boolean).join(" · ")}
            right={manage ? <ActionButton path={`/projects/${project.id}/members/${m.user_id}/remove`} label={t("common.remove")} confirm={t("projects.member_remove_confirm")}
              variant="ghost" onDone={list.reload} /> : null} />
        ))}
      {manage ? (
        <form className="mt-3 grid gap-2 sm:grid-cols-[1fr_1fr_auto] sm:items-end" onSubmit={async (e) => {
          e.preventDefault();
          if (await run(() => api.post(`/projects/${project.id}/members`, clean(f)), t("saved.member"))) {
            setF({ user_id: "", responsibility: "" }); list.reload();
          }
        }}>
          <SelectField label={t("projects.add_member")} required value={f.user_id} onChange={set("user_id")} placeholder={t("common.choose")}
            options={users.map((u) => ({ value: u.id, label: u.display_name }))} />
          <TextField label={t("projects.responsibility")} value={f.responsibility} onChange={set("responsibility")} />
          <Button type="submit" busy={busy}>{t("common.add")}</Button>
        </form>
      ) : null}
    </Panel>
  );
}

export function OverviewTab({ project, reload }: TabProps) {
  const { t, locale } = useI18n();
  const { can, canAny } = useSession();
  const [editing, setEditing] = useState(false);
  const progress = useLoad((s) => api.get<ProgressOut>(`/projects/${project.id}/progress`, s), [project.id]);
  const showFinance = can("finance.view", project.id);
  const finance = useLoad((s) => (showFinance ? api.get<Finance>(`/projects/${project.id}/finance-summary`, s) : Promise.resolve(null)),
    [project.id, showFinance]);
  const pr = progress.data;
  const f = finance.data;
  return (
    <div className="grid gap-[18px]">
      <TodoPanel projectId={project.id} />
      <Metrics>
        <Metric label={t("projects.progress")} value={pr ? `${Number(pr.verified_progress).toFixed(0)}%` : "…"}
          hint={pr ? t("projects.stages_done", { done: pr.stages.filter((x) => Number(x.completion) >= 100).length, total: pr.stages.length }) : undefined} />
        <Metric label={t("projects.start_date")} value={fmtDate(project.start_date, locale)} hint={project.manager_name ? `${t("projects.manager")}: ${project.manager_name}` : undefined} />
        <Metric label={t("portal.expected_handover")} value={fmtDate(project.revised_handover ?? project.target_handover, locale)}
          hint={project.revised_handover ? t("projects.revised") : undefined} />
        {showFinance ? <Metric strong label={t("finance.contract_value")} value={Number(project.contract_value) ? inr(project.contract_value) : "—"}
          hint={f ? t("projects.received_of", { received: inr(f.verified_collections as string), invoiced: inr(f.invoiced as string) }) : undefined} />
          : <Metric label={t("projects.open_tasks")} value={pr ? pr.stages.reduce((n, x) => n + x.tasks - x.verified_tasks, 0) : "…"} />}
      </Metrics>

      <Panel title={t("portal.stages")} actions={canAny(["updates.publish", "projects.manage"], project.id) && pr &&
        pr.verified_progress !== project.published_progress ? (
          <ActionButton path={`/projects/${project.id}/progress/publish`} label={t("projects.publish_progress", { pct: Number(pr.verified_progress).toFixed(0) })}
            variant="primary" onDone={() => { reload(); progress.reload(); }} />) : null}>
        {progress.error ? <ErrorNote error={progress.error} /> : !pr ? <Loading /> : pr.stages.length === 0 ? <Empty>{t("projects.no_stages")}</Empty> : (
          <ul className="grid gap-2.5">{pr.stages.map((s) => (
            <li key={s.stage_id} className="grid grid-cols-[1fr_auto] items-center gap-x-2.5 text-[13px] sm:grid-cols-[minmax(120px,190px)_1fr_46px_130px]">
              <span className="min-w-0 break-words">{s.name}</span>
              <div className="order-last col-span-2 sm:order-none sm:col-span-1"><Progress value={s.completion} label={s.name} /></div>
              <b className="text-right tabular-nums">{Number(s.completion).toFixed(0)}%</b>
              <span className="muted max-sm:hidden">{s.milestone_status !== "open" ? <StatusTag status={s.milestone_status} /> : t("projects.tasks_verified", { done: s.verified_tasks, total: s.tasks })}</span>
            </li>
          ))}</ul>
        )}
        <p className="muted mt-3">{t("projects.published_progress")}: {Number(project.published_progress).toFixed(0)}% · {project.published_progress_at ? fmtDateTime(project.published_progress_at, locale) : t("projects.not_published")}</p>
      </Panel>

      <div className="grid items-start gap-3.5 lg:grid-cols-2">
        <Panel title={t("projects.details")} actions={can("projects.manage", project.id) ? (
          <Button variant="secondary" className="min-h-8 px-2.5 text-xs" onClick={() => setEditing(true)}>{t("common.edit")}</Button>) : null}>
          <Line title={t("clients.client")} right={project.client_name} />
          <Line title={t("projects.start_date")} right={fmtDate(project.start_date, locale)} />
          <Line title={t("common.status")} right={<StatusTag status={project.status} />} />
          {project.notes ? <p className="muted mt-2 whitespace-pre-wrap">{project.notes}</p> : null}
          {can("projects.manage", project.id) ? <div className="mt-3"><Transition project={project} reload={reload} /></div> : null}
        </Panel>

        <Panel title={t("site.title")}>
          <SiteLocation site={project} path={`/projects/${project.id}`} canEdit={can("projects.manage", project.id)} onSaved={reload} />
        </Panel>

      </div>

      <Members project={project} reload={reload} />

      <Modal open={editing} onClose={() => setEditing(false)} title={t("projects.edit")} wide>
        <EditProject project={project} reload={reload} onDone={() => { setEditing(false); reload(); }} />
      </Modal>
    </div>
  );
}
