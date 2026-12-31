"use client";

import { MessageSquare } from "lucide-react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useEffect, useId, useState } from "react";

import { ActionButton, ACTIONS_ROW, DataTable, MediaUploader, clean, useForm, type Media, type TabProps } from "@/components/project/common";
import { BillingFields, useBilling } from "@/components/billing";
import { LeadDetails } from "@/components/lead-details";
import { PriceSummary, type Totals } from "@/components/price-summary";
import { ViewButton } from "@/components/review-sheet";
import { TermsPicker, type Term } from "@/components/terms-picker";
import {
  Button, Check, Empty, ErrorNote, Line, Loading, Modal, Panel, SelectField, StatusTag, TextArea, TextField, TodoTag, useAction, useLoad,
} from "@/components/ui";
import { api } from "@/lib/api";
import { fmtDate, fmtDateTime, inr, qty } from "@/lib/format";
import { useTaxRates } from "@/lib/hooks";
import { LOCALES, useI18n } from "@/lib/i18n";
import { useSession } from "@/lib/session";

type QLine = {
  id?: string; group_name: string; description: string; specification: string | null; brand: string | null; dimensions: string | null;
  unit: string; quantity: string; rate: string; discount_percent: string; tax_rate_id: string | null;
  source_measurement_line_id: string | null; is_package: boolean; computed?: Record<string, string>; unit_label?: string;
};
type Milestone = { label: string; percent: string | null; amount: string | null; due_note: string | null; due_date: string | null };
type Response = {
  id: string; action: string; note: string | null; proposed_total: string | null; requested_discount_percent: string | null; referenced_line_ids: string[]; created_at: string;
  handled_at: string | null; staff_reply: string | null; recorded_by: string | null;
};
export type QVersion = {
  intro: string | null; terms_list: Term[]; default_tax_rate_id: string | null;
  id: string; quotation_id: string; number: string; title: string; revision: number; status: string; status_reason: string | null;
  buyer: Record<string, string | null>; seller: Record<string, string | null>; site_label: string | null; quote_date: string | null;
  valid_until: string | null; timeline_text: string | null; tax_mode: string; no_tax_reason: string | null; show_tax_summary: boolean;
  discount_percent: string; discount_amount: string; fees: string; fees_label: string | null; terms: string | null; exclusions: string | null;
  warranty_text: string | null; notes: string | null; locale: string; pricing_mode: string; has_pdf: boolean; issued_at: string | null;
  accepted_at: string | null; row_version: number; responses: Response[];
  snapshot: { lines: QLine[]; milestones: Milestone[]; totals: Totals; warnings?: string[] };
};
type Series = { id: string; number: string; title: string; versions: { id: string; revision: number; status: string; total: string | null; issued_at: string | null; valid_until: string | null }[] };
export type QuoteRequest = Response & {
  number: string; revision: number; version_status: string; version_id: string; project_id: string; project_code: string; client_name: string;
  total: string | null; current_discount_percent: string | null; can_revise: boolean;
};
type Terms = { id: string; name: string; locale: string; status: string };
type Survey = { id: string; revision: number; status: string };

const toLine = (l: QLine): QLine => ({
  group_name: l.group_name ?? "General", description: l.description, specification: l.specification ?? null, brand: l.brand ?? null,
  dimensions: l.dimensions ?? null, unit: l.unit, quantity: String(Number(l.quantity)), rate: String(Number(l.rate)), discount_percent: String(Number(l.discount_percent ?? 0)),
  tax_rate_id: l.tax_rate_id ?? null, source_measurement_line_id: l.source_measurement_line_id ?? null,
  is_package: Boolean(l.is_package),
});

