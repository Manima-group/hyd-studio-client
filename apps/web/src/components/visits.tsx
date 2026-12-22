"use client";

import Link from "next/link";
import { useEffect, useState, type FormEvent, type ReactNode } from "react";

import type { Media } from "@/components/project/common";
import { Directions } from "@/components/site-location";
import { Button, Line, SelectField, StatusTag, TextArea, TextField, useAction } from "@/components/ui";
import { api } from "@/lib/api";
import { fmtDateTime, qty } from "@/lib/format";
import { useI18n } from "@/lib/i18n";

export type Visit = {
  id: string; enquiry_id: string | null; project_id: string | null; scheduled_at: string; assigned_user_id: string | null; priority: string;
  address: string | null; status: string; notes: string | null; started_at: string | null; client_decision: string | null;
  client_decision_at: string | null; closed_at: string | null; outcome: string | null; client_name: string; client_phone: string | null;
  assignee_name: string | null; requirements: string | null; enquiry_status: string | null; photo_count: number; measurement_count: number;
  overdue: boolean; directions_url: string | null; start_latitude: number | null; start_longitude: number | null; start_accuracy_m: number | null; submitted_at: string | null;
  reviewer_name: string | null; reviewed_at: string | null; review_note: string | null;
};
export type Measurement = {
  id: string; room_name: string; room_type: string; length_ft: string; length_in: string; width_ft: string; width_in: string;
  height_ft: string | null; height_in: string | null; area_sqft: string; notes: string | null;
};
export type VisitDetail = Visit & { measurements: Measurement[]; photos: Media[]; can_manage?: boolean; can_approve?: boolean };
type Assignee = { id: string; display_name: string; roles: string[]; visits_that_day: number };

const feet = (ft: string | null, inches: string | null) => `${Number(ft ?? 0)}'${Number(inches ?? 0) ? ` ${Number(inches)}"` : ""}`;
export const roomSize = (m: Measurement) =>
  `${feet(m.length_ft, m.length_in)} × ${feet(m.width_ft, m.width_in)}${m.height_ft !== null ? ` × ${feet(m.height_ft, m.height_in)}` : ""}`;

/** Local wall-clock value for a datetime-local input. */
function toLocalInput(iso: string): string {
  const d = new Date(iso);
  return new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
}

export function Steps({ label, steps, current, finished }: { label: string; steps: string[]; current: number; finished?: boolean }) {
  return (
    <ol aria-label={label} className="flex flex-wrap gap-1.5">
      {steps.map((s, i) => {
        const done = finished || i < current;
        const now = !finished && i === current;
        return (
          <li key={s} aria-current={now ? "step" : undefined}
            className={`rounded-full px-2.5 py-1 text-[11px] ${now ? "bg-brand font-semibold text-ink" : done ? "bg-[#e8efdf] text-[#48603a]" : "bg-[#eeeee9] text-[#666b60]"}`}>
            {done ? "✓ " : ""}{s}
          </li>
        );
      })}
    </ol>
  );
}

export function VisitLine({ visit: v, showAssignee, href }: { visit: Visit; showAssignee?: boolean; href?: string }) {
  const { t, locale } = useI18n();
  const facts: ReactNode[] = [fmtDateTime(v.scheduled_at, locale)];
  if (showAssignee) facts.push(v.assignee_name ?? t("common.unassigned"));
  if (v.status === "completed" || v.status === "submitted") facts.push(t("visits.photos_n", { n: v.photo_count }), t("visits.rooms_n", { n: v.measurement_count }));
  else if (v.address) facts.push(v.address);
  return (
    <Line item={v.id} title={<Link className="hover:underline" href={href ?? `/visits/${v.id}`}>{v.client_name}</Link>} hint={<>{facts.join(" · ")}{["scheduled", "in_progress"].includes(v.status) && v.directions_url ? <span className="mt-1.5 block"><Directions href={v.directions_url} label={v.client_name} small /></span> : null}</>}
      right={<div className="grid justify-items-end gap-1"><StatusTag status={v.status} />
        {v.overdue ? <StatusTag status="overdue" /> : null}
        {v.priority !== "normal" && ["scheduled", "in_progress"].includes(v.status) ? <span className="tag-warn">{t(`priority.${v.priority}`)}</span> : null}</div>} />
  );
}

export function RoomList({ rooms, onRemove }: { rooms: Measurement[]; onRemove?: (id: string) => void }) {
  const { t } = useI18n();
  return rooms.map((m) => (
    <Line key={m.id} title={m.room_name} hint={<>{roomSize(m)} · {qty(m.area_sqft)} {t("unit.sq_ft")}{m.notes ? <span className="block">{m.notes}</span> : null}</>}
      right={onRemove ? <Button variant="ghost" className="min-h-8 px-2 text-xs" onClick={() => onRemove(m.id)}>{t("common.remove")}</Button> : null} />
  ));
}

