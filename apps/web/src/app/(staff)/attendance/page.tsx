"use client";

import { ListChecks, MapPin } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { ACTIONS_ROW, MediaUploader, type Media } from "@/components/project/common";
import { ExceptionLine, ExceptionReview, type AttException } from "@/components/project/attendance";
import { useMyProjects } from "@/components/project/my-projects";
import { ViewButton } from "@/components/review-sheet";
import { useToast } from "@/components/toast";
import { Button, Empty, ErrorNote, Loading, Modal, PageHead, Pager, Panel, SelectField, StatusTag, TextArea, TextField, useAction, useLoad } from "@/components/ui";
import { Num, Row, Table } from "@/components/ui/table";
import { api, items, newIdempotencyKey, qs, type Page } from "@/lib/api";
import { fmtDate, fmtDateTime } from "@/lib/format";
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

function CheckInOut({ onTap }: { onTap: () => void }) {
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
      onTap();
    } catch (e) {
      toast.error(e);
    } finally {
      setBusy(false);
    }
  };
  return (
    <>
      <Panel title={t("attendance.today")} icon={MapPin} sub={t("attendance.location_once")}>
        {mine.error ? <ErrorNote error={mine.error} onRetry={mine.reload} /> : !mine.data || !projects.data ? <Loading /> : active.length === 0 ? <Empty>{t("attendance.no_sites")}</Empty> : (
          <div className="grid gap-3">
            {open ? <p className="notice-ok">✓ {t("attendance.checked_in_since", { time: fmtDateTime(open.started_at, locale) })}</p> : (
              <SelectField label={t("attendance.site")} value={project} onChange={(e) => setPid(e.target.value)} options={active.map((p) => ({ value: p.id, label: `${p.code} · ${p.title}` }))} />
            )}
            <Button busy={busy} variant={open ? "dark" : "primary"} className="min-h-12 text-[15px]" onClick={() => void tap(open ? "check-out" : "check-in")}>
              <MapPin size={16} aria-hidden />{open ? t("attendance.check_out") : t("attendance.check_in")}
            </Button>
            {last && !last.passed ? <p className="notice">{t("attendance.exception_reasons")}: {last.reasons.map((r) => t(`geo_reason.${r}`)).join(", ")}</p> : null}
            <Button variant="ghost" onClick={() => setCorrecting(true)}>{t("attendance.request_correction")}</Button>
          </div>
        )}
        {mine.data?.exceptions.filter((x) => x.status === "open").map((ex) => <ExceptionLine key={ex.id} ex={ex} />)}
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

type Session = {
  id: string; project_id: string; project_code: string; project_title: string; user_name: string; started_at: string; ended_at: string | null; status: string;
  review_status: string; distance_m: number | null; exception: { id: string; status: string; reasons: string[] } | null;
};

/** Everybody's check-ins for those who review them, and the person's own for everyone else. */
function Register({ reviews, tick }: { reviews: boolean; tick: number }) {
  const { t, locale } = useI18n();
  const { can } = useSession();
  const [day, setDay] = useState("");
  const [offset, setOffset] = useState(0);
  const [ex, setEx] = useState<AttException | null>(null);
  const list = useLoad((s) => api.get<Page<Session>>(`/attendance/register${qs({ day, limit: 50, offset })}`, s), [day, offset, tick]);
  const waiting = useLoad((s) => (reviews ? api.get<AttException[]>("/attendance/exceptions?status=open", s) : Promise.resolve([])), [reviews, tick]);
  const inTable = new Set((list.data?.items ?? []).map((x) => x.exception?.id));
  const others = (waiting.data ?? []).filter((x) => !inTable.has(x.id)); // corrections and forgotten taps have no check-in to show
  const time = (v: string | null) => (v ? new Date(v).toLocaleTimeString(locale === "en" ? "en-IN" : `${locale}-IN`, { hour: "2-digit", minute: "2-digit" }) : "—");
  return (
    <Panel title={reviews ? t("attendance.day_register") : t("attendance.my_history")} icon={ListChecks}
      actions={<TextField label={t("common.date")} type="date" value={day} onChange={(e) => { setDay(e.target.value); setOffset(0); }} />}>
      {others.length ? <div className="mb-3"><h3 className="text-[13.5px] font-bold">{t("attendance.exceptions_to_review")}</h3>
        {others.map((x) => <ExceptionLine key={x.id} ex={x} onReview={() => setEx(x)} />)}</div> : null}
      {list.error ? <ErrorNote error={list.error} onRetry={list.reload} /> : !list.data ? <Loading /> : list.data.items.length === 0 ? <Empty>{t("attendance.no_sessions")}</Empty> : (
        <Table label={t("attendance.day_register")} head={[t("attendance.person"), t("attendance.site"), t("common.date"), t("attendance.in"), t("attendance.out"),
          { label: t("attendance.from_site"), num: true }, t("common.status"), ""]}>
          {list.data.items.map((s) => {
            const open = s.exception?.status === "open" ? waiting.data?.find((x) => x.id === s.exception?.id) : undefined;
            return (
              <Row key={s.id} item={s.exception?.id ?? s.id} title={s.user_name}>
                <td>{s.project_title}</td>
                <td className="whitespace-nowrap">{fmtDate(s.started_at, locale)}</td>
                <td className="whitespace-nowrap">{time(s.started_at)}</td>
                <td className="whitespace-nowrap">{time(s.ended_at)}</td>
                <Num>{s.distance_m === null ? "—" : `${Math.round(s.distance_m)} m`}</Num>
                <td><StatusTag status={s.exception?.status === "open" ? "exception" : s.exception ? s.exception.status : s.status === "open" ? "on_site" : s.status} />
                  {s.exception ? <div className="text-[11.5px] text-muted">{s.exception.reasons.map((r) => t(`geo_reason.${r}`)).join(", ")}</div> : null}</td>
                <td><div className={ACTIONS_ROW}>
                  {s.exception ? <ViewButton of={{ kind: "attendance_exception", id: s.exception.id }} name={s.user_name} /> : null}
                  {open && can("attendance.review", s.project_id) ? <Button className="min-h-8 px-2.5 text-xs" onClick={() => setEx(open)}>{t("common.review")}</Button> : null}
                </div></td>
              </Row>
            );
          })}
        </Table>
      )}
      <Pager page={list.data} onChange={setOffset} />
      <Modal open={ex !== null} onClose={() => setEx(null)} title={t("attendance.review_exception")}>
        {ex ? <ExceptionReview ex={ex} onDone={() => { setEx(null); list.reload(); waiting.reload(); }} /> : null}
      </Modal>
    </Panel>
  );
}

/** Where the boundary of a site is set: in the project itself. */
function Boundary() {
  const { t } = useI18n();
  const projects = useMyProjects("attendance.configure");
  const [pid, setPid] = useState("");
  const project = projects.find((p) => p.id === pid) ?? projects[0];
  return (
    <Panel title={t("attendance.site_fence")} sub={t("attendance.fence_hint")}>
      {!project ? <Empty>{t("projects.none")}</Empty> : (
        <div className="grid items-end gap-2.5 sm:grid-cols-[1fr_auto]">
          <SelectField label={t("attendance.site")} value={project.id} onChange={(e) => setPid(e.target.value)} options={projects.map((p) => ({ value: p.id, label: `${p.code} · ${p.title}` }))} />
          <Link className="btn-secondary" href={`/projects/${project.id}?tab=attendance`}>{t("attendance.configure")}</Link>
        </div>
      )}
    </Panel>
  );
}

export default function AttendancePage() {
  const { t } = useI18n();
  const { can, canAny } = useSession();
  const [tick, setTick] = useState(0);
  return (
    <>
      <PageHead title={t("nav.attendance")} />
      <div className="grid items-start gap-3.5 lg:grid-cols-2">
        {can("attendance.self") ? <CheckInOut onTap={() => setTick((n) => n + 1)} /> : null}
        {can("attendance.configure") ? <Boundary /> : null}
      </div>
      <Register reviews={canAny(["attendance.review", "attendance.adjust"])} tick={tick} />
    </>
  );
}