function HeaderForm({ v, onDone }: { v: QVersion; onDone: () => void }) {
  const { t } = useI18n();
  const taxes = useTaxRates();
  const { run, busy, fieldErrors } = useAction();
  const [f, set] = useForm({
    buyer_name: v.buyer?.name ?? "", buyer_phone: v.buyer?.phone ?? "", buyer_email: v.buyer?.email ?? "", buyer_gstin: v.buyer?.gstin ?? "",
    buyer_address: v.buyer?.address ?? "", site_label: v.site_label ?? "", quote_date: v.quote_date ?? "", valid_until: v.valid_until ?? "",
    timeline_text: v.timeline_text ?? "", show_tax_summary: v.show_tax_summary,
    discount_percent: v.discount_percent, discount_amount: v.discount_amount, fees: v.fees, fees_label: v.fees_label ?? "", fee_tax_rate_id: "",
    terms: v.terms ?? "", exclusions: v.exclusions ?? "", warranty_text: v.warranty_text ?? "", notes: v.notes ?? "", locale: v.locale,
  });
  return (
    <form className="grid gap-3 sm:grid-cols-2" onSubmit={async (e) => {
      e.preventDefault();
      const { buyer_name, buyer_phone, buyer_email, buyer_gstin, buyer_address, fee_tax_rate_id, ...rest } = f;
      const body = {
        ...clean(rest), buyer: { name: buyer_name, phone: buyer_phone || null, email: buyer_email || null, gstin: buyer_gstin || null, address: buyer_address || null },
        ...(fee_tax_rate_id ? { fee_tax_rate_id } : {}), row_version: v.row_version,
      };
      if (await run(() => api.patch(`/quotation-versions/${v.id}`, body), t("saved.quotation"))) onDone();
    }}>
      <TextField label={t("quote.buyer_name")} required value={f.buyer_name} onChange={set("buyer_name")} error={fieldErrors["buyer.name"]} />
      <TextField label={t("common.phone")} value={f.buyer_phone} onChange={set("buyer_phone")} />
      <TextField label={t("common.email")} type="email" value={f.buyer_email} onChange={set("buyer_email")} />
      <TextField label={t("common.gstin")} value={f.buyer_gstin} onChange={set("buyer_gstin")} />
      <TextField className="sm:col-span-2" label={t("quote.buyer_address")} value={f.buyer_address} onChange={set("buyer_address")} />
      <TextField className="sm:col-span-2" label={t("quote.site")} value={f.site_label} onChange={set("site_label")} />
      <TextField label={t("quote.date")} type="date" value={f.quote_date} onChange={set("quote_date")} />
      <TextField label={t("quote.valid_until")} type="date" value={f.valid_until} onChange={set("valid_until")} error={fieldErrors.valid_until} />
      <TextField label={t("quote.discount_percent")} type="number" min="0" max="100" step="0.01" value={f.discount_percent} onChange={set("discount_percent")} />
      <TextField label={t("quote.discount_amount")} type="number" min="0" step="0.01" value={f.discount_amount} onChange={set("discount_amount")} />
      <TextField label={t("quote.fees")} type="number" min="0" step="0.01" value={f.fees} onChange={set("fees")} />
      <TextField label={t("quote.fees_label")} value={f.fees_label} onChange={set("fees_label")} />
      {v.tax_mode === "none" ? null : <><SelectField label={t("quote.fee_tax")} value={f.fee_tax_rate_id} onChange={set("fee_tax_rate_id")} placeholder={t("common.unchanged")}
        options={taxes.map((x) => ({ value: x.id, label: x.name }))} />
      <Check label={t("quote.show_tax_summary")} checked={Boolean(f.show_tax_summary)} onChange={set("show_tax_summary")} /></>}
      <SelectField label={t("common.language")} value={f.locale} onChange={set("locale")} options={LOCALES.map((l) => ({ value: l.code, label: l.label }))} />
      <TextArea className="sm:col-span-2" label={t("quote.timeline")} value={f.timeline_text} onChange={set("timeline_text")} />
      {v.terms ? <TextArea className="sm:col-span-2" label={t("quote.terms_more")} rows={5} value={f.terms} onChange={set("terms")} /> : null}
      <TextArea label={t("quote.exclusions")} value={f.exclusions} onChange={set("exclusions")} />
      <TextArea label={t("quote.warranty")} value={f.warranty_text} onChange={set("warranty_text")} />
      <TextArea className="sm:col-span-2" label={t("quote.notes")} value={f.notes} onChange={set("notes")} />
      <Button type="submit" busy={busy} className="sm:col-span-2">{t("common.save")}</Button>
    </form>
  );
}

