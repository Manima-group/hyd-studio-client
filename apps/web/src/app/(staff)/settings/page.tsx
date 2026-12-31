"use client";

import { useEffect, useState } from "react";

import { ActionButton, ACTIONS_ROW, clean, useForm } from "@/components/project/common";
import { DocumentTemplate, SavedTerms } from "@/components/settings/documents";
import { WORK_TYPES, BASES } from "@/components/project/measurements";
import {
  Button, Check, Empty, ErrorNote, Line, Loading, Modal, PageHead, Panel, SelectField, StatusTag, Tabs, TextArea, TextField, useAction, useLoad,
} from "@/components/ui";
import { api, uploadWithProgress } from "@/lib/api";
import { inr } from "@/lib/format";
import { LOCALES, useI18n } from "@/lib/i18n";
import { useSession } from "@/lib/session";

type Org = { configured: boolean; legal_name: string; display_name: string; address: string | null; gstin: string | null; phone: string | null;
  email: string | null; website: string | null; default_locale: string; brand: Record<string, string>; logo_media_id: string | null };
type Tax = { id: string; name: string; tax_type: string; rate: string; status: string; hsn_sac: string | null; note: string | null; components: { name: string; rate: string }[] };
type Terms = { id: string; name: string; locale: string; kind: string; body: string; status: string };
type Seq = { id: string; key: string; prefix: string; padding: number; next_value: number; reset_yearly: boolean; year: number | null };
type Tpl = { id: string; name: string; active: boolean; stages: { name: string; weight: number; tasks: (string | { title: string; evidence?: boolean })[] }[] };
type RateItem = { id: string; code: string; name: string; work_type: string; basis: string; selling_rate: string; cost_rate: string | null; labour_rate: string | null; specification: string | null; active: boolean };

function Organization() {
  const { t } = useI18n();
  const { run, busy, fieldErrors } = useAction();
  const res = useLoad((s) => api.get<Org>("/organization", s), []);
  const [f, set, setF] = useForm({ legal_name: "", display_name: "", address: "", gstin: "", phone: "", email: "", website: "", default_locale: "en" });
  useEffect(() => {
    const o = res.data;
    if (o) setF({ legal_name: o.legal_name ?? "", display_name: o.display_name ?? "", address: o.address ?? "", gstin: o.gstin ?? "", phone: o.phone ?? "",
      email: o.email ?? "", website: o.website ?? "", default_locale: o.default_locale ?? "en" });
  }, [res.data, setF]);
  if (res.error) return <ErrorNote error={res.error} />;
  if (!res.data) return <Loading />;
  return (
    <div className="grid gap-4 lg:grid-cols-[2fr_1fr]">
      <Panel title={t("settings.organization")}>
        {!res.data.configured ? <p className="notice mb-2">{t("settings.org_not_configured")}</p> : null}
        <form className="grid gap-3 sm:grid-cols-2" onSubmit={async (e) => {
          e.preventDefault();
          if (await run(() => api.put("/organization", { ...clean(f), default_locale: f.default_locale, brand: res.data?.brand ?? {} }), t("saved.organization"))) res.reload();
        }}>
          <TextField label={t("settings.legal_name")} required value={f.legal_name} onChange={set("legal_name")} />
          <TextField label={t("settings.display_name")} required value={f.display_name} onChange={set("display_name")} />
          <TextField label={t("common.gstin")} value={f.gstin} onChange={set("gstin")} error={fieldErrors.gstin} />
          <TextField label={t("common.phone")} value={f.phone} onChange={set("phone")} />
          <TextField label={t("common.email")} type="email" value={f.email} onChange={set("email")} error={fieldErrors.email} />
          <TextField label={t("settings.website")} value={f.website} onChange={set("website")} />
          <TextArea className="sm:col-span-2" label={t("common.address")} value={f.address} onChange={set("address")} />
          <SelectField label={t("settings.default_language")} value={f.default_locale} onChange={set("default_locale")} options={LOCALES.map((l) => ({ value: l.code, label: l.label }))} />
          <Button type="submit" busy={busy} className="sm:col-span-2">{t("common.save")}</Button>
        </form>
      </Panel>
      <Panel title={t("settings.logo")}>
        {res.data.logo_media_id ? <img src="/api/v1/public/logo" alt={t("settings.logo")} className="mb-3 max-h-24" /> : <Empty>{t("settings.no_logo")}</Empty>}
        <label className="btn-secondary cursor-pointer">
          {t("settings.upload_logo")}
          <input type="file" accept="image/png,image/jpeg" className="sr-only" onChange={async (e) => {
            const file = e.target.files?.[0];
            if (!file) return;
            const form = new FormData();
            form.set("file", file);
            if (await run(() => uploadWithProgress("/organization/logo", form), t("saved.logo"))) res.reload();
          }} />
        </label>
        <p className="muted mt-2">{t("settings.logo_hint")}</p>
      </Panel>
    </div>
  );
}

