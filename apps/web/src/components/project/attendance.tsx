"use client";

import { useState } from "react";

import { ACTIONS_ROW, DataTable, clean, useForm, type TabProps } from "@/components/project/common";
import { ReviewSheet, ViewButton } from "@/components/review-sheet";
import {
  Button, Check, Empty, ErrorNote, Line, Loading, Modal, Panel, SelectField, StatusTag, TextArea, TextField, useAction, useLoad,
} from "@/components/ui";
import { api } from "@/lib/api";
import { fmtDateTime, todayISO } from "@/lib/format";
import { readLocation } from "@/lib/geo";
import { useI18n } from "@/lib/i18n";
import { useSession } from "@/lib/session";

type Fence = {
  id: string; label: string; latitude: number; longitude: number; radius_m: number; max_accuracy_m: number; max_age_seconds: number;
  window_start: string | null; window_end: string | null; active_from: string | null; active_to: string | null; active: boolean; row_version: number;
};
type Session = { id: string; user_id: string; user_name: string; started_at: string; ended_at: string | null; status: string; review_status: string;
  adjusted_start: string | null; adjusted_end: string | null };
export type AttException = {
  id: string; user_name: string; kind: string; reasons: string[]; note: string | null; status: string; created_at: string; requested_start: string | null;
  requested_end: string | null; review_note: string | null; evidence_media_id: string | null; project_id: string;
  event: { latitude: number | null; longitude: number | null; accuracy_m: number | null; distance_m: number | null; captured_at: string | null; offline: boolean } | null;
};

function FenceForm({ project, fence, onDone }: { project: TabProps["project"]; fence?: Fence; onDone: () => void }) {
  const { t } = useI18n();
  const { run, busy, fieldErrors } = useAction();
  const [f, set, setF] = useForm({
    label: fence?.label ?? t("attendance.site_default"), latitude: fence ? String(fence.latitude) : "", longitude: fence ? String(fence.longitude) : "",
    radius_m: String(fence?.radius_m ?? 100), max_accuracy_m: String(fence?.max_accuracy_m ?? 50), max_age_seconds: String(fence?.max_age_seconds ?? 120),
    window_start: fence?.window_start ?? "", window_end: fence?.window_end ?? "", active_from: fence?.active_from ?? "", active_to: fence?.active_to ?? "",
    active: fence?.active ?? true,
  });
  const [locating, setLocating] = useState(false);
  return (
    <form className="grid gap-3 sm:grid-cols-3" onSubmit={async (e) => {
      e.preventDefault();
      const body = { ...clean(f), latitude: Number(f.latitude), longitude: Number(f.longitude), radius_m: Number(f.radius_m),
        max_accuracy_m: Number(f.max_accuracy_m), max_age_seconds: Number(f.max_age_seconds), active: Boolean(f.active) };
      const r = fence ? await run(() => api.put(`/geofences/${fence.id}`, body), t("saved.boundary"))
        : await run(() => api.post(`/projects/${project.id}/geofences`, body), t("saved.boundary"));
      if (r) onDone();
    }}>
      <TextField className="sm:col-span-3" label={t("attendance.fence_label")} required value={f.label as string} onChange={set("label")} />
      <TextField label={t("attendance.latitude")} type="number" step="any" required value={f.latitude as string} onChange={set("latitude")} error={fieldErrors.latitude} />
      <TextField label={t("attendance.longitude")} type="number" step="any" required value={f.longitude as string} onChange={set("longitude")} error={fieldErrors.longitude} />
      <Button variant="secondary" className="self-end" busy={locating} onClick={async () => {
        setLocating(true);
        const r = await readLocation();
        setLocating(false);
        if (r.latitude !== null) setF({ ...f, latitude: r.latitude.toFixed(6), longitude: (r.longitude as number).toFixed(6) });
      }}>{t("attendance.use_my_location")}</Button>
      <TextField label={t("attendance.radius")} type="number" min="1" max="5000" required value={f.radius_m as string} onChange={set("radius_m")} />
      <TextField label={t("attendance.max_accuracy")} type="number" min="1" max="1000" required value={f.max_accuracy_m as string} onChange={set("max_accuracy_m")} />
      <TextField label={t("attendance.max_age")} type="number" min="1" max="3600" required value={f.max_age_seconds as string} onChange={set("max_age_seconds")} />
      <TextField label={t("attendance.window_start")} type="time" value={f.window_start as string} onChange={set("window_start")} />
      <TextField label={t("attendance.window_end")} type="time" value={f.window_end as string} onChange={set("window_end")} />
      <Check label={t("common.active")} checked={Boolean(f.active)} onChange={set("active")} />
      <TextField label={t("attendance.active_from")} type="date" value={f.active_from as string} onChange={set("active_from")} />
      <TextField label={t("attendance.active_to")} type="date" value={f.active_to as string} onChange={set("active_to")} />
      <p className="muted sm:col-span-3">{t("attendance.fence_hint")}</p>
      <Button type="submit" busy={busy} className="sm:col-span-3">{t("common.save")}</Button>
    </form>
  );
}