/** The lines, room by room. A room can be split into as many separately priced parts as needed. */
function LinesEditor({ v, onDone }: { v: QVersion; onDone: () => void }) {
  const { t } = useI18n();
  const taxes = useTaxRates();
  const { run, busy } = useAction();
  const [lines, setLines] = useState<QLine[]>(v.snapshot.lines.map(toLine));
  const names = useId();
  const blank = (group: string, like?: QLine): QLine => ({ group_name: group, description: "", specification: null, brand: null, dimensions: like?.dimensions ?? null,
    unit: like?.unit ?? "nos", quantity: like?.quantity ?? "1", rate: "0", discount_percent: "0", tax_rate_id: like ? like.tax_rate_id : (v.default_tax_rate_id ?? taxes[0]?.id ?? null),
    source_measurement_line_id: null, is_package: false });
  const set = (i: number, k: keyof QLine, val: string | null) => setLines(lines.map((l, j) => (j === i ? { ...l, [k]: val } : l)));
  // A room is a run of lines with one name.
  const rooms: { name: string; at: number[] }[] = [];
  lines.forEach((l, i) => { const last = rooms[rooms.length - 1]; if (last?.name === l.group_name) last.at.push(i); else rooms.push({ name: l.group_name, at: [i] }); });
  const move = (i: number, d: number) => {
    const j = i + d;
    if (j < 0 || j >= lines.length) return;
    const next = [...lines];
    [next[i], next[j]] = [next[j], next[i]];
    setLines(next);
  };
  const insert = (at: number, l: QLine) => setLines([...lines.slice(0, at), l, ...lines.slice(at)]);
  const amount = (l: QLine) => Number(l.quantity) * Number(l.rate) * (1 - Number(l.discount_percent) / 100) || 0;
  return (
    <div className="grid gap-4">
      <p className="muted">{t("quote.parts_hint")}</p>
      <datalist id={names}>{t("quote.part_names").split(", ").map((x) => <option key={x} value={x} />)}</datalist>
      {rooms.map((room) => (
        <section key={room.at[0]} aria-label={room.name} className="grid gap-2 rounded-lg border border-line p-2.5">
          <TextField label={t("quote.group")} required value={room.name} onChange={(e) => setLines(lines.map((l, j) => (room.at.includes(j) ? { ...l, group_name: e.target.value } : l)))} />
          {room.at.map((i) => { const l = lines[i]; return (
            <div key={i} className="grid grid-cols-2 gap-2 border-t border-line pt-2 sm:grid-cols-6">
              <TextField className="col-span-2 sm:col-span-3" label={t("quote.part")} list={names} required value={l.description} onChange={(e) => set(i, "description", e.target.value)} />
              <TextField label={t("quote.dimensions")} value={l.dimensions ?? ""} onChange={(e) => set(i, "dimensions", e.target.value || null)} />
              <TextField label={t("common.quantity")} type="number" min="0" step="any" required value={l.quantity} onChange={(e) => set(i, "quantity", e.target.value)} />
              <TextField label={t("common.unit")} required value={l.unit} onChange={(e) => set(i, "unit", e.target.value)} />
              <TextField label={t("common.rate")} type="number" min="0" step="0.01" required value={l.rate} onChange={(e) => set(i, "rate", e.target.value)} />
              <TextField label={t("quote.line_discount")} type="number" min="0" max="100" step="0.01" value={l.discount_percent} onChange={(e) => set(i, "discount_percent", e.target.value)} />
              <SelectField label={t("common.tax")} value={l.tax_rate_id ?? ""} onChange={(e) => set(i, "tax_rate_id", e.target.value || null)} placeholder={t("common.none")}
                options={taxes.map((x) => ({ value: x.id, label: x.name }))} />
              <TextField label={t("quote.brand")} value={l.brand ?? ""} onChange={(e) => set(i, "brand", e.target.value || null)} />
              <TextField className="col-span-2" label={t("measure.specification")} value={l.specification ?? ""} onChange={(e) => set(i, "specification", e.target.value || null)} />
              <div className="col-span-2 flex flex-wrap items-center gap-1.5 sm:col-span-6">
                <Button variant="ghost" className="min-h-8 px-2 text-xs" onClick={() => move(i, -1)} aria-label={t("common.move_up")}>↑</Button>
                <Button variant="ghost" className="min-h-8 px-2 text-xs" onClick={() => move(i, 1)} aria-label={t("common.move_down")}>↓</Button>
                <Button variant="ghost" className="min-h-8 px-2 text-xs" onClick={() => setLines(lines.filter((_, j) => j !== i))}>{t("common.remove")}</Button>
                <strong className="ml-auto text-[13px]">{inr(amount(l))}</strong>
              </div>
            </div>
          ); })}
          <div className="flex flex-wrap items-center justify-between gap-2 border-t border-line pt-2">
            <Button variant="secondary" className="min-h-8 px-2.5 text-xs" onClick={() => insert(room.at[room.at.length - 1] + 1, blank(room.name, lines[room.at[0]]))}
              aria-label={`${t("quote.add_part")}: ${room.name}`}>{t("quote.add_part")}</Button>
            <span className="text-[13px]">{t("quote.section_total", { name: room.name })}: <strong>{inr(room.at.reduce((a, i) => a + amount(lines[i]), 0))}</strong></span>
          </div>
        </section>
      ))}
      <div className={ACTIONS_ROW}>
        <Button variant="secondary" onClick={() => {
          let name = t("quote.new_room");
          for (let n = 2; rooms.some((x) => x.name === name); n++) name = `${t("quote.new_room")} ${n}`;
          setLines([...lines, blank(name)]);
        }}>{t("quote.add_room")}</Button>
        <Button busy={busy} onClick={async () => {
          if (await run(() => api.put(`/quotation-versions/${v.id}/lines`, { lines, row_version: v.row_version }), t("saved.quotation"))) onDone();
        }}>{t("quote.save_lines")}</Button>
      </div>
    </div>
  );
}

function PackageForm({ v, onDone }: { v: QVersion; onDone: () => void }) {
  const { t } = useI18n();
  const taxes = useTaxRates();
  const { run, busy } = useAction();
  const [f, set] = useForm({ area: "", unit: "sq_ft", rate: "", description: "", tax_rate_id: "" });
  useEffect(() => { if (!f.tax_rate_id && taxes[0]) set("tax_rate_id")({ target: { value: v.default_tax_rate_id ?? taxes[0].id } }); }, [taxes]); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <form className="grid gap-3 sm:grid-cols-2" onSubmit={async (e) => {
      e.preventDefault();
      if (await run(() => api.post(`/quotation-versions/${v.id}/package`, clean(f)), t("saved.quotation"))) onDone();
    }}>
      <p className="muted sm:col-span-2">{t("quote.package_hint")}</p>
      <TextField label={t("quote.area")} type="number" min="0" step="any" required value={f.area} onChange={set("area")} />
      <SelectField label={t("common.unit")} value={f.unit} onChange={set("unit")} options={["sq_ft", "sq_m"].map((u) => ({ value: u, label: t(`unit.${u}`) }))} />
      <TextField label={t("quote.rate_per_unit")} type="number" min="0" step="0.01" required value={f.rate} onChange={set("rate")} />
      <SelectField label={t("common.tax")} value={f.tax_rate_id} onChange={set("tax_rate_id")} placeholder={t("common.none")} options={taxes.map((x) => ({ value: x.id, label: x.name }))} />
      <TextArea className="sm:col-span-2" label={t("common.description")} required value={f.description} onChange={set("description")} />
      <Button type="submit" busy={busy} className="sm:col-span-2">{t("common.save")}</Button>
    </form>
  );
}

