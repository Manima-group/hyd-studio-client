"use client";

import { useState } from "react";

import { MediaUploader, type Media } from "@/components/project/common";
import { ExceptionLine, ExceptionReview, type AttException } from "@/components/project/attendance";
import { useToast } from "@/components/toast";
import { Button, Empty, ErrorNote, Line, Loading, Modal, PageHead, Panel, SelectField, StatusTag, TextArea, TextField, useAction, useLoad } from "@/components/ui";
import { api, items, newIdempotencyKey, type Page } from "@/lib/api";
import { fmtDateTime } from "@/lib/format";
import { readLocation } from "@/lib/geo";
import { useI18n } from "@/lib/i18n";
import { sendOrQueue } from "@/lib/offline";
import { useSession } from "@/lib/session";

type Mine = {
  open_session: { id: string; project_id: string; started_at: string } | null;
  sessions: { id: string; project_id: string; project_title: string; started_at: string; ended_at: string | null; status: string; review_status: string }[];
  exceptions: AttException[];
};
type Outcome = { passed: boolean; reasons: string[]; distance_m: number | null };

function CheckInOut() {
  const { t, locale } = useI18n();
  const toast = useToast();
  const mine = useLoad((s) => api.get<Mine>("/my/attendance", s), []);
  const projects = useLoad((s) => api.get<Page<{ id: string; code: string; title: string; status: string }>>("/projects?limit=100", s).then(items), []);
  const [pid, setPid] = useState("");
  const [busy, setBusy] = useState(false);
  const [last, setLast] = useState<Outcome | null>(null);
  const [correcting, setCorrecting] = useState(false);
  const open = mine.data?.open_session;
  const active = (projects.data ?? []).filter((p) => !["archived", "cancelled", "handed_over"].includes(p.status));
  const project = open?.project_id ?? (pid || active[0]?.id || "");
  const tap = async (kind: "check-in" | "check-out") => {
    if (!project) return;
    setBusy(true);
    try {
      const reading = await readLocation();
      const r = await sendOrQueue<Outcome>({
        path: `/projects/${project}/attendance/${kind}`, method: "POST", idempotencyKey: newIdempotencyKey(), label: t(`attendance.${kind}`),
        body: { idempotency_key: newIdempotencyKey(), ...reading, offline: typeof navigator !== "undefined" && !navigator.onLine },
      });
      if (r.queued) toast.info(t("attendance.queued_offline"));
      else if (r.result) {
        setLast(r.result);
        if (r.result.passed) toast.success(t(kind === "check-in" ? "attendance.checked_in" : "attendance.checked_out"));
        else toast.warning(t("attendance.recorded_for_review"));
      }
      mine.reload();
    } catch (e) {
      toast.error(e);
    } finally {
      setBusy(false);
    }
  };
  return (
    <>
      <Panel title={t("attendance.today")}>
        {mine.error ? <ErrorNote error={mine.error} onRetry={mine.reload} /> : !mine.data || !projects.data ? <Loading /> : active.length === 0 ? <Empty>{t("attendance.no_sites")}</Empty> : (
          <div className="grid gap-3">
            {open ? <p className="notice">{t("attendance.checked_in_since", { time: fmtDateTime(open.started_at, locale) })}</p> : (
              <SelectField label={t("attendance.site")} value={project} onChange={(e) => setPid(e.target.value)} options={active.map((p) => ({ value: p.id, label: `${p.code} · ${p.title}` }))} />
            )}
            <Button busy={busy} className="min-h-14 text-base" onClick={() => void tap(open ? "check-out" : "check-in")}>
              {open ? t("attendance.check_out") : t("attendance.check_in")}
            </Button>
            <p className="muted">{t("attendance.location_once")}</p>
            {last && !last.passed ? <p className="notice">{t("attendance.exception_reasons")}: {last.reasons.map((r) => t(`geo_reason.${r}`)).join(", ")}</p> : null}
            <Button variant="ghost" onClick={() => setCorrecting(true)}>{t("attendance.request_correction")}</Button>
          </div>
        )}
      </Panel>
      <Panel title={t("attendance.my_history")}>
        {!mine.data ? <Loading /> : mine.data.sessions.length === 0 ? <Empty>{t("attendance.no_sessions")}</Empty> : mine.data.sessions.map((s) => (
          <Line key={s.id} title={s.project_title} hint={`${fmtDateTime(s.started_at, locale)} → ${s.ended_at ? fmtDateTime(s.ended_at, locale) : "…"}`}
            right={<StatusTag status={s.review_status === "exception" ? "exception" : s.status} />} />
        ))}
        {mine.data?.exceptions.length ? <div className="mt-3"><h3 className="field-label">{t("attendance.exceptions")}</h3>{mine.data.exceptions.map((ex) => <ExceptionLine key={ex.id} ex={ex} />)}</div> : null}
      </Panel>
      <Modal open={correcting} onClose={() => setCorrecting(false)} title={t("attendance.request_correction")}>
        {correcting ? <Correction projectId={project} sessions={mine.data?.sessions ?? []} onDone={() => { setCorrecting(false); mine.reload(); }} /> : null}
      </Modal>
    </>
  );
}

