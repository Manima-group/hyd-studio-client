"use client";

import { useSearchParams } from "next/navigation";
import { useEffect, useState, type FormEvent } from "react";

import { ActionButton, ACTIONS_ROW, DataTable, Grid, clean, useForm, type TabProps } from "@/components/project/common";
import { ROOM_TYPES } from "@/components/project/planning";
import { ViewButton } from "@/components/review-sheet";
import {
  Button, Check, Empty, ErrorNote, Line, Loading, Metric, Modal, Panel, SelectField, StatusTag, TextArea, TextField, TodoTag, useAction, useLoad,
} from "@/components/ui";
import { api } from "@/lib/api";
import { fmtDate, inr, qty } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import { useSession } from "@/lib/session";

export const WORK_TYPES = ["false_ceiling", "wall_paneling", "painting", "flooring", "wardrobes", "modular_kitchen", "electrical", "plumbing",
  "civil", "furniture", "doors_windows", "finish_work", "custom"];
export const BASES = ["sq_ft", "sq_m", "running_ft", "inch", "piece", "lot", "manual"];
const NEEDS: Record<string, ("length" | "width")[]> = { sq_ft: ["length", "width"], sq_m: ["length", "width"], running_ft: ["length"], inch: ["length"] };

type Segment = { label: string; length_ft: string; length_in: string; width_ft: string; width_in: string; count: string; deduct: boolean };
type MLine = {
  id: string; floor: string | null; room_name: string; room_type: string; work_type: string; description: string | null; location: string | null;
  specification: string | null; basis: string; repeat: string; manual_quantity: string | null; manual_reason: string | null;
  measured_area_sqft: string | null; measured_area_sqm: string | null; billable_quantity: string; selling_rate: string; cost_rate?: string | null;
  amount: string; planned_workers: number; trade: string | null; segments: (Segment & { id: string })[]; sort: number;
};
type Survey = {
  id: string; project_id: string; revision: number; status: string; measured_on: string | null; property_area: string | null; property_area_unit: string;
  existing_conditions: string | null; access_notes: string | null; client_preferences: string | null; budget_note: string | null; notes: string | null;
  return_reason: string | null; site_visitor_name?: string; row_version: number;
  lines?: MLine[];
  summary?: { rooms: { room: string; lines: number; amount: string }[]; categories: { work_type: string; amount: string; lines: number }[];
    area_priced_work_sqft: string; selling_total: string; note: string };
};

const emptySeg = (): Segment => ({ label: "", length_ft: "", length_in: "", width_ft: "", width_in: "", count: "1", deduct: false });
const num = (v: string) => (v === "" ? null : v);

