"use client";

import { useSearchParams } from "next/navigation";
import { useState } from "react";

import { ActionButton, ACTIONS_ROW, DataTable, Grid, clean, useForm, type TabProps } from "@/components/project/common";
import { BASES, WORK_TYPES } from "@/components/project/measurements";
import { ViewButton } from "@/components/review-sheet";
import {
  Button, Empty, ErrorNote, Line, Loading, Metric, Modal, Panel, SelectField, StatusTag, TextArea, TextField, TodoTag, useAction, useLoad,
} from "@/components/ui";
import { api } from "@/lib/api";
import { fmtDateTime, inr, qty } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import { useSession } from "@/lib/session";

type ELine = {
  id: string; room: string | null; category: string; description: string; quantity: string; unit: string; material_cost_rate: string;
  labour_cost_rate: string; selling_rate: string; vendor_id: string | null; sort: number;
};
type Estimate = {
  id: string; version: number; status: string; source_survey_id: string | null; wastage_percent: string; overhead_percent: string;
  contingency_percent: string; design_fee: string; transport_cost: string; assumptions: string | null; return_reason: string | null;
  price_override_reason: string | null; approved_at: string | null; row_version: number; lines: ELine[];
  computed: Record<string, string | null | Record<string, string>>;
};
type Budget = { id: string; version: number; kind: string; status: string; total: string; reason: string | null; approved_at: string | null;
  allocations: { id: string; category: string; amount: string }[] };
type Survey = { id: string; revision: number; status: string };

function LineForm({ est, line, onDone }: { est: Estimate; line?: ELine; onDone: () => void }) {
  const { t } = useI18n();
  const { run, busy } = useAction();
  const [f, set] = useForm({
    room: line?.room ?? "", category: line?.category ?? "custom", description: line?.description ?? "", quantity: line?.quantity ?? "",
    unit: line?.unit ?? "sq_ft", material_cost_rate: line?.material_cost_rate ?? "0", labour_cost_rate: line?.labour_cost_rate ?? "0",
    selling_rate: line?.selling_rate ?? "0",
  });
  return (
    <form className="grid gap-3 sm:grid-cols-2" onSubmit={async (e) => {
      e.preventDefault();
      const body = { ...clean(f), sort: line?.sort ?? est.lines.length };
      const r = line ? await run(() => api.put(`/estimate-lines/${line.id}`, body), t("saved.line"))
        : await run(() => api.post(`/estimates/${est.id}/lines`, body), t("saved.line"));
      if (r) onDone();
    }}>
      <TextField label={t("measure.room_name")} value={f.room} onChange={set("room")} />
      <SelectField label={t("estimate.category")} value={f.category} onChange={set("category")} options={WORK_TYPES.map((w) => ({ value: w, label: t(`work_type.${w}`) }))} />
      <TextField className="sm:col-span-2" label={t("common.description")} required value={f.description} onChange={set("description")} />
      <TextField label={t("common.quantity")} type="number" min="0" step="any" required value={f.quantity} onChange={set("quantity")} />
      <SelectField label={t("common.unit")} value={f.unit} onChange={set("unit")} options={BASES.map((b) => ({ value: b, label: t(`unit.${b}`) }))} />
      <TextField label={t("estimate.material_rate")} type="number" min="0" step="0.01" value={f.material_cost_rate} onChange={set("material_cost_rate")} />
      <TextField label={t("estimate.labour_rate")} type="number" min="0" step="0.01" value={f.labour_cost_rate} onChange={set("labour_cost_rate")} />
      <TextField label={t("measure.selling_rate")} type="number" min="0" step="0.01" value={f.selling_rate} onChange={set("selling_rate")} />
      <Button type="submit" busy={busy} className="sm:col-span-2">{t("common.save")}</Button>
    </form>
  );
}

function Settings({ est, onDone }: { est: Estimate; onDone: () => void }) {
  const { t } = useI18n();
  const { run, busy } = useAction();
  const [f, set] = useForm({
    wastage_percent: est.wastage_percent, overhead_percent: est.overhead_percent, contingency_percent: est.contingency_percent,
    design_fee: est.design_fee, transport_cost: est.transport_cost, assumptions: est.assumptions ?? "", price_override_reason: est.price_override_reason ?? "",
  });
  return (
    <form className="grid gap-3 sm:grid-cols-3" onSubmit={async (e) => {
      e.preventDefault();
      if (await run(() => api.patch(`/estimates/${est.id}`, clean(f)), t("saved.estimate"))) onDone();
    }}>
      <TextField label={t("estimate.wastage")} type="number" min="0" max="100" step="0.01" value={f.wastage_percent} onChange={set("wastage_percent")} />
      <TextField label={t("estimate.overhead")} type="number" min="0" max="100" step="0.01" value={f.overhead_percent} onChange={set("overhead_percent")} />
      <TextField label={t("estimate.contingency")} type="number" min="0" max="100" step="0.01" value={f.contingency_percent} onChange={set("contingency_percent")} />
      <TextField label={t("estimate.design_fee")} type="number" min="0" step="0.01" value={f.design_fee} onChange={set("design_fee")} />
      <TextField label={t("estimate.transport")} type="number" min="0" step="0.01" value={f.transport_cost} onChange={set("transport_cost")} />
      <TextField label={t("estimate.override_reason")} value={f.price_override_reason} onChange={set("price_override_reason")} />
      <TextArea className="sm:col-span-3" label={t("estimate.assumptions")} value={f.assumptions} onChange={set("assumptions")} />
      <Button type="submit" busy={busy} className="sm:col-span-3">{t("common.save")}</Button>
    </form>
  );
}