function Correction({ projectId, sessions, onDone }: { projectId: string; sessions: Mine["sessions"]; onDone: () => void }) {
  const { t, locale } = useI18n();
  const { run, busy } = useAction();
  const [f, setF] = useState({ session_id: "", requested_start: "", requested_end: "", note: "" });
  const [evidence, setEvidence] = useState<Media | null>(null);
  const session = sessions.find((s) => s.id === f.session_id);
  return (
    <form className="grid gap-3" onSubmit={async (e) => {
      e.preventDefault();
      const body = { project_id: session?.project_id ?? projectId, session_id: f.session_id || null, note: f.note, evidence_media_id: evidence?.id ?? null,
        requested_start: f.requested_start ? new Date(f.requested_start).toISOString() : null, requested_end: f.requested_end ? new Date(f.requested_end).toISOString() : null };
      if (await run(() => api.post("/attendance/corrections", body), t("attendance.correction_sent"))) onDone();
    }}>
      <SelectField label={t("attendance.session")} value={f.session_id} onChange={(e) => setF({ ...f, session_id: e.target.value })} placeholder={t("attendance.missed_tap")}
        options={sessions.map((s) => ({ value: s.id, label: `${s.project_title} · ${fmtDateTime(s.started_at, locale)}` }))} />
      <TextField label={t("attendance.correct_start")} type="datetime-local" value={f.requested_start} onChange={(e) => setF({ ...f, requested_start: e.target.value })} />
      <TextField label={t("attendance.correct_end")} type="datetime-local" value={f.requested_end} onChange={(e) => setF({ ...f, requested_end: e.target.value })} />
      <TextArea label={t("attendance.what_happened")} required minLength={3} value={f.note} onChange={(e) => setF({ ...f, note: e.target.value })} />
      {projectId ? <MediaUploader projectId={session?.project_id ?? projectId} kind="evidence" multiple={false} label={t("attendance.attach_evidence")} onUploaded={(m) => setEvidence(m[0])} /> : null}
      <Button type="submit" busy={busy}>{t("common.submit")}</Button>
    </form>
  );
}

function ReviewQueue() {
  const { t } = useI18n();
  const list = useLoad((s) => api.get<AttException[]>("/attendance/exceptions?status=open", s), []);
  const [ex, setEx] = useState<AttException | null>(null);
  return (
    <Panel title={t("attendance.exceptions_to_review")}>
      {list.error ? <ErrorNote error={list.error} /> : !list.data ? <Loading /> : list.data.length === 0 ? <Empty>{t("attendance.no_exceptions")}</Empty> :
        list.data.map((x) => <ExceptionLine key={x.id} ex={x} onReview={() => setEx(x)} />)}
      <Modal open={ex !== null} onClose={() => setEx(null)} title={t("attendance.review_exception")}>
        {ex ? <ExceptionReview ex={ex} onDone={() => { setEx(null); list.reload(); }} /> : null}
      </Modal>
    </Panel>
  );
}

export default function AttendancePage() {
  const { t } = useI18n();
  const { can, canAny } = useSession();
  return (
    <>
      <PageHead title={t("nav.attendance")} subtitle={t("attendance.subtitle")} />
      <div className="grid gap-4 lg:grid-cols-2">
        {can("attendance.self") ? <div className="grid content-start gap-4"><CheckInOut /></div> : null}
        {canAny(["attendance.review", "attendance.adjust"]) ? <ReviewQueue /> : null}
      </div>
    </>
  );
}