function TaxRates() {
  const { t } = useI18n();
  const { can } = useSession();
  const { run, busy } = useAction();
  const list = useLoad((s) => api.get<Tax[]>("/tax-rates", s), []);
  const [f, set, setF] = useForm({ name: "", tax_type: "GST", rate: "", hsn_sac: "", note: "", split: true });
  return (
    <Panel title={t("settings.tax_rates")}>
      <p className="muted mb-2">{t("settings.tax_hint")}</p>
      {!list.data ? <Loading /> : list.data.length === 0 ? <Empty>{t("settings.no_taxes")}</Empty> : list.data.map((x) => (
        <Line key={x.id} title={`${x.name} · ${Number(x.rate)}%`} hint={[x.tax_type, x.hsn_sac, x.components.map((c) => `${c.name} ${Number(c.rate)}%`).join(" + "), x.note].filter(Boolean).join(" · ")}
          right={<div className={ACTIONS_ROW}><StatusTag status={x.status} />
            {x.status === "draft" && can("tax.configure") ? <ActionButton path={`/tax-rates/${x.id}/approve`} label={t("common.approve")} variant="primary" onDone={list.reload} /> : null}
            {x.status === "approved" && can("tax.configure") ? <ActionButton path={`/tax-rates/${x.id}/retire`} label={t("settings.retire")} variant="ghost" onDone={list.reload} /> : null}
          </div>} />
      ))}
      <form className="mt-3 grid gap-2 sm:grid-cols-3" onSubmit={async (e) => {
        e.preventDefault();
        const half = (Number(f.rate) / 2).toString();
        const components = f.split && f.tax_type === "GST" ? [{ name: "CGST", rate: half }, { name: "SGST", rate: half }] : [];
        if (await run(() => api.post("/tax-rates", { ...clean({ name: f.name, tax_type: f.tax_type, rate: f.rate, hsn_sac: f.hsn_sac, note: f.note }), components }), t("settings.tax_drafted"))) {
          setF({ name: "", tax_type: "GST", rate: "", hsn_sac: "", note: "", split: true }); list.reload();
        }
      }}>
        <TextField label={t("common.name")} required value={f.name as string} onChange={set("name")} />
        <TextField label={t("settings.tax_type")} required value={f.tax_type as string} onChange={set("tax_type")} />
        <TextField label={t("settings.rate_percent")} type="number" min="0" max="100" step="0.01" required value={f.rate as string} onChange={set("rate")} />
        <TextField label={t("settings.hsn_sac")} value={f.hsn_sac as string} onChange={set("hsn_sac")} />
        <TextField label={t("common.note")} value={f.note as string} onChange={set("note")} />
        <Check label={t("settings.split_cgst_sgst")} checked={Boolean(f.split)} onChange={set("split")} />
        <Button type="submit" busy={busy} className="sm:col-span-3">{t("settings.add_tax")}</Button>
      </form>
    </Panel>
  );
}

