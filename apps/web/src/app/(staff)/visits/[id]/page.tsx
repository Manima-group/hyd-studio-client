"use client";

import { MapPin, Phone } from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useRef, useState, type FormEvent } from "react";

import { ActionButton, ACTIONS_ROW, clean, useForm } from "@/components/project/common";
import { ROOM_TYPES } from "@/components/project/planning";
import { Button, Empty, ErrorNote, Loading, Modal, PageHead, Panel, SelectField, StatusTag, TextArea, TextField, useAction, useLoad } from "@/components/ui";
import { PhotoGrid, RoomList, ScheduleVisit, Steps, VisitReport, type VisitDetail } from "@/components/visits";
import { api, uploadWithProgress } from "@/lib/api";
import { fmtDateTime } from "@/lib/format";
import { readLocation } from "@/lib/geo";
import { useI18n } from "@/lib/i18n";
import { useSession } from "@/lib/session";

type StepProps = { visit: VisitDetail; reload: () => void };
const ROOM = { room_name: "", room_type: "living", length_ft: "", length_in: "", width_ft: "", width_in: "", height_ft: "", height_in: "", notes: "" };

function Rooms({ visit, reload }: StepProps) {
  const { t } = useI18n();
  const { run, busy, fieldErrors } = useAction();
  const [f, set, setF] = useForm(ROOM);
  const add = async (e: FormEvent) => {
    e.preventDefault();
    const body = { ...clean(f), length_in: f.length_in || "0", width_in: f.width_in || "0" };
    if (await run(() => api.post(`/site-visits/${visit.id}/measurements`, body), t("common.saved"))) { setF(ROOM); reload(); }
  };
  const remove = async (id: string) => { if (await run(() => api.post(`/site-visits/${visit.id}/measurements/${id}/delete`))) reload(); };
  const size = (k: "length_ft" | "length_in" | "width_ft" | "width_in" | "height_ft" | "height_in", label: string, required = false) => (
    <TextField label={label} type="number" inputMode="decimal" step="any" min="0" max={k.endsWith("_in") ? "11.99" : undefined} required={required}
      value={f[k]} onChange={set(k)} error={fieldErrors[k]} />
  );
  return (
    <Panel title={t("visits.rooms")}>
      {visit.measurements.length ? <RoomList rooms={visit.measurements} onRemove={remove} /> : <Empty>{t("visits.no_rooms")}</Empty>}
      <form onSubmit={add} className="mt-3 grid gap-2 border-t border-line pt-3">
        <div className="grid grid-cols-2 gap-2">
          <TextField label={t("measure.room_name")} required value={f.room_name} onChange={set("room_name")} />
          <SelectField label={t("planning.room_type")} value={f.room_type} onChange={set("room_type")} options={ROOM_TYPES.map((r) => ({ value: r, label: t(`room_type.${r}`) }))} />
        </div>
        <div className="grid grid-cols-2 gap-2 sm:grid-cols-6">
          {size("length_ft", t("measure.length_ft"), true)}{size("length_in", t("measure.length_in"))}
          {size("width_ft", t("measure.width_ft"), true)}{size("width_in", t("measure.width_in"))}
          {size("height_ft", t("visits.height_ft"))}{size("height_in", t("visits.height_in"))}
        </div>
        <TextField label={t("common.notes")} value={f.notes} onChange={set("notes")} />
        <div><Button type="submit" variant="secondary" busy={busy}>{t("visits.add_room")}</Button></div>
      </form>
    </Panel>
  );
}

