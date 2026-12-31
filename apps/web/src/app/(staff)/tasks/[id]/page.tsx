"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useState, type FormEvent } from "react";

import { ActionButton, ACTIONS_ROW, MediaThumbs, MediaUploader, type Media } from "@/components/project/common";
import type { Task } from "@/components/project/planning";
import { useToast } from "@/components/toast";
import { ViewButton } from "@/components/review-sheet";
import { Button, Empty, ErrorNote, Line, Loading, PageHead, Panel, SelectField, StatusTag, TextArea, useLoad } from "@/components/ui";
import { api, newIdempotencyKey } from "@/lib/api";
import { fmtDate, fmtDateTime } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import { sendOrQueue } from "@/lib/offline";
import { useSession } from "@/lib/session";

type Update = {
  id: string; status: string; note: string | null; media_ids: string[]; submitted_by: string; on_behalf_of: string | null;
  decision: string; review_reason: string | null; created_at: string;
};
type Event = { id: string; from_status: string | null; to_status: string | null; reason: string | null; created_at: string };
type Detail = Task & { updates: Update[]; events: Event[] };

const NEXT: Record<string, string[]> = {
  assigned: ["in_progress", "blocked", "submitted"], in_progress: ["in_progress", "blocked", "submitted"],
  blocked: ["in_progress"], rework: ["in_progress", "submitted", "blocked"],
};

function SubmitUpdate({ task, onDone }: { task: Detail; onDone: () => void }) {
  const { t } = useI18n();
  const toast = useToast();
  const { me, can } = useSession();
  const [status, setStatus] = useState(NEXT[task.status]?.[0] ?? "");
  const [note, setNote] = useState("");
  const [media, setMedia] = useState<Media[]>([]);
  const [busy, setBusy] = useState(false);
  const mine = task.assignee_id === me?.id;
  const onBehalf = !mine && can("tasks.verify", task.project_id) && task.assignee_id;
  if (!NEXT[task.status] || (!mine && !onBehalf)) return null;
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    try {
      const r = await sendOrQueue({
        path: `/tasks/${task.id}/updates`, method: "POST", idempotencyKey: newIdempotencyKey(), label: task.title,
        body: { status, note: note || null, media_ids: media.map((m) => m.id), on_behalf_of: onBehalf ? task.assignee_id : null },
      });
      if (r.queued) toast.info(t("offline.queued"));
      else toast.success(t("tasks.update_sent"));
      setNote(""); setMedia([]); onDone();
    } catch (err) {
      toast.error(err);
    } finally {
      setBusy(false);
    }
  };
  return (
    <Panel title={onBehalf ? t("tasks.update_on_behalf") : t("tasks.post_update")}>
      <form onSubmit={submit} className="grid gap-3">
        <SelectField label={t("common.status")} value={status} onChange={(e) => setStatus(e.target.value)}
          options={NEXT[task.status].map((s) => ({ value: s, label: t(`status.${s}`) }))} />
        <TextArea label={status === "blocked" ? t("tasks.blocker") : t("common.note")} required={status === "blocked"} value={note}
          onChange={(e) => setNote(e.target.value)} />
        <div>
          <MediaUploader projectId={task.project_id} kind="photo" accept="image/*" capture label={t("tasks.add_photo")}
            extra={{ task_id: task.id, stage_id: task.stage_id }} onUploaded={(m) => setMedia([...media, ...m])} />
          {media.length ? <p className="muted mt-1">{t("tasks.photos_attached", { n: media.length })}</p> : null}
          {status === "submitted" && task.evidence_required ? <p className="muted mt-1">{t("tasks.evidence_needed")}</p> : null}
        </div>
        <Button type="submit" busy={busy} disabled={status === "submitted" && task.evidence_required && !media.length}>{t("common.submit")}</Button>
      </form>
    </Panel>
  );
}

export default function TaskDetail() {
  const { id } = useParams<{ id: string }>();
  const { t, locale } = useI18n();
  const { can } = useSession();
  const res = useLoad((s) => api.get<Detail>(`/tasks/${id}`, s), [id]);
  if (res.error) return <ErrorNote error={res.error} onRetry={res.reload} />;
  if (!res.data) return <Loading />;
  const task = res.data;
  const verify = can("tasks.verify", task.project_id);
  return (
    <>
      <PageHead title={task.title} subtitle={<Link className="underline" href={`/projects/${task.project_id}?tab=planning`}>{t("tasks.back_to_project")}</Link>}
        actions={<StatusTag status={task.status} />} />
      <div className="grid gap-4 lg:grid-cols-[1fr_1fr]">
        <Panel title={t("tasks.details")}>
          <Line title={t("tasks.assignee")} right={task.assignee_name ?? t("common.unassigned")} />
          <Line title={t("tasks.priority")} right={t(`priority.${task.priority}`)} />
          <Line title={t("tasks.due")} right={<>{fmtDate(task.effective_due, locale)}{task.overdue ? <span className="tag-bad ml-1">{t("tasks.overdue")}</span> : null}</>} />
          {task.revision_reason ? <Line title={t("tasks.revision_reason")} right={task.revision_reason} /> : null}
          {task.blocker_note ? <p className="notice mt-2">{task.blocker_note}</p> : null}
          {task.description ? <p className="mt-2 whitespace-pre-wrap">{task.description}</p> : null}
          {task.status === "verified" && can("tasks.manage", task.project_id) ? (
            <div className="mt-3"><ActionButton path={`/tasks/${task.id}/reopen`} label={t("tasks.reopen")} reason={t("common.reason")} onDone={res.reload} /></div>
          ) : null}
        </Panel>
        <SubmitUpdate task={task} onDone={res.reload} />
      </div>
      <Panel title={t("tasks.history")}>
        {task.updates.length === 0 ? <Empty>{t("tasks.no_updates")}</Empty> : task.updates.map((u) => (
          <Line key={u.id} title={<>{t(`status.${u.status}`)} · {fmtDateTime(u.created_at, locale)}</>}
            hint={<>{u.note}{u.review_reason ? <span className="block text-bad">{u.review_reason}</span> : null}<MediaThumbs ids={u.media_ids} /></>}
            right={<div className={ACTIONS_ROW}>
              <StatusTag status={u.decision} />
              <ViewButton of={{ kind: "work_update", id: u.id }} />
              {u.decision === "pending" && task.status === "submitted" && verify ? <>
                <ActionButton path={`/work-updates/${u.id}/verify`} check={{ kind: "work_update", id: u.id }} label={t("common.verify")} variant="primary" onDone={res.reload} />
                <ActionButton path={`/work-updates/${u.id}/return`} label={t("common.return")} reason={t("tasks.return_reason")} onDone={res.reload} />
              </> : null}
            </div>} />
        ))}
        {task.events.length ? <details className="mt-3"><summary className="muted cursor-pointer">{t("tasks.events")}</summary>
          {task.events.map((ev) => <Line key={ev.id} title={`${ev.from_status ? t(`status.${ev.from_status}`) : "—"} → ${ev.to_status ? t(`status.${ev.to_status}`) : "—"}`}
            hint={ev.reason} right={fmtDateTime(ev.created_at, locale)} />)}
        </details> : null}
      </Panel>
    </>
  );
}