function TermsPanel() {
  const { t } = useI18n();
  const { can } = useSession();
  const { run, busy } = useAction();
  const list = useLoad((s) => api.get<Terms[]>("/terms-templates", s), []);
  const [editing, setEditing] = useState<Terms | "new" | null>(null);
  const [f, set, setF] = useForm({ name: "", locale: "en", kind: "quotation", body: "" });
  const open = (x: Terms | "new") => { setF(x === "new" ? { name: "", locale: "en", kind: "quotation", body: "" } : { name: x.name, locale: x.locale, kind: x.kind, body: x.body }); setEditing(x); };
  return (
    <Panel title={t("settings.terms")} actions={<Button variant="secondary" onClick={() => open("new")}>{t("settings.new_terms")}</Button>}>
      <p className="muted mb-2">{t("settings.terms_hint")}</p>
      {!list.data ? <Loading /> : list.data.length === 0 ? <Empty>{t("settings.no_terms")}</Empty> : list.data.map((x) => (
        <Line key={x.id} title={x.name} hint={`${t(`terms_kind.${x.kind}`)} · ${LOCALES.find((l) => l.code === x.locale)?.label}`}
          right={<div className={ACTIONS_ROW}><StatusTag status={x.status} />
            <Button variant="ghost" className="min-h-8 px-2 text-xs" onClick={() => open(x)}>{t("common.edit")}</Button>
            {x.status !== "approved" && can("admin.settings") ? <ActionButton path={`/terms-templates/${x.id}/approve`} label={t("common.approve")} variant="primary" onDone={list.reload} /> : null}
          </div>} />
      ))}
      <Modal open={editing !== null} onClose={() => setEditing(null)} wide title={t("settings.terms")}>
        <form className="grid gap-3 sm:grid-cols-3" onSubmit={async (e) => {
          e.preventDefault();
          const r = editing === "new" ? await run(() => api.post("/terms-templates", f), t("saved.terms")) : await run(() => api.patch(`/terms-templates/${(editing as Terms).id}`, f), t("saved.terms"));
          if (r) { setEditing(null); list.reload(); }
        }}>
          <TextField label={t("common.name")} required value={f.name} onChange={set("name")} />
          <SelectField label={t("common.language")} value={f.locale} onChange={set("locale")} options={LOCALES.map((l) => ({ value: l.code, label: l.label }))} />
          <SelectField label={t("settings.terms_kind")} value={f.kind} onChange={set("kind")} options={["quotation", "invoice", "handover"].map((k) => ({ value: k, label: t(`terms_kind.${k}`) }))} />
          <TextArea className="sm:col-span-3" rows={12} label={t("settings.terms_body")} required value={f.body} onChange={set("body")} />
          {editing !== "new" ? <p className="muted sm:col-span-3">{t("settings.terms_edit_hint")}</p> : null}
          <Button type="submit" busy={busy} className="sm:col-span-3">{t("common.save")}</Button>
        </form>
      </Modal>
    </Panel>
  );
}

function Sequences() {
  const { t } = useI18n();
  const { run } = useAction();
  const list = useLoad((s) => api.get<Seq[]>("/sequences", s), []);
  const [edit, setEdit] = useState<Record<string, Seq>>({});
  return (
    <Panel title={t("settings.sequences")}>
      <p className="muted mb-2">{t("settings.sequence_hint")}</p>
      {!list.data ? <Loading /> : list.data.map((s) => {
        const e = edit[s.key] ?? s;
        const sample = `${e.prefix}-${e.reset_yearly ? `${new Date().getFullYear()}-` : ""}${String(e.next_value).padStart(e.padding, "0")}`;
        return (
          <div key={s.key} className="grid items-end gap-2 border-b border-line py-2 sm:grid-cols-[160px_1fr_90px_110px_auto_auto]">
            <b className="text-[13px]">{t(`sequence.${s.key}`)}</b>
            <TextField label={t("settings.prefix")} value={e.prefix} onChange={(x) => setEdit({ ...edit, [s.key]: { ...e, prefix: x.target.value } })} />
            <TextField label={t("settings.padding")} type="number" min="1" max="8" value={String(e.padding)} onChange={(x) => setEdit({ ...edit, [s.key]: { ...e, padding: Number(x.target.value) } })} />
            <TextField label={t("settings.next")} type="number" min="1" value={String(e.next_value)} onChange={(x) => setEdit({ ...edit, [s.key]: { ...e, next_value: Number(x.target.value) } })} />
            <Check label={t("settings.yearly")} checked={e.reset_yearly} onChange={(x) => setEdit({ ...edit, [s.key]: { ...e, reset_yearly: x.target.checked } })} />
            <Button variant="secondary" disabled={!edit[s.key]} onClick={async () => {
              if (await run(() => api.put(`/sequences/${s.key}`, { prefix: e.prefix, padding: e.padding, reset_yearly: e.reset_yearly, next_value: e.next_value }), t("saved.numbering"))) {
                const next = { ...edit }; delete next[s.key]; setEdit(next); list.reload();
              }
            }}>{t("common.save")}</Button>
            <span className="muted sm:col-span-6">{t("settings.example")}: {sample}</span>
          </div>
        );
      })}
    </Panel>
  );
}