function Photos({ visit, reload }: StepProps) {
  const { t } = useI18n();
  const { run } = useAction();
  const input = useRef<HTMLInputElement>(null);
  const [caption, setCaption] = useState("");
  const [pct, setPct] = useState<number | null>(null);
  const upload = async (files: FileList | null) => {
    for (const file of Array.from(files ?? [])) {
      const form = new FormData();
      form.set("file", file);
      if (caption) form.set("caption", caption);
      if (file.lastModified) form.set("taken_at", new Date(file.lastModified).toISOString());
      setPct(0);
      await run(() => uploadWithProgress(`/site-visits/${visit.id}/photos`, form, setPct));
    }
    setPct(null);
    setCaption("");
    if (input.current) input.current.value = "";
    reload();
  };
  const remove = async (id: string) => { if (await run(() => api.post(`/site-visits/${visit.id}/photos/${id}/delete`))) reload(); };
  return (
    <Panel title={t("media.photos")}>
      {visit.photos.length ? <PhotoGrid photos={visit.photos} onRemove={remove} /> : <Empty>{t("media.no_photos")}</Empty>}
      <div className="mt-3 grid gap-2 border-t border-line pt-3">
        <TextField label={t("media.caption")} value={caption} onChange={(e) => setCaption(e.target.value)} />
        <div>
          <label className="btn-secondary cursor-pointer">
            {pct !== null ? t("media.uploading", { pct }) : t("media.upload_photos")}
            <input ref={input} type="file" accept="image/jpeg,image/png,image/webp,video/mp4,video/quicktime" multiple className="sr-only" disabled={pct !== null}
              onChange={(e) => void upload(e.target.files)} />
          </label>
        </div>
      </div>
    </Panel>
  );
}

function Start({ visit, reload }: StepProps) {
  const { t } = useI18n();
  const { run, busy } = useAction();
  const start = async () => {
    const r = await run(async () => {
      const { latitude, longitude, accuracy_m } = await readLocation();
      return api.post(`/site-visits/${visit.id}/start`, { latitude, longitude, accuracy_m });
    }, t("common.saved"));
    if (r) reload();
  };
  return (
    <Panel title={t("visits.step_start")}>
      <p className="muted mb-2">{t("visits.start_hint")} {t("visits.location_once")}</p>
      <Button busy={busy} onClick={start}>{t("visits.start")}</Button>
    </Panel>
  );
}

function Finish({ visit, reload }: StepProps) {
  const { t } = useI18n();
  const { run, busy } = useAction();
  const [summary, setSummary] = useState(visit.outcome ?? "");
  const ready = visit.photos.length > 0 && visit.measurements.length > 0;
  return (
    <Panel title={t("visits.submit")}>
      <form className="grid gap-2" onSubmit={async (e) => {
        e.preventDefault();
        if (await run(() => api.post(`/site-visits/${visit.id}/submit`, { summary: summary.trim() || null }), t("visits.submitted"))) reload();
      }}>
        <TextArea label={t("visits.summary")} value={summary} onChange={(e) => setSummary(e.target.value)} />
        {!ready ? <p className="notice">{t("visits.need_both")}</p> : null}
        <div><Button type="submit" busy={busy} disabled={!ready}>{t("visits.submit")}</Button></div>
      </form>
    </Panel>
  );
}