function Budgets({ project }: TabProps) {
  const { t, locale } = useI18n();
  const { can } = useSession();
  const { run, busy } = useAction();
  const list = useLoad((s) => api.get<Budget[]>(`/projects/${project.id}/budgets`, s), [project.id]);
  const [f, set, setF] = useForm({ total: "", reason: "" });
  return (
    <Panel title={t("estimate.budgets")}>
      {list.error ? <ErrorNote error={list.error} /> : !list.data ? <Loading /> : list.data.length === 0 ? <Empty>{t("estimate.no_budget")}</Empty> :
        list.data.map((b) => (
          <Line key={b.id} title={<>{t("estimate.budget_version", { n: b.version })} · {inr(b.total)}</>}
            hint={<>{t(`budget_kind.${b.kind}`)}{b.reason ? ` · ${b.reason}` : ""}{b.approved_at ? ` · ${fmtDateTime(b.approved_at, locale)}` : ""}
              {b.allocations.length ? <span className="block">{b.allocations.map((a) => `${t(`work_type.${a.category}`)}: ${inr(a.amount)}`).join(" · ")}</span> : null}</>}
            right={<div className={ACTIONS_ROW}><StatusTag status={b.status} />
              <ViewButton of={{ kind: "budget", id: b.id }} />
              {b.status === "draft" && can("estimate.approve", project.id) ? <ActionButton path={`/budgets/${b.id}/approve`} check={{ kind: "budget", id: b.id }} label={t("common.approve")} variant="primary" onDone={list.reload} /> : null}
            </div>} />
        ))}
      {can("estimate.manage", project.id) ? (
        <form className="mt-3 grid gap-2 sm:grid-cols-[160px_1fr_auto] sm:items-end" onSubmit={async (e) => {
          e.preventDefault();
          if (await run(() => api.post(`/projects/${project.id}/budgets`, { total: f.total, reason: f.reason, allocations: {} }), t("estimate.budget_proposed"))) {
            setF({ total: "", reason: "" }); list.reload();
          }
        }}>
          <TextField label={t("estimate.revised_total")} type="number" min="1" step="0.01" required value={f.total} onChange={set("total")} />
          <TextField label={t("common.reason")} required value={f.reason} onChange={set("reason")} />
          <Button type="submit" busy={busy}>{t("estimate.propose_budget")}</Button>
        </form>
      ) : null}
    </Panel>
  );
}