function ImportForm({ v, projectId, onDone }: { v: QVersion; projectId: string; onDone: () => void }) {
  const { t } = useI18n();
  const { run, busy } = useAction();
  const surveys = useLoad((s) => api.get<Survey[]>(`/projects/${projectId}/surveys`, s), [projectId]);
  const [sid, setSid] = useState("");
  const [mode, setMode] = useState("replace");
  const usable = (surveys.data ?? []).filter((s) => ["verified", "published"].includes(s.status));
  return (
    <form className="grid gap-3" onSubmit={async (e) => {
      e.preventDefault();
      if (await run(() => api.post(`/quotation-versions/${v.id}/import-boq`, { survey_id: sid, mode }), t("quote.imported"))) onDone();
    }}>
      {usable.length === 0 ? <Empty>{t("quote.no_verified_survey")}</Empty> : <>
        <SelectField label={t("quote.survey")} required value={sid} onChange={(e) => setSid(e.target.value)} placeholder={t("common.choose")}
          options={usable.map((s) => ({ value: s.id, label: t("measure.revision", { n: s.revision }) }))} />
        <SelectField label={t("quote.import_mode")} value={mode} onChange={(e) => setMode(e.target.value)}
          options={["replace", "append"].map((m) => ({ value: m, label: t(`quote.mode_${m}`) }))} />
        <Button type="submit" busy={busy}>{t("quote.import")}</Button>
      </>}
    </form>
  );
}

/** With or without GST, and in which payments. The invoices change with it. */
function BillingForm({ v, onDone }: { v: QVersion; onDone: () => void }) {
  const { t } = useI18n();
  const { run, busy } = useAction();
  const state = useBilling({ gst: v.tax_mode !== "none", prices_include_gst: v.tax_mode === "inclusive", no_tax_reason: v.no_tax_reason ?? "",
    milestones: v.snapshot.milestones.map(({ label, percent, amount, due_note, due_date }) => ({ label, percent: percent && String(Number(percent)), amount, due_note, due_date })) });
  return (
    <form className="grid gap-4" onSubmit={async (e) => {
      e.preventDefault();
      if (await run(() => api.put(`/quotation-versions/${v.id}/billing`, { ...state.body, row_version: v.row_version }), t("saved.quotation"))) onDone();
    }}>
      <BillingFields state={state} total={Number(v.snapshot.totals.total) || undefined} />
      <Button type="submit" busy={busy} disabled={!state.ok}>{t("common.save")}</Button>
    </form>
  );
}

/** The opening text and the ticked terms and conditions of this quotation. */
function TermsForm({ v, onDone }: { v: QVersion; onDone: () => void }) {
  const { t } = useI18n();
  const { run, busy } = useAction();
  const [intro, setIntro] = useState(v.intro ?? "");
  const [terms, setTerms] = useState(v.terms_list);
  return (
    <form className="grid gap-4" onSubmit={async (e) => {
      e.preventDefault();
      if (await run(() => api.patch(`/quotation-versions/${v.id}`, { intro: intro.trim() || null, terms_list: terms, row_version: v.row_version }), t("saved.quotation"))) onDone();
    }}>
      <TermsPicker value={terms} onChange={setTerms} locale={v.locale} />
      <TextArea label={t("quote.intro")} hint={t("quote.intro_hint")} maxLength={4000} value={intro} onChange={(e) => setIntro(e.target.value)} />
      <Button type="submit" busy={busy}>{t("common.save")}</Button>
    </form>
  );
}

type VersionInvoice = { id: string; number: string | null; label: string; status: string; percent: string | null; tax: string; total: string; ready: boolean; due_date: string | null };