export function PhotoGrid({ photos, onRemove }: { photos: Media[]; onRemove?: (id: string) => void }) {
  const { t } = useI18n();
  return (
    <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
      {photos.map((m) => (
        <figure key={m.id} className="overflow-hidden rounded-lg border border-line bg-white">
          <a href={m.url} target="_blank" rel="noreferrer">
            {m.mime.startsWith("image/")
              ? <img src={m.thumb_url ?? m.url} alt={m.caption ?? t("media.photo")} loading="lazy" className="aspect-square w-full object-cover" />
              : <span className="flex aspect-square items-center justify-center text-xs text-muted">{m.mime}</span>}
          </a>
          {m.caption || onRemove ? (
            <figcaption className="flex items-center justify-between gap-1 p-1.5 text-[11px]">
              <span>{m.caption}</span>
              {onRemove ? <button type="button" className="underline" onClick={() => onRemove(m.id)}>{t("common.remove")}</button> : null}
            </figcaption>
          ) : null}
        </figure>
      ))}
    </div>
  );
}

/** What came back from a visit: when and where it started, the client's decision, summary, rooms and photos. */
export function VisitReport({ visit: v }: { visit: VisitDetail }) {
  const { t, locale } = useI18n();
  return (
    <div className="grid gap-2">
      {v.started_at ? (
        <p className="muted">
          {t("visits.started_at", { when: fmtDateTime(v.started_at, locale) })} ·{" "}
          {v.start_latitude !== null ? <>
            <a className="underline" target="_blank" rel="noreferrer"
              href={`https://www.google.com/maps/search/?api=1&query=${v.start_latitude},${v.start_longitude}`}>{t("visits.see_location")}</a>
            {v.start_accuracy_m !== null ? ` (${t("visits.location_accuracy", { n: Math.round(v.start_accuracy_m) })})` : ""}
          </> : <span className="tag-warn">{t("visits.location_missing")}</span>}
        </p>
      ) : null}
      {v.client_decision === "accepted" ? <p className="muted">{t("visits.accepted_at", { when: fmtDateTime(v.client_decision_at, locale) })}</p> : null}
      {v.status === "completed" && v.reviewer_name ? <p className="muted">{t("visits.approved_by", { name: v.reviewer_name, when: fmtDateTime(v.reviewed_at, locale) })}</p> : null}
      {v.outcome ? <p className="text-[13px] whitespace-pre-wrap">{v.outcome}</p> : null}
      {v.measurements.length ? <div><h3 className="muted font-semibold">{t("visits.rooms")}</h3><RoomList rooms={v.measurements} /></div> : null}
      {v.photos.length ? <PhotoGrid photos={v.photos} /> : null}
    </div>
  );
}

/** Schedules a visit for an enquiry, or changes one that has not started. */
export function ScheduleVisit({ enquiryId, visit, address = "", onDone }: { enquiryId?: string; visit?: Visit; address?: string; onDone: () => void }) {
  const { t } = useI18n();
  const { run, busy, fieldErrors } = useAction();
  const [f, setF] = useState({ at: visit ? toLocalInput(visit.scheduled_at) : "", user: visit?.assigned_user_id ?? "",
    priority: visit?.priority ?? "normal", address: visit?.address ?? address, notes: visit?.notes ?? "" });
  const [people, setPeople] = useState<Assignee[]>([]);
  const day = f.at.slice(0, 10);
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value });
  useEffect(() => {
    const ctl = new AbortController();
    api.get<Assignee[]>(`/site-visits/assignees${day ? `?day=${day}` : ""}`, ctl.signal).then(setPeople).catch(() => undefined);
    return () => ctl.abort();
  }, [day]);
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    const body = { scheduled_at: new Date(f.at).toISOString(), assigned_user_id: f.user, priority: f.priority,
      address: f.address || null, notes: f.notes || null };
    const r = await run(() => (visit ? api.patch<Visit>(`/site-visits/${visit.id}`, body)
      : api.post<Visit>("/site-visits", { enquiry_id: enquiryId, ...body })), visit ? t("common.saved") : t("enquiries.visit_scheduled"));
    if (r) onDone();
  };
  return (
    <form onSubmit={submit} className="grid gap-2 sm:grid-cols-2">
      <TextField label={t("common.when")} type="datetime-local" required value={f.at} onChange={set("at")} error={fieldErrors.scheduled_at} />
      <SelectField label={t("visits.assign_to")} required value={f.user} onChange={set("user")} placeholder={t("common.choose")} error={fieldErrors.assigned_user_id}
        options={people.map((u) => ({ value: u.id, label: [u.display_name, u.roles.map((r) => t(`role.${r}`)).join(", "),
          day && u.visits_that_day ? t("visits.busy_n", { n: u.visits_that_day }) : ""].filter(Boolean).join(" · ") }))} />
      <TextField label={t("common.address")} value={f.address} onChange={set("address")} />
      <SelectField label={t("tasks.priority")} value={f.priority} onChange={set("priority")}
        options={["normal", "high", "urgent"].map((p) => ({ value: p, label: t(`priority.${p}`) }))} />
      <TextArea className="sm:col-span-2" label={t("visits.instructions")} rows={2} value={f.notes} onChange={set("notes")} />
      <div className="sm:col-span-2"><Button type="submit" busy={busy}>{visit ? t("common.save") : t("enquiries.schedule_visit")}</Button></div>
    </form>
  );
}