function LineEditor({ survey, line, onDone }: { survey: Survey; line?: MLine; onDone: () => void }) {
  const { t } = useI18n();
  const { can } = useSession();
  const { run, busy, fieldErrors } = useAction();
  const [f, set] = useForm({
    floor: line?.floor ?? "", room_name: line?.room_name ?? "", room_type: line?.room_type ?? "living", work_type: line?.work_type ?? "false_ceiling",
    description: line?.description ?? "", location: line?.location ?? "", specification: line?.specification ?? "", basis: line?.basis ?? "sq_ft",
    repeat: line?.repeat ? String(Number(line.repeat)) : "1", manual_quantity: line?.manual_quantity ?? "", manual_reason: line?.manual_reason ?? "",
    selling_rate: line?.selling_rate ?? "", cost_rate: line?.cost_rate ?? "", trade: line?.trade ?? "",
    planned_workers: String(line?.planned_workers ?? 0),
  });
  const [segs, setSegs] = useState<Segment[]>(line?.segments?.length ? line.segments.map((s) => ({
    label: s.label ?? "", length_ft: s.length_ft ?? "", length_in: s.length_in ?? "", width_ft: s.width_ft ?? "", width_in: s.width_in ?? "",
    count: String(Number(s.count ?? 1)), deduct: s.deduct })) : [emptySeg()]);
  const [preview, setPreview] = useState<{ measured_area_sqft: string | null; billable_quantity: string; amount: string } | null>(null);
  const [previewErr, setPreviewErr] = useState<string | null>(null);
  const needs = NEEDS[f.basis] ?? [];
  const showCost = can("costing.view", survey.project_id) || can("estimate.manage", survey.project_id);

  const body = () => ({
    ...clean({ floor: f.floor, room_name: f.room_name, room_type: f.room_type, work_type: f.work_type, description: f.description,
      location: f.location, specification: f.specification, basis: f.basis, manual_reason: f.manual_reason, trade: f.trade }),
    repeat: f.repeat || "1", manual_quantity: f.basis === "manual" ? num(f.manual_quantity) : null,
    selling_rate: f.selling_rate || "0", cost_rate: num(f.cost_rate), planned_workers: Number(f.planned_workers || 0),
    segments: needs.length ? segs.map((s) => ({ ...s, label: s.label || null, length_ft: num(s.length_ft), length_in: num(s.length_in),
      width_ft: needs.includes("width") ? num(s.width_ft) : null, width_in: needs.includes("width") ? num(s.width_in) : null, count: s.count || "1" })) : [],
    sort: line?.sort ?? survey.lines?.length ?? 0,
  });

  useEffect(() => {
    const h = setTimeout(() => {
      api.post<typeof preview>("/measurements/preview", body()).then((r) => { setPreview(r); setPreviewErr(null); })
        .catch((e) => { setPreview(null); setPreviewErr((e as Error).message); });
    }, 350);
    return () => clearTimeout(h);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [f, segs]);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    const r = line ? await run(() => api.put(`/measurement-lines/${line.id}`, body()), t("saved.measurement"))
      : await run(() => api.post(`/surveys/${survey.id}/lines`, body()), t("saved.measurement"));
    if (r) onDone();
  };
  const setSeg = (i: number, k: keyof Segment, v: string | boolean) => setSegs(segs.map((s, j) => (j === i ? { ...s, [k]: v } : s)));
  return (
    <form onSubmit={submit} className="grid gap-3">
      <Grid cols={3}>
        <TextField label={t("measure.room_name")} required value={f.room_name} onChange={set("room_name")} error={fieldErrors.room_name} />
        <SelectField label={t("planning.room_type")} value={f.room_type} onChange={set("room_type")} options={ROOM_TYPES.map((r) => ({ value: r, label: t(`room_type.${r}`) }))} />
        <TextField label={t("planning.floor")} value={f.floor} onChange={set("floor")} />
        <SelectField label={t("measure.work_type")} value={f.work_type} onChange={set("work_type")} options={WORK_TYPES.map((w) => ({ value: w, label: t(`work_type.${w}`) }))} />
        <SelectField label={t("measure.basis")} value={f.basis} onChange={set("basis")} options={BASES.map((b) => ({ value: b, label: t(`unit.${b}`) }))} />
        <TextField label={t("measure.repeat")} type="number" min="0.0001" step="any" value={f.repeat} onChange={set("repeat")} hint={t("measure.repeat_hint")} />
        <TextField label={t("measure.selling_rate")} type="number" min="0" step="0.01" required value={f.selling_rate} onChange={set("selling_rate")} />
        {showCost ? <TextField label={t("measure.cost_rate")} type="number" min="0" step="0.01" value={f.cost_rate} onChange={set("cost_rate")} error={fieldErrors.cost_rate} /> : null}
        <TextField label={t("measure.location")} value={f.location} onChange={set("location")} />
        <TextField label={t("tasks.trade")} value={f.trade} onChange={set("trade")} />
        <TextField label={t("tasks.planned_workers")} type="number" min="0" value={f.planned_workers} onChange={set("planned_workers")} />
      </Grid>
      {f.basis === "manual" ? (
        <Grid>
          <TextField label={t("measure.manual_quantity")} type="number" min="0" step="any" required value={f.manual_quantity} onChange={set("manual_quantity")} />
          <TextField label={t("measure.manual_reason")} required value={f.manual_reason} onChange={set("manual_reason")} />
        </Grid>
      ) : null}
      {needs.length ? (
        <fieldset className="rounded-lg border border-line p-3">
          <legend className="field-label px-1">{t("measure.segments")}</legend>
          {segs.map((s, i) => (
            <div key={i} className="mb-2 grid grid-cols-2 gap-2 border-b border-line pb-2 sm:grid-cols-[1fr_70px_70px_70px_70px_60px_auto_auto] sm:items-end">
              <TextField label={t("measure.segment_label")} value={s.label} onChange={(e) => setSeg(i, "label", e.target.value)} />
              <TextField label={t("measure.length_ft")} type="number" min="0" step="any" inputMode="decimal" value={s.length_ft} onChange={(e) => setSeg(i, "length_ft", e.target.value)} />
              <TextField label={t("measure.length_in")} type="number" min="0" max="11.99" step="any" inputMode="decimal" value={s.length_in} onChange={(e) => setSeg(i, "length_in", e.target.value)} />
              {needs.includes("width") ? <>
                <TextField label={t("measure.width_ft")} type="number" min="0" step="any" inputMode="decimal" value={s.width_ft} onChange={(e) => setSeg(i, "width_ft", e.target.value)} />
                <TextField label={t("measure.width_in")} type="number" min="0" max="11.99" step="any" inputMode="decimal" value={s.width_in} onChange={(e) => setSeg(i, "width_in", e.target.value)} />
              </> : <><span /><span /></>}
              <TextField label={t("measure.count")} type="number" min="0.0001" step="any" value={s.count} onChange={(e) => setSeg(i, "count", e.target.value)} />
              <Check label={t("measure.deduct")} checked={s.deduct} onChange={(e) => setSeg(i, "deduct", e.target.checked)} />
              <Button variant="ghost" className="min-h-8 px-2 text-xs" disabled={segs.length === 1} onClick={() => setSegs(segs.filter((_, j) => j !== i))}>{t("common.remove")}</Button>
            </div>
          ))}
          <Button variant="secondary" className="min-h-8 px-2.5 text-xs" onClick={() => setSegs([...segs, emptySeg()])}>{t("measure.add_segment")}</Button>
          <p className="muted mt-2">{t("measure.segment_hint")}</p>
        </fieldset>
      ) : null}
      <TextArea label={t("measure.specification")} value={f.specification} onChange={set("specification")} />
      <div className="rounded-lg bg-[#f6f6f1] p-3 text-[13px]" aria-live="polite">
        {preview ? <>
          {preview.measured_area_sqft ? <>{t("measure.measured_area")}: <b>{qty(preview.measured_area_sqft)} {t("unit.sq_ft")}</b> · </> : null}
          {t("measure.billable")}: <b>{qty(preview.billable_quantity)} {t(`unit.${f.basis}`)}</b> · {t("common.amount")}: <b>{inr(preview.amount)}</b>
        </> : <span className="muted">{previewErr ? t("measure.incomplete") : t("common.loading")}</span>}
      </div>
      <Button type="submit" busy={busy}>{t("common.save")}</Button>
    </form>
  );
}

