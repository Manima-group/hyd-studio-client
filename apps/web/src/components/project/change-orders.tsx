"use client";

import { useState } from "react";

import { ActionButton, ACTIONS_ROW, DataTable, MediaUploader, type Media, type TabProps } from "@/components/project/common";
import { ViewButton } from "@/components/review-sheet";
import {
  Button, Empty, ErrorNote, Loading, Modal, Panel, SelectField, StatusTag, TextArea, TextField, TodoTag, useAction, useLoad,
} from "@/components/ui";
import { api } from "@/lib/api";
import { inr, qty } from "@/lib/format";
import { useTaxRates } from "@/lib/hooks";
import { useI18n } from "@/lib/i18n";
import { useSession } from "@/lib/session";

type COLine = { id?: string; description: string; unit: string; quantity: string; rate: string; cost_rate?: string; tax_rate_id: string | null };
type CO = {
  id: string; number: string; title: string; description: string | null; kind: string; status: string; net_impact: string; tax_impact: string;
  cost_impact?: string; total_impact: string; schedule_impact_days: number; owner_note: string | null; client_note: string | null;
  lines: COLine[]; media_ids: string[]; requested_by: string; estimated_by: string | null;
};
const blank = (): COLine => ({ description: "", unit: "nos", quantity: "1", rate: "0", cost_rate: "0", tax_rate_id: null });

function COForm({ project, co, onDone }: { project: TabProps["project"]; co?: CO; onDone: () => void }) {
  const { t } = useI18n();
  const taxes = useTaxRates();
  const { run, busy } = useAction();
  const [title, setTitle] = useState(co?.title ?? "");
  const [description, setDescription] = useState(co?.description ?? "");
  const [kind, setKind] = useState(co?.kind ?? "addition");
  const [days, setDays] = useState(String(co?.schedule_impact_days ?? 0));
  const [lines, setLines] = useState<COLine[]>(co?.lines.length ? co.lines.map((l) => ({ ...l, cost_rate: l.cost_rate ?? "0" })) : [blank()]);
  const [media, setMedia] = useState<Media[]>([]);
  const setLine = (i: number, k: keyof COLine, v: string) => setLines(lines.map((l, j) => (j === i ? { ...l, [k]: v || (k === "tax_rate_id" ? null : v) } : l)));
  return (
    <form className="grid gap-3" onSubmit={async (e) => {
      e.preventDefault();
      const body = { title, description: description || null, kind, schedule_impact_days: Number(days || 0),
        lines: lines.filter((l) => l.description).map(({ id: _id, ...l }) => l), media_ids: [...(co?.media_ids ?? []), ...media.map((m) => m.id)] };
      const r = co ? await run(() => api.post(`/change-orders/${co.id}/estimate`, body), t("co.estimated"))
        : await run(() => api.post(`/projects/${project.id}/change-orders`, body), t("co.requested"));
      if (r) onDone();
    }}>
      <div className="grid gap-3 sm:grid-cols-[1fr_160px_140px]">
        <TextField label={t("co.title_field")} required value={title} onChange={(e) => setTitle(e.target.value)} />
        <SelectField label={t("co.kind")} value={kind} onChange={(e) => setKind(e.target.value)} options={["addition", "reduction"].map((k) => ({ value: k, label: t(`co.${k}`) }))} />
        <TextField label={t("co.schedule_days")} type="number" value={days} onChange={(e) => setDays(e.target.value)} />
      </div>
      <TextArea label={t("common.description")} value={description} onChange={(e) => setDescription(e.target.value)} />
      <fieldset className="rounded-lg border border-line p-3">
        <legend className="field-label px-1">{t("co.lines")}</legend>
        {lines.map((l, i) => (
          <div key={i} className="mb-2 grid grid-cols-2 gap-2 sm:grid-cols-[1fr_70px_80px_100px_100px_150px_auto] sm:items-end">
            <TextField label={t("common.description")} value={l.description} onChange={(e) => setLine(i, "description", e.target.value)} />
            <TextField label={t("common.unit")} value={l.unit} onChange={(e) => setLine(i, "unit", e.target.value)} />
            <TextField label={t("common.quantity")} type="number" min="0" step="any" value={l.quantity} onChange={(e) => setLine(i, "quantity", e.target.value)} />
            <TextField label={t("common.rate")} type="number" min="0" step="0.01" value={l.rate} onChange={(e) => setLine(i, "rate", e.target.value)} />
            <TextField label={t("measure.cost_rate")} type="number" min="0" step="0.01" value={l.cost_rate ?? "0"} onChange={(e) => setLine(i, "cost_rate", e.target.value)} />
            <SelectField label={t("common.tax")} value={l.tax_rate_id ?? ""} onChange={(e) => setLine(i, "tax_rate_id", e.target.value)} placeholder={t("common.none")}
              options={taxes.map((x) => ({ value: x.id, label: x.name }))} />
            <Button variant="ghost" className="min-h-8 px-2 text-xs" disabled={lines.length === 1} onClick={() => setLines(lines.filter((_, j) => j !== i))}>{t("common.remove")}</Button>
          </div>
        ))}
        <Button variant="secondary" className="min-h-8 px-2.5 text-xs" onClick={() => setLines([...lines, blank()])}>{t("common.add_line")}</Button>
      </fieldset>
      <MediaUploader projectId={project.id} kind="evidence" label={t("co.attach")} onUploaded={(m) => setMedia([...media, ...m])} />
      <Button type="submit" busy={busy}>{co ? t("co.save_estimate") : t("co.request")}</Button>
    </form>
  );
}

