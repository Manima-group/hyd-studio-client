"use client";

import { useState } from "react";

import { ActionButton, ACTIONS_ROW } from "@/components/project/common";
import { shown, type SavedTerm } from "@/components/terms-picker";
import { Button, Check, Empty, ErrorNote, Line, Loading, Modal, Panel, SelectField, Tabs, TextArea, TextField, useAction, useLoad } from "@/components/ui";
import { api, request } from "@/lib/api";
import { LOCALES, useI18n } from "@/lib/i18n";

const TEXTS = ["greeting", "quotation_intro", "quotation_closing", "invoice_intro", "invoice_closing", "sign_off"] as const;
type Words = Record<string, Record<string, string>>;
type Template = {
  main_color: string; accent_color: string; show_logo: boolean; signatory_name: string; signatory_title: string; signature: boolean;
  extra_contact: string; client_signature: boolean; paid_stamp: boolean; texts: Words;
};

function TemplateForm({ saved, standard, onSaved }: { saved: Template; standard: Words; onSaved: () => void }) {
  const { t } = useI18n();
  const { run, busy } = useAction();
  const [f, setF] = useState(saved);
  const [lang, setLang] = useState("en");
  const set = (change: Partial<Template>) => setF((old) => ({ ...old, ...change }));
  const preview = async (kind: "quotation" | "invoice") => {
    const tab = window.open("", "_blank"); // opened with the press itself, or the browser would block it
    const res = await run(() => request<Response>(`/document-template/preview?kind=${kind}&locale=${lang}`, { method: "POST", body: f, raw: true }));
    if (!res) { tab?.close(); return; }
    const url = URL.createObjectURL(await res.blob());
    if (tab) tab.location.href = url; else window.location.href = url;
    window.setTimeout(() => URL.revokeObjectURL(url), 60_000);
  };
  const field = (k: "signatory_name" | "signatory_title" | "extra_contact", max: number, hint?: string) => (
    <TextField label={t(`documents.${k}`)} maxLength={max} value={f[k]} hint={hint} onChange={(e) => set({ [k]: e.target.value })} />
  );
  const color = (k: "main_color" | "accent_color") => (
    <TextField label={t(`documents.${k}`)} type="color" className="[&_input]:h-11 [&_input]:p-1" value={f[k]} onChange={(e) => set({ [k]: e.target.value })} />
  );
  const tick = (k: "show_logo" | "signature" | "client_signature" | "paid_stamp") => <Check label={t(`documents.${k}`)} checked={f[k]} onChange={(e) => set({ [k]: e.target.checked })} />;
  return (
    <form className="grid gap-4" onSubmit={async (e) => {
      e.preventDefault();
      if (await run(() => api.put("/document-template", f), t("saved.template"))) onSaved();
    }}>
      <Panel title={t("documents.look")} sub={t("documents.look_hint")}>
        <div className="grid gap-3 sm:grid-cols-2">
          {color("main_color")}{color("accent_color")}
          {field("signatory_name", 120, t("documents.signatory_hint"))}{field("signatory_title", 120)}
          <div className="sm:col-span-2">{field("extra_contact", 200)}</div>
          <div className="sm:col-span-2 sm:columns-2">{tick("show_logo")}{tick("signature")}{tick("client_signature")}{tick("paid_stamp")}</div>
        </div>
      </Panel>
      <Panel title={t("documents.wording")} sub={t("documents.wording_hint")}>
        <Tabs tabs={LOCALES.map((l) => ({ id: l.code, label: l.label }))} active={lang} onChange={setLang} />
        <div className="mt-3 grid gap-3">
          {TEXTS.map((k) => (
            <TextArea key={`${lang}-${k}`} rows={k === "greeting" || k === "sign_off" ? 1 : 3} maxLength={2000} label={t(`documents.text_${k}`)} placeholder={standard[lang]?.[k]}
              value={f.texts[lang]?.[k] ?? ""} onChange={(e) => set({ texts: { ...f.texts, [lang]: { ...f.texts[lang], [k]: e.target.value } } })} />
          ))}
        </div>
      </Panel>
      <div className={ACTIONS_ROW}>
        <Button type="submit" busy={busy}>{t("common.save")}</Button>
        <Button variant="secondary" disabled={busy} onClick={() => void preview("quotation")}>{t("documents.preview_quotation")}</Button>
        <Button variant="secondary" disabled={busy} onClick={() => void preview("invoice")}>{t("documents.preview_invoice")}</Button>
      </div>
    </form>
  );
}