function SurveyView({ survey, reload, project }: { survey: Survey; reload: () => void; project: TabProps["project"] }) {
  const { t, locale } = useI18n();
  const { can } = useSession();
  const [editing, setEditing] = useState<MLine | "new" | null>(null);
  const [showAmounts, setShowAmounts] = useState(false);
  const editable = ["draft", "returned"].includes(survey.status) && can("survey.edit", project.id);
  const lines = survey.lines ?? [];
  return (
    <>
      <Panel title={<><TodoTag id={survey.id} />{t("measure.revision", { n: survey.revision })}</>} actions={<div className={ACTIONS_ROW}>
        <StatusTag status={survey.status} />
        <ViewButton of={{ kind: "survey", id: survey.id }} />
        {editable && lines.length ? <ActionButton path={`/surveys/${survey.id}/submit`} check={{ kind: "survey", id: survey.id }} label={t("common.submit_for_review")} variant="primary" onDone={reload} /> : null}
        {survey.status === "submitted" && can("survey.verify", project.id) ? <>
          <ActionButton path={`/surveys/${survey.id}/verify`} check={{ kind: "survey", id: survey.id }} label={t("common.verify")} variant="primary" onDone={reload} />
          <ActionButton path={`/surveys/${survey.id}/return`} label={t("common.return")} reason={t("common.reason")} onDone={reload} />
        </> : null}
        {survey.status === "verified" && can("survey.publish", project.id) ? <>
          <Check label={t("measure.show_amounts")} checked={showAmounts} onChange={(e) => setShowAmounts(e.target.checked)} />
          <ActionButton path={`/surveys/${survey.id}/publish`} body={{ show_amounts: showAmounts }} check={{ kind: "survey", id: survey.id }} label={t("measure.publish")} variant="primary" onDone={reload} />
        </> : null}
      </div>}>
        <p className="muted">{t("measure.measured_on")}: {fmtDate(survey.measured_on, locale)}{survey.site_visitor_name ? ` · ${survey.site_visitor_name}` : ""}</p>
        {survey.return_reason && survey.status === "returned" ? <p className="notice mt-2">{survey.return_reason}</p> : null}
        <div className="mt-3">
          <DataTable empty={<Empty>{t("measure.no_lines")}</Empty>}
            head={[t("measure.room_name"), t("measure.work_type"), t("measure.measured_area"), t("measure.billable"), t("measure.selling_rate"), t("common.amount"), ""]}
            rows={lines.map((l) => [
              <>{l.room_name}{l.floor ? <span className="muted"> · {l.floor}</span> : null}</>,
              <>{t(`work_type.${l.work_type}`)}{l.manual_reason ? <span className="muted block">{l.manual_reason}</span> : null}</>,
              l.measured_area_sqft ? `${qty(l.measured_area_sqft)} ${t("unit.sq_ft")} / ${qty(l.measured_area_sqm)} ${t("unit.sq_m")}` : "—",
              `${qty(l.billable_quantity)} ${t(`unit.${l.basis}`)}`,
              inr(l.selling_rate),
              inr(l.amount),
              editable ? <div className={ACTIONS_ROW}>
                <Button variant="ghost" className="min-h-8 px-2 text-xs" onClick={() => setEditing(l)}>{t("common.edit")}</Button>
                <ActionButton path={`/measurement-lines/${l.id}/delete`} label={t("common.remove")} variant="ghost" confirm={t("common.confirm_remove")} onDone={reload} />
              </div> : null,
            ])} />
        </div>
        {editable ? <Button className="mt-3" onClick={() => setEditing("new")}>{t("measure.add_line")}</Button> : null}
      </Panel>
      {survey.summary && lines.length ? (
        <div className="grid gap-4 lg:grid-cols-3">
          <Metric label={t("measure.selling_total")} value={inr(survey.summary.selling_total)} />
          <Metric label={t("measure.area_priced")} value={`${qty(survey.summary.area_priced_work_sqft)} ${t("unit.sq_ft")}`} hint={t("measure.overlap_note")} />
          <Panel title={t("measure.by_room")}>
            {survey.summary.rooms.map((r) => <Line key={r.room} title={r.room} hint={t("measure.lines_n", { n: r.lines })} right={inr(r.amount)} />)}
          </Panel>
        </div>
      ) : null}
      <Modal open={editing !== null} onClose={() => setEditing(null)} title={editing === "new" ? t("measure.add_line") : t("measure.edit_line")} wide>
        {editing !== null ? <LineEditor survey={survey} line={editing === "new" ? undefined : editing} onDone={() => { setEditing(null); reload(); }} /> : null}
      </Modal>
    </>
  );
}