export default function VisitPage() {
  const { id } = useParams<{ id: string }>();
  const { t, locale } = useI18n();
  const { can, me } = useSession();
  const [changing, setChanging] = useState(false);
  const res = useLoad((s) => api.get<VisitDetail>(`/site-visits/${id}`, s), [id]);
  if (res.error) return <ErrorNote error={res.error} onRetry={res.reload} />;
  const v = res.data;
  if (!v) return <Loading />;
  const step = v.status === "scheduled" ? 0 : !v.client_decision ? 1 : v.status === "submitted" ? 3 : 2;
  const active = v.status === "scheduled" || v.status === "in_progress";
  const mine = v.assigned_user_id === me?.id;
  const on = { visit: v, reload: res.reload };
  return (
    <>
      <PageHead title={v.client_name} subtitle={`${t("channel.site_visit")} · ${fmtDateTime(v.scheduled_at, locale)} · ${v.assignee_name ?? t("common.unassigned")}`}
        actions={<><StatusTag status={v.status} />{v.overdue ? <StatusTag status="overdue" /> : null}
          {v.priority !== "normal" && active ? <span className="tag-warn">{t(`priority.${v.priority}`)}</span> : null}</>} />
      {active || v.status === "submitted" || v.status === "completed" ? (
        <Steps label={t("visits.steps")} steps={[t("visits.step_start"), t("visits.step_client"), t("visits.step_measure"), t("visits.step_approval")]}
          current={step} finished={v.status === "completed"} />
      ) : null}
      <Panel>
        {v.address ? <p className="text-[13px]">{v.address}</p> : null}
        {v.requirements ? <p className="muted mt-1 whitespace-pre-wrap">{v.requirements}</p> : null}
        {v.review_note && active ? <p className="notice mt-2">{t("visits.sent_back_note", { reason: v.review_note })}</p> : null}
        {v.notes ? <p className="notice mt-2 whitespace-pre-wrap">{v.notes}</p> : null}
        <div className={`${ACTIONS_ROW} mt-2`}>
          {v.client_phone ? <a className="btn-secondary" href={`tel:${v.client_phone.replace(/[^+\d]/g, "")}`}><Phone size={14} aria-hidden />{v.client_phone}</a> : null}
          {v.address ? <a className="btn-secondary" target="_blank" rel="noreferrer"
            href={`https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(v.address)}`}><MapPin size={14} aria-hidden />{t("visits.directions")}</a> : null}
          {v.enquiry_id && can("crm.manage") ? <Link className="btn-secondary" href={`/enquiries?open=${v.enquiry_id}`}>{t("visits.open_enquiry")}</Link> : null}
          {v.status === "scheduled" && v.can_manage ? <Button variant="secondary" onClick={() => setChanging(true)}>{t("visits.change")}</Button> : null}
          {active ? <ActionButton path={`/site-visits/${v.id}/cancel`} label={t("visits.cancel")} reason={t("common.reason")} variant="ghost" onDone={res.reload} /> : null}
        </div>
      </Panel>
      {active && !mine ? <p className="notice">{t("visits.wait_visitor", { name: v.assignee_name ?? t("common.unassigned") })}</p> : null}
      {v.status === "scheduled" && mine ? <Start {...on} /> : null}
      {v.status === "in_progress" && mine && !v.client_decision ? (
        <Panel title={t("visits.step_client")}>
          <p className="mb-2 text-[13px]">{t("visits.decision_question")}</p>
          <div className={ACTIONS_ROW}>
            <ActionButton path={`/site-visits/${v.id}/client-decision`} body={{ decision: "accepted" }} label={t("visits.accept")} variant="primary" onDone={res.reload} />
            <ActionButton path={`/site-visits/${v.id}/client-decision`} body={{ decision: "declined" }} label={t("visits.decline")} variant="danger"
              reason={t("visits.decline_reason")} onDone={res.reload} />
          </div>
        </Panel>
      ) : null}
      {v.status === "in_progress" && mine && v.client_decision === "accepted" ? <><Rooms {...on} /><Photos {...on} /><Finish {...on} /></> : null}
      {!active || (!mine && v.started_at) ? <Panel title={t("visits.summary")}><VisitReport visit={v} /></Panel> : null}
      {v.status === "submitted" ? (
        <Panel title={t("visits.step_approval")}>
          {v.can_approve ? <>
            <p className="muted mb-2">{t("visits.approve_hint")}</p>
            <div className={ACTIONS_ROW}>
              <ActionButton path={`/site-visits/${v.id}/approve`} label={t("visits.approve")} success={t("visits.approved")} variant="primary" onDone={res.reload} />
              <ActionButton path={`/site-visits/${v.id}/return`} label={t("visits.return")} reason={t("visits.return_reason")} onDone={res.reload} />
            </div>
          </> : <p className="notice">{t("visits.wait_approval")}</p>}
        </Panel>
      ) : null}
      <Modal open={changing} onClose={() => setChanging(false)} title={t("visits.change")} wide>
        <ScheduleVisit visit={v} onDone={() => { setChanging(false); res.reload(); }} />
      </Modal>
    </>
  );
}