/** The invoices that came with this quotation, or its payment split where there are none. */
function Payments({ v, project, onEdit }: { v: QVersion; project: TabProps["project"]; onEdit?: () => void }) {
  const { t, locale } = useI18n();
  const { canAny } = useSession();
  const res = useLoad((s) => api.get<VersionInvoice[]>(`/quotation-versions/${v.id}/invoices`, s), [v.id, v.row_version]);
  const pdf = canAny(["invoices.manage", "finance.view", "payments.record", "payments.verify"], project.id);
  const follows = ["draft", "review", "issued", "correction_requested", "new_requested"].includes(v.status);
  return (
    <Panel title={t("billing.title")} actions={<>
        {pdf && res.data?.length ? <Link className="btn-ghost min-h-8 px-2 text-xs" href={`/invoices?q=${encodeURIComponent(v.number)}`}>{t("invoices.open_all")}</Link> : null}
        {onEdit ? <Button variant="secondary" className="min-h-8 px-2.5 text-xs" onClick={onEdit}>{t("common.edit")}</Button> : null}</>}
      sub={res.data?.length ? t(follows ? "billing.follows" : "billing.sent_from_finance") : undefined}>
      {res.error ? <ErrorNote error={res.error} onRetry={res.reload} /> : !res.data ? <Loading /> : res.data.length ? res.data.map((i) => (
        <Line key={i.id} item={i.id} title={i.number ? `${i.number} · ${i.label}` : i.label}
          hint={[i.percent ? `${Number(i.percent)}%` : null, Number(i.tax) ? t("billing.with_gst", { amount: inr(i.tax) }) : t("billing.without_gst"),
            i.due_date ? `${t("common.due_date")}: ${fmtDate(i.due_date, locale)}` : null].filter(Boolean).join(" · ")}
          right={<div className={ACTIONS_ROW}><b className="text-[13px] tabular-nums">{inr(i.total)}</b><StatusTag status={i.status} />
            {pdf ? <a className="btn-ghost min-h-8 px-2 text-xs" aria-label={`${t("common.pdf")}: ${i.label}`} href={`/api/v1/invoices/${i.id}/pdf?inline=true`} target="_blank" rel="noreferrer">{t("common.pdf")}</a> : null}</div>} />
      )) : v.snapshot.milestones.length === 0 ? <Empty>{t("quote.no_milestones")}</Empty> : v.snapshot.milestones.map((m, i) => (
        <Line key={i} title={m.label} hint={[m.due_note, m.due_date ? fmtDate(m.due_date, locale) : null].filter(Boolean).join(" · ")} right={m.percent ? `${Number(m.percent)}%` : inr(m.amount)} />
      ))}
    </Panel>
  );
}

function OfflineAcceptance({ v, projectId, onDone }: { v: QVersion; projectId: string; onDone: () => void }) {
  const { t } = useI18n();
  const { run, busy } = useAction();
  const [evidence, setEvidence] = useState<Media | null>(null);
  const [note, setNote] = useState("");
  return (
    <form className="grid gap-3" onSubmit={async (e) => {
      e.preventDefault();
      if (await run(() => api.post(`/quotation-versions/${v.id}/record-acceptance`, { evidence_media_id: evidence?.id, note: note || null, row_version: v.row_version }),
        t("quote.acceptance_recorded"))) onDone();
    }}>
      <p className="muted">{t("quote.offline_hint")}</p>
      <MediaUploader projectId={projectId} kind="evidence" multiple={false} label={t("quote.signed_copy")} onUploaded={(m) => setEvidence(m[0])} />
      {evidence ? <p className="muted">{evidence.original_name}</p> : null}
      <TextArea label={t("common.note")} value={note} onChange={(e) => setNote(e.target.value)} />
      <Button type="submit" busy={busy} disabled={!evidence}>{t("quote.record_acceptance")}</Button>
    </form>
  );
}

/** The percentage taken off the whole quotation. The totals next to it show the result at once. */
function DiscountForm({ v, onDone }: { v: QVersion; onDone: () => void }) {
  const { t } = useI18n();
  const { run, busy, fieldErrors } = useAction();
  const [percent, setPercent] = useState(String(Number(v.discount_percent)));
  return (
    <form className="flex flex-wrap items-end gap-2" onSubmit={async (e) => {
      e.preventDefault();
      if (await run(() => api.patch(`/quotation-versions/${v.id}`, { discount_percent: percent || "0", row_version: v.row_version }), t("saved.quotation"))) onDone();
    }}>
      <TextField className="w-40" label={t("quote.discount_percent")} type="number" inputMode="decimal" min="0" max="100" step="0.01" value={percent}
        onChange={(e) => setPercent(e.target.value)} error={fieldErrors.discount_percent} />
      <Button type="submit" variant="secondary" busy={busy}>{t("quote.apply_discount")}</Button>
    </form>
  );
}

/** Starts the revised quotation, with the discount the client asked for filled in and open to change. */
function ReviseForm({ vid, asked, current, onDone }: { vid: string; asked?: string | null; current?: string | null; onDone: (id: string) => void }) {
  const { t } = useI18n();
  const { run, busy, fieldErrors } = useAction();
  const [percent, setPercent] = useState(String(Number(asked ?? current ?? 0)));
  const [reply, setReply] = useState("");
  return (
    <form className="grid gap-3" onSubmit={async (e) => {
      e.preventDefault();
      const r = await run(() => api.post<QVersion>(`/quotation-versions/${vid}/revise`, { discount_percent: percent || "0", reply: reply.trim() || null }), t("quote.revised"));
      if (r) onDone(r.id);
    }}>
      {asked ? <p className="notice">{t("quote.asked_discount", { n: qty(asked) })}</p> : null}
      <TextField label={t("quote.discount_percent")} type="number" inputMode="decimal" min="0" max="100" step="0.01" value={percent}
        onChange={(e) => setPercent(e.target.value)} hint={t("quote.discount_hint")} error={fieldErrors.discount_percent} />
      <TextArea label={t("quote.reply_optional")} value={reply} onChange={(e) => setReply(e.target.value)} />
      <Button type="submit" busy={busy}>{t("quote.revise")}</Button>
    </form>
  );
}