function NewSurvey({ project, from, onDone }: { project: TabProps["project"]; from?: Survey; onDone: (id: string) => void }) {
  const { t } = useI18n();
  const { run, busy } = useAction();
  const [f, set] = useForm({
    measured_on: "", property_area: from?.property_area ?? "", property_area_unit: from?.property_area_unit ?? "sq_ft",
    existing_conditions: from?.existing_conditions ?? "", access_notes: from?.access_notes ?? "", client_preferences: from?.client_preferences ?? "",
    budget_note: from?.budget_note ?? "", notes: "",
  });
  return (
    <form className="grid gap-3 sm:grid-cols-2" onSubmit={async (e) => {
      e.preventDefault();
      const r = await run(() => api.post<Survey>(`/projects/${project.id}/surveys`, { ...clean(f), copy_from_survey_id: from?.id ?? null }), t("saved.survey"));
      if (r) onDone(r.id);
    }}>
      <TextField label={t("measure.measured_on")} type="date" value={f.measured_on} onChange={set("measured_on")} />
      <div className="grid grid-cols-[1fr_100px] gap-2">
        <TextField label={t("measure.property_area")} type="number" min="0" step="any" value={f.property_area} onChange={set("property_area")} />
        <SelectField label={t("measure.unit")} value={f.property_area_unit} onChange={set("property_area_unit")}
          options={["sq_ft", "sq_m"].map((u) => ({ value: u, label: t(`unit.${u}`) }))} />
      </div>
      <TextArea label={t("measure.existing_conditions")} value={f.existing_conditions} onChange={set("existing_conditions")} />
      <TextArea label={t("measure.access_notes")} value={f.access_notes} onChange={set("access_notes")} />
      <TextArea label={t("measure.client_preferences")} value={f.client_preferences} onChange={set("client_preferences")} />
      <TextArea label={t("measure.budget_note")} value={f.budget_note} onChange={set("budget_note")} />
      {from ? <p className="muted sm:col-span-2">{t("measure.copy_note", { n: from.revision })}</p> : null}
      <Button type="submit" busy={busy} className="sm:col-span-2">{t("common.create")}</Button>
    </form>
  );
}