function OfflineDecision({ co, projectId, onDone }: { co: CO; projectId: string; onDone: () => void }) {
  const { t } = useI18n();
  const { run, busy } = useAction();
  const [decision, setDecision] = useState("approve");
  const [note, setNote] = useState("");
  const [evidence, setEvidence] = useState<Media | null>(null);
  return (
    <form className="grid gap-3" onSubmit={async (e) => {
      e.preventDefault();
      if (await run(() => api.post(`/change-orders/${co.id}/record-client-decision`, { decision, note: note || null, evidence_media_id: evidence?.id }), t("saved.client_decision"))) onDone();
    }}>
      <p className="muted">{t("co.offline_hint")}</p>
      <SelectField label={t("co.client_decision")} value={decision} onChange={(e) => setDecision(e.target.value)}
        options={[{ value: "approve", label: t("common.approve") }, { value: "decline", label: t("co.decline") }]} />
      <TextArea label={t("common.note")} value={note} onChange={(e) => setNote(e.target.value)} />
      <MediaUploader projectId={projectId} kind="evidence" multiple={false} label={t("co.evidence")} onUploaded={(m) => setEvidence(m[0])} />
      {evidence ? <p className="muted">{evidence.original_name}</p> : null}
      <Button type="submit" busy={busy} disabled={!evidence}>{t("common.save")}</Button>
    </form>
  );
}

export function ChangeOrdersTab({ project, reload }: TabProps) {
  const { t } = useI18n();
  const { can } = useSession();
  const list = useLoad((s) => api.get<CO[]>(`/projects/${project.id}/change-orders`, s), [project.id]);
  const [form, setForm] = useState<CO | "new" | null>(null);
  const [offline, setOffline] = useState<CO | null>(null);
  const approve = can("changeorder.approve", project.id);
  const request = can("changeorder.request", project.id);
  if (list.error) return <ErrorNote error={list.error} onRetry={list.reload} />;
  if (!list.data) return <Loading />;
  const done = () => { setForm(null); setOffline(null); list.reload(); reload(); };
  return (
    <div className="grid gap-4">
      <Panel title={t("co.title")} actions={request && project.accepted_quotation_version_id ? <Button onClick={() => setForm("new")}>{t("co.new")}</Button> : null}>
        {!project.accepted_quotation_version_id ? <p className="notice mb-2">{t("co.no_contract")}</p> : null}
        {list.data.length === 0 ? <Empty>{t("co.none")}</Empty> : list.data.map((co) => (
          <div key={co.id} data-todo-row className="border-b border-line py-3 last:border-b-0">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <strong><TodoTag id={co.id} />{co.number} · {co.title} <span className="muted">({t(`co.${co.kind}`)})</span></strong>
              <div className={ACTIONS_ROW}>
                <StatusTag status={co.status} />
                <ViewButton of={{ kind: "change_order", id: co.id }} />
                {["requested", "owner_returned"].includes(co.status) && request ? <Button variant="secondary" className="min-h-8 px-2.5 text-xs" onClick={() => setForm(co)}>{t("co.estimate_impact")}</Button> : null}
                {co.status === "impact_estimated" && approve ? <>
                  <ActionButton path={`/change-orders/${co.id}/owner-decision`} body={{ decision: "approve" }} check={{ kind: "change_order", id: co.id }} label={t("common.approve")} variant="primary" onDone={done} />
                  <ActionButton path={`/change-orders/${co.id}/owner-decision`} body={{ decision: "return" }} reasonKey="note" reason={t("common.note")} label={t("common.return")} onDone={done} />
                </> : null}
                {co.status === "owner_approved" && approve ? <Button variant="secondary" className="min-h-8 px-2.5 text-xs" onClick={() => setOffline(co)}>{t("co.record_offline")}</Button> : null}
                {co.status === "client_approved" && approve ? <ActionButton path={`/change-orders/${co.id}/apply`} label={t("co.apply")} variant="primary" onDone={done} /> : null}
              </div>
            </div>
            {co.description ? <p className="muted mt-1">{co.description}</p> : null}
            <p className="mt-1 text-[13px]">{t("co.impact")}: <b>{inr(co.total_impact)}</b> ({t("common.net")} {inr(co.net_impact)} + {t("common.tax")} {inr(co.tax_impact)})
              {co.cost_impact !== undefined ? <> · {t("co.cost_impact")}: {inr(co.cost_impact)}</> : null} · {t("co.schedule_impact", { n: co.schedule_impact_days })}</p>
            {co.owner_note ? <p className="muted">{t("co.owner_note")}: {co.owner_note}</p> : null}
            {co.client_note ? <p className="muted">{t("co.client_note")}: {co.client_note}</p> : null}
            {co.status === "owner_approved" ? <p className="muted">{t("co.awaiting_client")}</p> : null}
            {co.lines.length ? <div className="mt-2"><DataTable head={[t("common.description"), t("common.quantity"), t("common.rate")]}
              rows={co.lines.map((l) => [l.description, `${qty(l.quantity)} ${l.unit}`, inr(l.rate)])} /></div> : null}
          </div>
        ))}
      </Panel>
      <Modal open={form !== null} onClose={() => setForm(null)} title={form === "new" ? t("co.new") : t("co.estimate_impact")} wide>
        {form !== null ? <COForm project={project} co={form === "new" ? undefined : form} onDone={done} /> : null}
      </Modal>
      <Modal open={offline !== null} onClose={() => setOffline(null)} title={t("co.record_offline")}>
        {offline ? <OfflineDecision co={offline} projectId={project.id} onDone={done} /> : null}
      </Modal>
    </div>
  );
}
