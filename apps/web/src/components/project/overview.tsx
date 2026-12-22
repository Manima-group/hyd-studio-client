"use client";

import { useState, type FormEvent } from "react";

import { ActionButton, Grid, clean, useForm, type TabProps } from "@/components/project/common";
import { SiteLocation } from "@/components/site-location";
import { TodoPanel } from "@/components/todo-panel";
import {
  Button, Empty, ErrorNote, Line, Loading, Metric, Modal, Panel, Progress, SelectField, StatusTag, TextArea, TextField, useAction, useLoad,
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
    const r = await run(() => api.patch(`/projects/${project.id}`, { ...clean(f), row_version: project.row_version }), t("common.saved"));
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
            right={manage ? <ActionButton path={`/projects/${project.id}/members/${m.user_id}/remove`} label={t("common.remove")}
              variant="ghost" onDone={list.reload} /> : null} />
        ))}
      {manage ? (
        <form className="mt-3 grid gap-2 sm:grid-cols-[1fr_1fr_auto] sm:items-end" onSubmit={async (e) => {
          e.preventDefault();
          if (await run(() => api.post(`/projects/${project.id}/members`, clean(f)), t("common.saved"))) {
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
  return (
    <div className="grid gap-4">
      <TodoPanel projectId={project.id} />
      <Grid cols={4}>
        <Metric label={t("projects.verified_progress")} value={pr ? `${Number(pr.verified_progress).toFixed(0)}%` : "…"}
          hint={t("projects.internal_only")} />
        <Metric label={t("projects.published_progress")} value={`${Number(project.published_progress).toFixed(0)}%`}
          hint={project.published_progress_at ? fmtDateTime(project.published_progress_at, locale) : t("projects.not_published")} />
        <Metric label={t("projects.target_handover")} value={fmtDate(project.revised_handover ?? project.target_handover, locale)}
          hint={project.revised_handover ? t("projects.revised") : undefined} />
        <Metric label={t("projects.manager")} value={project.manager_name ?? "—"} hint={project.manager_contact_phone ?? undefined} />
      </Grid>

      <div className="grid gap-4 lg:grid-cols-2">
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

        <Panel title={t("projects.progress")} actions={canAny(["updates.publish", "projects.manage"], project.id) && pr &&
          pr.verified_progress !== project.published_progress ? (
            <ActionButton path={`/projects/${project.id}/progress/publish`} label={t("projects.publish_progress", { pct: Number(pr.verified_progress).toFixed(0) })}
              variant="primary" onDone={() => { reload(); progress.reload(); }} />) : null}>
          {progress.error ? <ErrorNote error={progress.error} /> : !pr ? <Loading /> : pr.stages.length === 0 ? <Empty>{t("projects.no_stages")}</Empty> :
            pr.stages.map((s) => (
              <Line key={s.stage_id} title={s.name}
                hint={<>{t("projects.tasks_verified", { done: s.verified_tasks, total: s.tasks })}<Progress value={s.completion} label={s.name} /></>}
                right={<>{Number(s.completion).toFixed(0)}%{s.milestone_status !== "open" ? <div><StatusTag status={s.milestone_status} /></div> : null}</>} />
            ))}
        </Panel>
      </div>

      {showFinance ? (
        <Panel title={t("finance.summary")}>
          {finance.error ? <ErrorNote error={finance.error} /> : !finance.data ? <Loading /> : (
            <Grid cols={4}>
              {(["contract_value", "invoiced", "verified_collections", "outstanding_invoiced", "pending_verification", "overdue",
                "budget", "approved_expenses", "committed_po", "vendor_outstanding", "projected_final_cost", "projected_margin"] as const).map((k) => (
                <div key={k} className="rounded-lg border border-line p-3">
                  <span className="muted">{t(`finance.${k}`)}</span>
                  <strong className="block text-base">{inr(finance.data![k] as string)}</strong>
                </div>
              ))}
              {finance.data.overrun ? <p className="notice sm:col-span-2">{t("finance.overrun_warning")}</p> : null}
            </Grid>
          )}
        </Panel>
      ) : null}

      <Members project={project} reload={reload} />

      <Modal open={editing} onClose={() => setEditing(false)} title={t("projects.edit")} wide>
        <EditProject project={project} reload={reload} onDone={() => { setEditing(false); reload(); }} />
      </Modal>
    </div>
  );
}