function VersionView({ vid, project, onChange, onRevised }: { vid: string; project: TabProps["project"]; onChange: () => void; onRevised: (id: string) => void }) {
  const { t, locale } = useI18n();
  const { can } = useSession();
  const res = useLoad((s) => api.get<QVersion>(`/quotation-versions/${vid}`, s), [vid]);
  const [dialog, setDialog] = useState<"header" | "lines" | "package" | "import" | "billing" | "terms" | "accept" | "revise" | null>(null);
  if (res.error) return <ErrorNote error={res.error} onRetry={res.reload} />;
  if (!res.data) return <Loading />;
  const v = res.data;
  const manage = can("quote.manage", project.id);
  const draft = v.status === "draft" && manage;
  const tot = v.snapshot.totals;
  const done = () => { setDialog(null); res.reload(); onChange(); };
  const groups = Array.from(new Set(v.snapshot.lines.map((l) => l.group_name)));
  return (
    <>
      <Panel title={<span data-item={v.id}><TodoTag id={v.id} />{v.number} · {t("quote.revision", { n: v.revision })}</span>} actions={<div className={ACTIONS_ROW}>
        <StatusTag status={v.status} />
        {draft ? <>
          <Button variant="secondary" className="min-h-8 px-2.5 text-xs" onClick={() => setDialog("header")}>{t("quote.edit_header")}</Button>
          <Button variant="secondary" className="min-h-8 px-2.5 text-xs" onClick={() => setDialog("lines")}>{t("quote.edit_lines")}</Button>
          <Button variant="secondary" className="min-h-8 px-2.5 text-xs" onClick={() => setDialog("package")}>{t("quote.package")}</Button>
          <Button variant="secondary" className="min-h-8 px-2.5 text-xs" onClick={() => setDialog("import")}>{t("quote.import_boq")}</Button>
          <Button variant="secondary" className="min-h-8 px-2.5 text-xs" onClick={() => setDialog("billing")}>{t("quote.dialog_billing")}</Button>
          <Button variant="secondary" className="min-h-8 px-2.5 text-xs" onClick={() => setDialog("terms")}>{t("quote.terms")}</Button>
          <a className="btn-ghost min-h-8 px-2.5 text-xs" href={`/api/v1/quotation-versions/${v.id}/pdf?inline=true`} target="_blank" rel="noreferrer">{t("quote.draft_pdf")}</a>
          {v.snapshot.lines.length ? <ActionButton path={`/quotation-versions/${v.id}/submit-review`} check={{ kind: "quotation", id: v.id }} label={t("common.submit_for_review")} variant="primary" onDone={done} /> : null}
        </> : null}
        {v.status === "review" ? <>
          {manage ? <ActionButton path={`/quotation-versions/${v.id}/return-to-draft`} label={t("quote.back_to_draft")} onDone={done} /> : null}
          {can("quote.issue", project.id) ? <ActionButton path={`/quotation-versions/${v.id}/issue`} check={{ kind: "quotation", id: v.id }} label={t("quote.issue")} variant="primary"
            confirm={t("quote.issue_confirm")} onDone={done} /> : null}
        </> : null}
        {v.has_pdf ? <a className="btn-secondary min-h-8 px-2.5 text-xs" href={`/api/v1/quotation-versions/${v.id}/pdf`} target="_blank" rel="noreferrer">{t("common.pdf")}</a> : null}
        {["issued", "correction_requested", "new_requested", "expired", "withdrawn"].includes(v.status) && manage ?
          <Button className="min-h-8 px-2.5 text-xs" onClick={() => setDialog("revise")}>{t("quote.revise")}</Button> : null}
        {v.status === "issued" && can("quote.issue", project.id) ? <>
          <Button variant="secondary" className="min-h-8 px-2.5 text-xs" onClick={() => setDialog("accept")}>{t("quote.record_acceptance")}</Button>
          <ActionButton path={`/quotation-versions/${v.id}/expire`} label={t("quote.expire")} variant="ghost" onDone={done} />
        </> : null}
        {["draft", "review", "issued", "correction_requested", "new_requested"].includes(v.status) && can("quote.issue", project.id) ?
          <ActionButton path={`/quotation-versions/${v.id}/withdraw`} label={t("quote.withdraw")} reason={t("common.reason")} variant="ghost" onDone={done} /> : null}
      </div>}>
        <p className="muted">{v.title} · {t("quote.date")}: {fmtDate(v.quote_date, locale)} · {t("quote.valid_until")}: {fmtDate(v.valid_until, locale)}
          {v.issued_at ? ` · ${t("quote.issued_at")}: ${fmtDateTime(v.issued_at, locale)}` : ""}</p>
        <p className="muted">{t("quote.buyer_name")}: {v.buyer?.name ?? "—"} · {v.site_label}</p>
        {v.snapshot.warnings?.length ? <ul className="notice mt-2 list-disc pl-5">{v.snapshot.warnings.map((w) => <li key={w}>{w}</li>)}</ul> : null}
        {v.status_reason ? <p className="notice mt-2">{v.status_reason}</p> : null}
        <div className="mt-3">
          {v.snapshot.lines.length === 0 ? <Empty>{t("quote.no_lines")}</Empty> : groups.map((g) => (
            <div key={g} className="mb-3">
              <h3 className="mb-1 text-xs font-bold tracking-wide text-muted uppercase">{g}</h3>
              <DataTable head={[t("common.description"), t("quote.dimensions"), t("common.quantity"), t("common.rate"), t("common.tax"), t("common.amount")]}
                rows={v.snapshot.lines.filter((l) => l.group_name === g).map((l) => [
                  <>{l.description}{l.specification ? <span className="muted block">{l.specification}</span> : null}
                    {l.brand ? <span className="muted block">{l.brand}</span> : null}</>,
                  l.dimensions ?? "—",
                  `${qty(l.quantity)} ${l.unit_label ?? l.unit}`, inr(l.rate), l.computed ? inr(l.computed.tax) : "—", l.computed ? inr(l.computed.total) : "—"])} />
            </div>
          ))}
        </div>
      </Panel>
      <Panel title={t("quote.price")}>
        <div className="grid gap-3 sm:grid-cols-[1fr_minmax(0,24rem)] sm:items-start">
          {draft ? <DiscountForm key={v.discount_percent} v={v} onDone={done} /> : <span />}
          <PriceSummary totals={tot} />
        </div>
      </Panel>
      <div className="grid gap-4 lg:grid-cols-2">
        <Payments v={v} project={project} onEdit={draft ? () => setDialog("billing") : undefined} />
        <Panel title={t("quote.client_responses")}>
          {v.responses.length === 0 ? <Empty>{t("quote.no_responses")}</Empty> : v.responses.map((r) => (
            <Line key={r.id} title={<>{t(`quote_action.${r.action}`)} · {fmtDateTime(r.created_at, locale)}</>}
              hint={<>{r.requested_discount_percent ? <b className="block">{t("quote.asked_discount", { n: qty(r.requested_discount_percent) })}</b> : null}{r.note}{r.proposed_total ? <span className="block">{t("quote.proposed_total")}: {inr(r.proposed_total)}</span> : null}
                {r.recorded_by ? <span className="block italic">{t("quote.recorded_offline")}</span> : null}
                {r.staff_reply ? <span className="block">{t("quote.reply")}: {r.staff_reply}</span> : null}</>} />
          ))}
        </Panel>
      </div>
      <Modal open={dialog !== null} onClose={() => setDialog(null)} wide title={dialog ? t(`quote.dialog_${dialog}`) : ""}>
        {dialog === "header" ? <HeaderForm v={v} onDone={done} /> : null}
        {dialog === "lines" ? <LinesEditor v={v} onDone={done} /> : null}
        {dialog === "package" ? <PackageForm v={v} onDone={done} /> : null}
        {dialog === "import" ? <ImportForm v={v} projectId={project.id} onDone={done} /> : null}
        {dialog === "billing" ? <BillingForm v={v} onDone={done} /> : null}
        {dialog === "terms" ? <TermsForm v={v} onDone={done} /> : null}
        {dialog === "accept" ? <OfflineAcceptance v={v} projectId={project.id} onDone={done} /> : null}
        {dialog === "revise" ? <ReviseForm vid={v.id} asked={v.responses[0]?.requested_discount_percent} current={v.discount_percent}
          onDone={(id) => { done(); onRevised(id); }} /> : null}
      </Modal>
    </>
  );
}

