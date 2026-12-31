"use client";

import { Phone } from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";

import { ActionButton, ACTIONS_ROW } from "@/components/project/common";
import { Directions } from "@/components/site-location";
import { useToast } from "@/components/toast";
import { Button, ErrorNote, Loading, Modal, PageHead, Panel, StatusTag, TextArea, useAction, useLoad } from "@/components/ui";
import { VisitRooms } from "@/components/visit-rooms";
import { ScheduleVisit, Steps, VisitReport, type VisitDetail } from "@/components/visits";
import { api } from "@/lib/api";
import { fmtDateTime } from "@/lib/format";
import { readLocation } from "@/lib/geo";
import { useI18n } from "@/lib/i18n";
import { useSession } from "@/lib/session";

type StepProps = { visit: VisitDetail; reload: () => void };
function Start({ visit, reload }: StepProps) {
  const { t } = useI18n();
  const toast = useToast();
  const { run, busy } = useAction();
  const start = async () => {
    const r = await run(async () => {
      const { latitude, longitude, accuracy_m } = await readLocation();
      await api.post(`/site-visits/${visit.id}/start`, { latitude, longitude, accuracy_m });
      return { located: latitude !== null };
    });
    if (!r) return;
    if (r.located) toast.success(t("saved.visit_started"));
    else toast.warning(t("saved.visit_started"), t("visits.location_missing"));
    reload();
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
  const { can } = useSession();
  const [summary, setSummary] = useState(visit.outcome ?? "");
  const ready = visit.photos.length > 0 && visit.measurements.length > 0;
  const bare = visit.measurements.filter((r) => !visit.photos.some((m) => m.visit_room_id === r.id)).map((r) => r.room_name);
  return (
    <Panel title={t("visits.submit")}>
      <form className="grid gap-2" onSubmit={async (e) => {
        e.preventDefault();
        if (await run(() => api.post(`/site-visits/${visit.id}/submit`, { summary: summary.trim() || null }), t(can("visits.approve") ? "visits.submitted_own" : "visits.submitted"))) reload();
      }}>
        <TextArea label={t("visits.summary")} value={summary} onChange={(e) => setSummary(e.target.value)} />
        {!ready ? <p className="notice">{t("visits.need_both")}</p>
          : bare.length ? <p className="notice">{t("visits.rooms_without_photos", { rooms: bare.join(", ") })}</p> : null}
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
          <Directions href={v.directions_url} />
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
      {v.status === "in_progress" && mine && v.client_decision === "accepted" ? <><Panel title={t("visits.step_measure")}><VisitRooms visit={v} edit={res.reload} /></Panel><Finish {...on} /></> : null}
      {v.status === "submitted" ? (
        <Panel title={t("visits.step_approval")}>
          {v.can_approve ? <>
            <p className="muted mb-2">{t("visits.approve_hint")}</p>
            {mine ? <p className="notice mb-2">{t("visits.own_visit")}</p> : null}
            <div className={ACTIONS_ROW}>
              <ActionButton path={`/site-visits/${v.id}/approve`} label={t("visits.approve")} success={t("visits.approved")} variant="primary" onDone={res.reload} />
              <ActionButton path={`/site-visits/${v.id}/return`} label={t("visits.return")} reason={t("visits.return_reason")} onDone={res.reload} />
            </div>
          </> : <p className="notice">{t("visits.wait_approval")}</p>}
        </Panel>
      ) : null}
      {!active || (!mine && v.started_at) ? <Panel title={t("visits.summary")}><VisitReport visit={v} /></Panel> : null}
      <Modal open={changing} onClose={() => setChanging(false)} title={t("visits.change")} wide>
        <ScheduleVisit visit={v} onDone={() => { setChanging(false); res.reload(); }} />
      </Modal>
    </>
  );
}