export function EstimatesTab({ project, reload }: TabProps) {
  const { t } = useI18n();
  const { can } = useSession();
  const { run, busy } = useAction();
  const list = useLoad((s) => api.get<Estimate[]>(`/projects/${project.id}/estimates`, s), [project.id]);
  const surveys = useLoad((s) => api.get<Survey[]>(`/projects/${project.id}/surveys`, s).catch(() => []), [project.id]);
  const linked = useSearchParams();
  const [sel, setSel] = useState<string | null>(linked.get("kind") === "estimate" ? linked.get("item") : null); // from a notification
  const [editing, setEditing] = useState<ELine | "new" | "settings" | null>(null);
  const [source, setSource] = useState("");
  if (list.error) return <ErrorNote error={list.error} onRetry={list.reload} />;
  if (!list.data) return <Loading />;
  const est = list.data.find((e) => e.id === sel) ?? list.data[0];
  const manage = can("estimate.manage", project.id);
  const editable = est && ["draft", "returned"].includes(est.status) && manage;
  const c = est?.computed ?? {};
  const usable = (surveys.data ?? []).filter((s) => ["verified", "published"].includes(s.status));
  return (
    <div className="grid gap-4">
      <Panel title={t("estimate.title")} actions={manage ? (
        <form className="flex flex-wrap items-end gap-2" onSubmit={async (e) => {
          e.preventDefault();
          const r = await run(() => api.post<Estimate>(`/projects/${project.id}/estimates`, { source_survey_id: source || null }), t("saved.estimate_started"));
          if (r) { setSel(r.id); list.reload(); }
        }}>
          <SelectField className="w-56" label={t("estimate.from_survey")} value={source} onChange={(e) => setSource(e.target.value)} placeholder={t("estimate.blank")}
            options={usable.map((s) => ({ value: s.id, label: t("measure.revision", { n: s.revision }) }))} />
          <Button type="submit" busy={busy}>{t("estimate.new")}</Button>
        </form>
      ) : null}>
        {list.data.length === 0 ? <Empty>{t("estimate.none")}</Empty> : (
          <div className="flex flex-wrap gap-1.5">
            {list.data.map((e) => (
              <button key={e.id} type="button" onClick={() => setSel(e.id)}
                className={`rounded-full border px-3 py-1 text-xs ${est?.id === e.id ? "border-ink bg-ink text-white" : "border-line"}`}>
                v{e.version} · {t(`status.${e.status}`)}
              </button>
            ))}
          </div>
        )}
      </Panel>
      {est ? <>
        <Grid cols={4}>
          <Metric label={t("estimate.total_cost")} value={inr(c.total_cost as string)} />
          <Metric label={t("estimate.sales_pre_tax")} value={inr(c.sales_pre_tax as string)} />
          <Metric label={t("estimate.gross_profit")} value={inr(c.gross_profit as string)} />
          <Metric label={t("estimate.margin")} value={c.margin_percent ? `${c.margin_percent}%` : "—"} hint={c.markup_percent ? t("estimate.markup", { pct: c.markup_percent as string }) : undefined} />
        </Grid>
        <Panel title={<><TodoTag id={est.id} />{`v${est.version}`}</>} actions={<div className={ACTIONS_ROW}>
          <StatusTag status={est.status} />
          <ViewButton of={{ kind: "estimate", id: est.id }} />
          {editable ? <Button variant="secondary" className="min-h-8 px-2.5 text-xs" onClick={() => setEditing("settings")}>{t("estimate.settings")}</Button> : null}
          {editable && est.lines.length ? <ActionButton path={`/estimates/${est.id}/submit`} check={{ kind: "estimate", id: est.id }} label={t("common.submit_for_review")} variant="primary" onDone={list.reload} /> : null}
          {est.status === "submitted" && can("estimate.approve", project.id) ? <>
            <ActionButton path={`/estimates/${est.id}/approve`} check={{ kind: "estimate", id: est.id }} label={t("common.approve")} variant="primary" onDone={() => { list.reload(); reload(); }} />
            <ActionButton path={`/estimates/${est.id}/return`} label={t("common.return")} reason={t("common.reason")} onDone={list.reload} />
          </> : null}
          {["approved", "returned"].includes(est.status) && manage ? <ActionButton path={`/estimates/${est.id}/revise`} label={t("estimate.revise")} onDone={list.reload} /> : null}
        </div>}>
          {est.return_reason && est.status === "returned" ? <p className="notice mb-2">{est.return_reason}</p> : null}
          <DataTable empty={<Empty>{t("estimate.no_lines")}</Empty>}
            head={[t("measure.room_name"), t("common.description"), t("common.quantity"), t("estimate.material_rate"), t("estimate.labour_rate"), t("measure.selling_rate"), ""]}
            rows={est.lines.map((l) => [l.room ?? "—", <>{l.description}<span className="muted block">{t(`work_type.${l.category}`)}</span></>,
              `${qty(l.quantity)} ${t(`unit.${l.unit}`)}`, inr(l.material_cost_rate), inr(l.labour_cost_rate), inr(l.selling_rate),
              editable ? <div className={ACTIONS_ROW}>
                <Button variant="ghost" className="min-h-8 px-2 text-xs" onClick={() => setEditing(l)}>{t("common.edit")}</Button>
                <ActionButton path={`/estimate-lines/${l.id}/delete`} label={t("common.remove")} confirm={t("common.confirm_remove")} variant="ghost" onDone={list.reload} />
              </div> : null])} />
          {editable ? <Button className="mt-3" onClick={() => setEditing("new")}>{t("estimate.add_line")}</Button> : null}
          <div className="mt-3 grid gap-1 text-[13px] sm:grid-cols-3">
            {(["material_cost", "labour_cost", "wastage", "transport", "overhead", "contingency", "design_fee"] as const).map((k) => (
              <span key={k}>{t(`estimate.c_${k}`)}: <b>{inr(c[k] as string)}</b></span>))}
          </div>
          <p className="muted mt-2">{t("estimate.formula_note")}</p>
        </Panel>
      </> : null}
      {can("costing.view", project.id) ? <Budgets project={project} reload={reload} /> : null}
      <Modal open={editing !== null} onClose={() => setEditing(null)} wide
        title={editing === "settings" ? t("estimate.settings") : editing === "new" ? t("estimate.add_line") : t("common.edit")}>
        {est && editing === "settings" ? <Settings est={est} onDone={() => { setEditing(null); list.reload(); }} /> :
          est && editing !== null ? <LineForm est={est} line={editing === "new" ? undefined : (editing as ELine)} onDone={() => { setEditing(null); list.reload(); }} /> : null}
      </Modal>
    </div>
  );
}