/** What clients asked for on their quotations, each with its details and the way to answer it. */
export function QuoteRequests({ items, onRevised, onChange }: { items: QuoteRequest[]; onRevised: (r: QuoteRequest, versionId: string) => void; onChange: () => void }) {
  const { t, locale } = useI18n();
  const [answer, setAnswer] = useState<QuoteRequest | null>(null);
  return (
    <Panel title={<>{t("quote.requests")} <span className="tag-warn">{items.length}</span></>} icon={MessageSquare}>
      {items.map((r) => (
        <Line key={r.id} item={r.id} title={<>{r.client_name} · {r.requested_discount_percent ? t("quote.asked_discount", { n: qty(r.requested_discount_percent) }) : t(`quote_action.${r.action}`)}</>}
          hint={<>{r.number} R{r.revision} · {r.project_code}{r.total ? ` · ${inr(r.total)}` : ""}
            {r.note ? <span className="block">{r.note}</span> : null}
            {r.proposed_total ? <span className="block">{t("quote.proposed_total")}: {inr(r.proposed_total)}</span> : null}
            {r.staff_reply ? <span className="block italic">{t("quote.reply")}: {r.staff_reply}</span> : null}
            <span className="block">{fmtDateTime(r.created_at, locale)}</span></>}
          right={<div className={ACTIONS_ROW}><ViewButton of={{ kind: "quotation_request", id: r.id }} name={r.number} />
            {r.can_revise ? <>
              <ActionButton path={`/quotation-responses/${r.id}/acknowledge`} label={t("quote.reply")} reason={t("quote.reply")} reasonKey="reply" variant="ghost" onDone={onChange} />
              <Button className="min-h-8 px-2.5 text-xs" onClick={() => setAnswer(r)}>{t("quote.revise_send")}</Button>
            </> : null}</div>} />
      ))}
      <Modal open={answer !== null} onClose={() => setAnswer(null)} title={t("quote.dialog_revise")}>
        {answer ? <ReviseForm vid={answer.version_id} asked={answer.requested_discount_percent} current={answer.current_discount_percent}
          onDone={(id) => { setAnswer(null); onRevised(answer, id); }} /> : null}
      </Modal>
    </Panel>
  );
}