/** How quotations and invoices look and what they say. Documents already sent do not change. */
export function DocumentTemplate() {
  const res = useLoad((s) => api.get<Template & { standard: Words }>("/document-template", s), []);
  if (res.error) return <ErrorNote error={res.error} onRetry={res.reload} />;
  if (!res.data) return <Loading />;
  const { standard, ...saved } = res.data;
  return <TemplateForm saved={saved} standard={standard} onSaved={res.reload} />;
}

const BLANK = { title: "", body: "", locale: "en", on_quotation: true, on_invoice: false };

/** The saved terms and conditions that people tick on quotations and invoices. */
export function SavedTerms() {
  const { t } = useI18n();
  const { run, busy } = useAction();
  const list = useLoad((s) => api.get<SavedTerm[]>("/terms-items", s), []);
  const [lang, setLang] = useState("en");
  const [editing, setEditing] = useState<(typeof BLANK & { id?: string }) | null>(null);
  const set = (change: Partial<typeof BLANK>) => setEditing((old) => old && { ...old, ...change });
  const rows = (list.data ?? []).filter((x) => x.locale === lang);
  return (
    <Panel title={t("terms.saved_title")} sub={t("terms.saved_hint")} actions={<Button variant="secondary" onClick={() => setEditing({ ...BLANK, locale: lang })}>{t("terms.new")}</Button>}>
      <Tabs tabs={LOCALES.map((l) => ({ id: l.code, label: l.label }))} active={lang} onChange={setLang} />
      {list.error ? <ErrorNote error={list.error} onRetry={list.reload} /> : !list.data ? <Loading /> : rows.length === 0 ? <Empty>{t("settings.no_terms")}</Empty> : rows.map((x) => (
        <Line key={x.id} title={x.title} hint={<>{shown(x.body, t)}<span className="mt-1 flex flex-wrap gap-1">{x.on_quotation ? <span className="tag-info">{t("terms.on_quotation")}</span> : null}{x.on_invoice ? <span className="tag-info">{t("terms.on_invoice")}</span> : null}</span></>}
          right={<div className={ACTIONS_ROW}>
            <Button variant="ghost" className="min-h-8 px-2 text-xs" aria-label={`${t("common.edit")}: ${x.title}`} onClick={() => setEditing(x)}>{t("common.edit")}</Button>
            <ActionButton path={`/terms-items/${x.id}/remove`} label={t("common.remove")} variant="ghost" confirm={t("terms.remove_confirm")} onDone={list.reload} />
          </div>} />
      ))}
      <Modal open={editing !== null} onClose={() => setEditing(null)} title={editing?.id ? t("terms.edit") : t("terms.new")}>
        {editing ? (
          <form className="grid gap-3" onSubmit={async (e) => {
            e.preventDefault();
            const { title, body, locale, on_quotation, on_invoice, id } = editing;
            const data = { title, body, locale, on_quotation, on_invoice };
            if (await run(() => (id ? api.patch(`/terms-items/${id}`, data) : api.post("/terms-items", data)), t("terms.saved"))) { setEditing(null); list.reload(); }
          }}>
            <TextField label={t("terms.title")} required maxLength={120} value={editing.title} onChange={(e) => set({ title: e.target.value })} />
            <TextArea label={t("terms.body")} required rows={4} maxLength={2000} value={editing.body} onChange={(e) => set({ body: e.target.value })} hint={t("terms.tax_hint")} />
            <SelectField label={t("common.language")} value={editing.locale} onChange={(e) => set({ locale: e.target.value })} options={LOCALES.map((l) => ({ value: l.code, label: l.label }))} />
            <Check label={t("terms.preset_quotation")} checked={editing.on_quotation} onChange={(e) => set({ on_quotation: e.target.checked })} />
            <Check label={t("terms.preset_invoice")} checked={editing.on_invoice} onChange={(e) => set({ on_invoice: e.target.checked })} />
            <Button type="submit" busy={busy}>{t("common.save")}</Button>
          </form>
        ) : null}
      </Modal>
    </Panel>
  );
}