export function ExceptionReview({ ex, onDone }: { ex: AttException; onDone: () => void }) {
  const { t } = useI18n();
  const { run, busy } = useAction();
  const [f, set] = useForm({ decision: "approved", note: "", adjusted_start: ex.requested_start?.slice(0, 16) ?? "", adjusted_end: ex.requested_end?.slice(0, 16) ?? "" });
  return (
    <div className="grid gap-4">
    <ReviewSheet of={{ kind: "attendance_exception", id: ex.id }} />
    <form className="grid gap-3 border-t border-line pt-4 sm:grid-cols-2" onSubmit={async (e) => {
      e.preventDefault();
      const body = { decision: f.decision, note: f.note, adjusted_start: f.adjusted_start ? new Date(f.adjusted_start as string).toISOString() : null,
        adjusted_end: f.adjusted_end ? new Date(f.adjusted_end as string).toISOString() : null };
      if (await run(() => api.post(`/attendance-exceptions/${ex.id}/review`, body), t("saved.attendance_review"))) onDone();
    }}>
      <SelectField label={t("common.decision")} value={f.decision as string} onChange={set("decision")}
        options={[{ value: "approved", label: t("common.approve") }, { value: "rejected", label: t("common.reject") }]} />
      <span />
      <TextField label={t("attendance.adjusted_start")} type="datetime-local" value={f.adjusted_start as string} onChange={set("adjusted_start")} />
      <TextField label={t("attendance.adjusted_end")} type="datetime-local" value={f.adjusted_end as string} onChange={set("adjusted_end")} />
      <TextArea className="sm:col-span-2" label={t("common.note")} required value={f.note as string} onChange={set("note")} />
      <Button type="submit" busy={busy} className="sm:col-span-2">{t("common.save")}</Button>
    </form>
    </div>
  );
}

export function ExceptionLine({ ex, onReview }: { ex: AttException; onReview?: () => void }) {
  const { t, locale } = useI18n();
  return (
    <Line item={ex.id} title={<>{ex.user_name} · {fmtDateTime(ex.created_at, locale)}</>}
      hint={<>
        {ex.reasons?.map((r) => t(`geo_reason.${r}`)).join(", ")}
        {ex.event?.distance_m != null ? ` · ${t("attendance.distance", { m: Math.round(ex.event.distance_m) })}` : ""}
        {ex.event?.accuracy_m != null ? ` · ${t("attendance.accuracy", { m: Math.round(ex.event.accuracy_m) })}` : ""}
        {ex.event?.offline ? ` · ${t("attendance.offline_tap")}` : ""}
        {ex.note ? <span className="block">{ex.note}</span> : null}
        {ex.review_note ? <span className="block italic">{ex.review_note}</span> : null}
        {ex.evidence_media_id ? <a className="underline" href={`/api/v1/media/${ex.evidence_media_id}/file`} target="_blank" rel="noreferrer">{t("media.attachment")}</a> : null}
      </>}
      right={<div className={ACTIONS_ROW}><StatusTag status={ex.status} />
        <ViewButton of={{ kind: "attendance_exception", id: ex.id }} />
        {ex.status === "open" && onReview ? <Button variant="secondary" className="min-h-8 px-2.5 text-xs" onClick={onReview}>{t("common.review")}</Button> : null}</div>} />
  );
}