export function QuotationsTab({ project, reload }: TabProps) {
  const { t } = useI18n();
  const { can } = useSession();
  const { run, busy } = useAction();
  const list = useLoad((s) => api.get<Series[]>(`/projects/${project.id}/quotations`, s), [project.id]);
  const terms = useLoad((s) => (can("quote.manage", project.id) ? api.get<Terms[]>("/terms-templates?kind=quotation", s) : Promise.resolve([])), [project.id]);
  const staff = can("quote.manage", project.id) || can("quote.issue", project.id);
  const asked = useLoad((s) => (staff ? api.get<QuoteRequest[]>("/quotation-requests", s).then((r) => r.filter((x) => x.project_id === project.id)) : Promise.resolve([])), [project.id, staff]);
  const linked = useSearchParams();
  const [sel, setSel] = useState<string | null>(linked.get("kind") === "quotation" ? linked.get("item") : null); // from a notification
  const [creating, setCreating] = useState(false);
  const billing = useBilling();
  const [f, set] = useForm({ title: "", terms_template_id: "", locale: "en" });
  if (list.error) return <ErrorNote error={list.error} onRetry={list.reload} />;
  if (!list.data) return <Loading />;
  const refresh = () => { list.reload(); asked.reload(); reload(); };
  const allVersions = list.data.flatMap((q) => q.versions.map((v) => ({ ...v, number: q.number })));
  const current = sel ?? allVersions.sort((a, b) => b.revision - a.revision)[0]?.id ?? null;
  return (
    <div className="grid gap-4">
      {asked.data?.length ? <QuoteRequests items={asked.data} onChange={asked.reload} onRevised={(_, id) => { setSel(id); refresh(); }} /> : null}
      <Panel title={t("quote.title")} actions={can("quote.manage", project.id) && !project.accepted_quotation_version_id ?
        <Button onClick={() => setCreating(true)}>{t("quote.new")}</Button> : null}>
        {list.data.length === 0 ? <Empty>{t("quote.none")}</Empty> : list.data.map((q) => (
          <div key={q.id} className="mb-2">
            <strong className="text-[13px]">{q.number} · {q.title}</strong>
            <div className="mt-1 flex flex-wrap gap-1.5">
              {q.versions.map((v) => (
                <button key={v.id} type="button" onClick={() => setSel(v.id)}
                  className={`rounded-full border px-3 py-1 text-xs ${current === v.id ? "border-ink bg-ink text-white" : "border-line"}`}>
                  R{v.revision} · {t(`status.${v.status}`)}{v.total ? ` · ${inr(v.total)}` : ""}
                </button>
              ))}
            </div>
          </div>
        ))}
      </Panel>
      {project.status === "quoting" && project.enquiry_id && staff ? (
        <Panel><details open><summary className="cursor-pointer font-semibold">{t("quotations.details")}</summary><div className="mt-3"><LeadDetails enquiryId={project.enquiry_id} /></div></details></Panel>
      ) : null}
      {current ? <VersionView key={current} vid={current} project={project} onChange={refresh} onRevised={setSel} /> : null}
      <Modal open={creating} onClose={() => setCreating(false)} wide title={t("quote.new")}>
        <form className="grid gap-3" onSubmit={async (e) => {
          e.preventDefault();
          const r = await run(() => api.post<QVersion>(`/projects/${project.id}/quotations`, { ...clean(f), billing: billing.body }), t("saved.quotation_started"));
          if (r) { setCreating(false); setSel(r.id); list.reload(); }
        }}>
          <TextField label={t("quote.title_field")} required value={f.title} onChange={set("title")} />
          {terms.data?.some((x) => x.status === "approved") ? <SelectField label={t("quote.terms_template")} value={f.terms_template_id} onChange={set("terms_template_id")} placeholder={t("common.none")}
            options={(terms.data ?? []).filter((x) => x.status === "approved").map((x) => ({ value: x.id, label: `${x.name} (${x.locale})` }))} /> : null}
          <SelectField label={t("common.language")} value={f.locale} onChange={set("locale")} options={LOCALES.map((l) => ({ value: l.code, label: l.label }))} />
          <BillingFields state={billing} />
          <Button type="submit" busy={busy} disabled={!billing.ok}>{t("common.create")}</Button>
        </form>
      </Modal>
    </div>
  );
}