export function MeasurementsTab({ project }: TabProps) {
  const { t } = useI18n();
  const { can } = useSession();
  const list = useLoad((s) => api.get<Survey[]>(`/projects/${project.id}/surveys`, s), [project.id]);
  const linked = useSearchParams();
  const [sel, setSel] = useState<string | null>(linked.get("kind") === "survey" ? linked.get("item") : null); // from a notification
  const [creating, setCreating] = useState<"blank" | "copy" | null>(null);
  const current = sel ?? list.data?.[list.data.length - 1]?.id ?? null;
  const detail = useLoad((s) => (current ? api.get<Survey>(`/surveys/${current}`, s) : Promise.resolve(null)), [current]);
  if (list.error) return <ErrorNote error={list.error} onRetry={list.reload} />;
  if (!list.data) return <Loading />;
  const latest = list.data[list.data.length - 1];
  return (
    <div className="grid gap-4">
      <Panel title={t("measure.title")} actions={can("survey.edit", project.id) ? <div className={ACTIONS_ROW}>
        <Button variant={latest ? "secondary" : "primary"} onClick={() => setCreating("blank")}>{t("measure.new_survey")}</Button>
        {latest ? <Button onClick={() => setCreating("copy")}>{t("measure.new_revision")}</Button> : null}
      </div> : null}>
        {list.data.length === 0 ? <Empty>{t("measure.none")}</Empty> : (
          <div className="flex flex-wrap gap-1.5">
            {list.data.map((s) => (
              <button key={s.id} type="button" onClick={() => setSel(s.id)}
                className={`rounded-full border px-3 py-1 text-xs ${current === s.id ? "border-ink bg-ink text-white" : "border-line"}`}>
                {t("measure.revision", { n: s.revision })} · {t(`status.${s.status}`)}
              </button>
            ))}
          </div>
        )}
      </Panel>
      {detail.error ? <ErrorNote error={detail.error} onRetry={detail.reload} /> : detail.data ? (
        <SurveyView survey={detail.data} project={project} reload={() => { detail.reload(); list.reload(); }} />
      ) : current ? <Loading /> : null}
      <Modal open={creating !== null} onClose={() => setCreating(null)} title={creating === "copy" ? t("measure.new_revision") : t("measure.new_survey")} wide>
        {creating ? <NewSurvey project={project} from={creating === "copy" ? latest : undefined}
          onDone={(id) => { setCreating(null); setSel(id); list.reload(); }} /> : null}
      </Modal>
    </div>
  );
}