export function AttendanceTab({ project }: TabProps) {
  const { t, locale } = useI18n();
  const { can } = useSession();
  const [day, setDay] = useState(todayISO());
  const fences = useLoad((s) => api.get<Fence[]>(`/projects/${project.id}/geofences`, s).catch(() => []), [project.id]);
  const sessions = useLoad((s) => (can("attendance.review", project.id) ? api.get<Session[]>(`/projects/${project.id}/attendance?day=${day}`, s) : Promise.resolve([])), [project.id, day]);
  const exceptions = useLoad((s) => (can("attendance.review", project.id) ? api.get<AttException[]>(`/attendance/exceptions?project_id=${project.id}&status=open`, s) : Promise.resolve([])), [project.id]);
  const [dialog, setDialog] = useState<{ fence?: Fence; ex?: AttException; newFence?: boolean } | null>(null);
  const done = () => { setDialog(null); fences.reload(); sessions.reload(); exceptions.reload(); };
  return (
    <div className="grid gap-4">
      <Panel title={t("attendance.site_fence")} actions={can("attendance.configure", project.id) && !(fences.data ?? []).length ?
        <Button onClick={() => setDialog({ newFence: true })}>{t("attendance.configure")}</Button> : null}>
        {fences.error ? <ErrorNote error={fences.error} /> : !fences.data ? <Loading /> : fences.data.length === 0 ? <Empty>{t("attendance.no_fence")}</Empty> :
          fences.data.map((g) => (
            <Line key={g.id} title={g.label} hint={`${g.latitude.toFixed(5)}, ${g.longitude.toFixed(5)} · ${t("attendance.radius")}: ${g.radius_m} m · ${t("attendance.max_accuracy")}: ${g.max_accuracy_m} m${g.window_start ? ` · ${g.window_start}–${g.window_end}` : ""}`}
              right={<div className={ACTIONS_ROW}><span className={g.active ? "tag-ok" : "tag-gray"}>{g.active ? t("common.active") : t("common.inactive")}</span>
                {can("attendance.configure", project.id) ? <Button variant="ghost" className="min-h-8 px-2 text-xs" onClick={() => setDialog({ fence: g })}>{t("common.edit")}</Button> : null}</div>} />
          ))}
        <p className="muted mt-2">{t("attendance.privacy_note")}</p>
      </Panel>
      {can("attendance.review", project.id) ? <>
        <Panel title={t("attendance.exceptions")}>
          {exceptions.error ? <ErrorNote error={exceptions.error} /> : !exceptions.data ? <Loading /> : exceptions.data.length === 0 ? <Empty>{t("attendance.no_exceptions")}</Empty> :
            exceptions.data.map((ex) => <ExceptionLine key={ex.id} ex={ex} onReview={() => setDialog({ ex })} />)}
        </Panel>
        <Panel title={t("attendance.day_register")} actions={<TextField label={t("common.date")} type="date" value={day} onChange={(e) => setDay(e.target.value)} />}>
          {sessions.error ? <ErrorNote error={sessions.error} /> : !sessions.data ? <Loading /> : (
            <DataTable empty={<Empty>{t("attendance.no_sessions")}</Empty>} head={[t("attendance.person"), t("attendance.in"), t("attendance.out"), t("common.status")]}
              rows={sessions.data.map((s) => [s.user_name, fmtDateTime(s.adjusted_start ?? s.started_at, locale), s.ended_at || s.adjusted_end ? fmtDateTime(s.adjusted_end ?? s.ended_at, locale) : "—",
                <StatusTag key="s" status={s.review_status === "exception" ? "exception" : s.status} />])} />
          )}
        </Panel>
      </> : null}
      <Modal open={dialog !== null} onClose={() => setDialog(null)} wide title={dialog?.ex ? t("attendance.review_exception") : t("attendance.site_fence")}>
        {dialog?.ex ? <ExceptionReview ex={dialog.ex} onDone={done} /> : dialog ? <FenceForm project={project} fence={dialog.fence} onDone={done} /> : null}
      </Modal>
    </div>
  );
}