function General() {
  const { t } = useI18n();
  const { run } = useAction();
  const res = useLoad((s) => api.get<Record<string, unknown>>("/settings", s), []);
  const [vals, setVals] = useState<Record<string, string>>({});
  if (!res.data) return <Loading />;
  return (
    <Panel title={t("settings.general")}>
      {Object.entries(res.data).map(([k, v]) => {
        const isBool = typeof v === "boolean";
        const cur = vals[k] ?? String(v ?? "");
        return (
          <div key={k} className="grid items-end gap-2 border-b border-line py-2 sm:grid-cols-[1fr_200px_auto]">
            <span className="text-[13px]">{t(`setting.${k}`)}<span className="muted block">{k}</span></span>
            {isBool ? <SelectField label={t("settings.value")} value={cur} onChange={(e) => setVals({ ...vals, [k]: e.target.value })}
              options={[{ value: "true", label: t("common.yes") }, { value: "false", label: t("common.no") }]} />
              : <TextField label={t("settings.value")} type={typeof v === "number" ? "number" : "text"} value={cur} onChange={(e) => setVals({ ...vals, [k]: e.target.value })} />}
            <Button variant="secondary" disabled={vals[k] === undefined} onClick={async () => {
              const value = isBool ? cur === "true" : typeof v === "number" ? Number(cur) : cur;
              if (await run(() => api.put(`/settings/${k}`, { value }), t("saved.setting"))) { const n = { ...vals }; delete n[k]; setVals(n); res.reload(); }
            }}>{t("common.save")}</Button>
          </div>
        );
      })}
    </Panel>
  );
}

function Templates() {
  const { t } = useI18n();
  const { run, busy } = useAction();
  const list = useLoad((s) => api.get<Tpl[]>("/project-templates", s), []);
  const [editing, setEditing] = useState<Tpl | "new" | null>(null);
  const [name, setName] = useState("");
  const [active, setActive] = useState(true);
  const [text, setText] = useState("");
  const toText = (x: Tpl) => x.stages.map((s) => [`# ${s.name} | ${s.weight}`, ...s.tasks.map((tk) => `- ${typeof tk === "string" ? tk : tk.title}${typeof tk !== "string" && tk.evidence ? " [photo]" : ""}`)].join("\n")).join("\n");
  const parse = () => {
    const stages: { name: string; weight: number; tasks: { title: string; evidence: boolean }[] }[] = [];
    for (const raw of text.split("\n")) {
      const line = raw.trim();
      if (line.startsWith("#")) { const [n, w] = line.slice(1).split("|"); stages.push({ name: n.trim(), weight: Number(w ?? 1) || 1, tasks: [] }); }
      else if (line.startsWith("-") && stages.length) { const title = line.slice(1).trim(); stages[stages.length - 1].tasks.push({ title: title.replace(" [photo]", ""), evidence: title.endsWith("[photo]") }); }
    }
    return stages;
  };
  const open = (x: Tpl | "new") => { setName(x === "new" ? "" : x.name); setActive(x === "new" ? true : x.active); setText(x === "new" ? "# Stage name | 1\n- Task" : toText(x)); setEditing(x); };
  return (
    <Panel title={t("settings.templates")} actions={<Button variant="secondary" onClick={() => open("new")}>{t("settings.new_template")}</Button>}>
      {!list.data ? <Loading /> : list.data.length === 0 ? <Empty>{t("settings.no_templates")}</Empty> : list.data.map((x) => (
        <Line key={x.id} title={x.name} hint={x.stages.map((s) => s.name).join(" → ")}
          right={<div className={ACTIONS_ROW}><span className={x.active ? "tag-ok" : "tag-gray"}>{x.active ? t("common.active") : t("common.inactive")}</span>
            <Button variant="ghost" className="min-h-8 px-2 text-xs" onClick={() => open(x)}>{t("common.edit")}</Button></div>} />
      ))}
      <Modal open={editing !== null} onClose={() => setEditing(null)} wide title={t("settings.templates")}>
        <form className="grid gap-3" onSubmit={async (e) => {
          e.preventDefault();
          const body = { name, active, stages: parse() };
          const r = editing === "new" ? await run(() => api.post("/project-templates", body), t("saved.template")) : await run(() => api.put(`/project-templates/${(editing as Tpl).id}`, body), t("saved.template"));
          if (r) { setEditing(null); list.reload(); }
        }}>
          <TextField label={t("common.name")} required value={name} onChange={(e) => setName(e.target.value)} />
          <Check label={t("common.active")} checked={active} onChange={(e) => setActive(e.target.checked)} />
          <TextArea rows={14} className="font-mono" label={t("settings.template_outline")} hint={t("settings.template_syntax")} value={text} onChange={(e) => setText(e.target.value)} />
          <Button type="submit" busy={busy}>{t("common.save")}</Button>
        </form>
      </Modal>
    </Panel>
  );
}

function RateItems() {
  const { t } = useI18n();
  const { run, busy } = useAction();
  const list = useLoad((s) => api.get<RateItem[]>("/rate-items", s), []);
  const [editing, setEditing] = useState<RateItem | "new" | null>(null);
  const [f, set, setF] = useForm({ code: "", name: "", work_type: "false_ceiling", basis: "sq_ft", selling_rate: "", cost_rate: "", labour_rate: "", specification: "", active: true });
  const open = (x: RateItem | "new") => {
    setF(x === "new" ? { code: "", name: "", work_type: "false_ceiling", basis: "sq_ft", selling_rate: "", cost_rate: "", labour_rate: "", specification: "", active: true }
      : { code: x.code, name: x.name, work_type: x.work_type, basis: x.basis, selling_rate: x.selling_rate, cost_rate: x.cost_rate ?? "", labour_rate: x.labour_rate ?? "", specification: x.specification ?? "", active: x.active });
    setEditing(x);
  };
  return (
    <Panel title={t("settings.rate_items")} actions={<Button variant="secondary" onClick={() => open("new")}>{t("settings.new_rate")}</Button>}>
      {!list.data ? <Loading /> : list.data.length === 0 ? <Empty>{t("settings.no_rates")}</Empty> : list.data.map((x) => (
        <Line key={x.id} title={`${x.code} · ${x.name}`} hint={`${t(`work_type.${x.work_type}`)} · ${inr(x.selling_rate)} / ${t(`unit.${x.basis}`)}`}
          right={<Button variant="ghost" className="min-h-8 px-2 text-xs" onClick={() => open(x)}>{t("common.edit")}</Button>} />
      ))}
      <Modal open={editing !== null} onClose={() => setEditing(null)} title={t("settings.rate_items")}>
        <form className="grid gap-3 sm:grid-cols-2" onSubmit={async (e) => {
          e.preventDefault();
          const body = { ...clean(f), active: Boolean(f.active) };
          const r = editing === "new" ? await run(() => api.post("/rate-items", body), t("saved.rate")) : await run(() => api.patch(`/rate-items/${(editing as RateItem).id}`, body), t("saved.rate"));
          if (r) { setEditing(null); list.reload(); }
        }}>
          <TextField label={t("settings.code")} required value={f.code as string} onChange={set("code")} />
          <TextField label={t("common.name")} required value={f.name as string} onChange={set("name")} />
          <SelectField label={t("measure.work_type")} value={f.work_type as string} onChange={set("work_type")} options={WORK_TYPES.map((w) => ({ value: w, label: t(`work_type.${w}`) }))} />
          <SelectField label={t("measure.basis")} value={f.basis as string} onChange={set("basis")} options={BASES.map((b) => ({ value: b, label: t(`unit.${b}`) }))} />
          <TextField label={t("measure.selling_rate")} type="number" min="0" step="0.01" required value={f.selling_rate as string} onChange={set("selling_rate")} />
          <TextField label={t("measure.cost_rate")} type="number" min="0" step="0.01" value={f.cost_rate as string} onChange={set("cost_rate")} />
          <TextField label={t("estimate.labour_rate")} type="number" min="0" step="0.01" value={f.labour_rate as string} onChange={set("labour_rate")} />
          <Check label={t("common.active")} checked={Boolean(f.active)} onChange={set("active")} />
          <TextArea className="sm:col-span-2" label={t("measure.specification")} value={f.specification as string} onChange={set("specification")} />
          <Button type="submit" busy={busy} className="sm:col-span-2">{t("common.save")}</Button>
        </form>
      </Modal>
    </Panel>
  );
}

export default function SettingsPage() {
  const { t } = useI18n();
  const { can } = useSession();
  const tabs = [
    ...(can("admin.settings") ? ["organization", "documents", "terms", "general", "sequences", "templates"] : []),
    ...(can("tax.configure") || can("admin.settings") ? ["taxes"] : []),
    ...(can("admin.settings") || can("estimate.manage") ? ["rates"] : []),
  ];
  const [tab, setTab] = useState(tabs[0] ?? "organization");
  if (!tabs.length) return <ErrorNote error={{ status: 403, messageKey: "errors.forbidden" }} />;
  return (
    <>
      <PageHead title={t("nav.settings")} subtitle={t("settings.subtitle")} />
      <Tabs tabs={tabs.map((x) => ({ id: x, label: t(`settings.tab_${x}`) }))} active={tab} onChange={setTab} />
      {tab === "organization" ? <Organization /> : null}
      {tab === "general" ? <General /> : null}
      {tab === "sequences" ? <Sequences /> : null}
      {tab === "documents" ? <DocumentTemplate /> : null}
      {tab === "terms" ? <><SavedTerms /><TermsPanel /></> : null}
      {tab === "templates" ? <Templates /> : null}
      {tab === "taxes" ? <TaxRates /> : null}
      {tab === "rates" ? <RateItems /> : null}
    </>
  );
}
