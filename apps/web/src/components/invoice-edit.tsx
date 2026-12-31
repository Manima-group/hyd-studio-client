"use client";

import { useState } from "react";

import { SplitEditor, splitOk, type SplitPart } from "@/components/billing";
import { clean, useForm } from "@/components/project/common";
import { TermsPicker, type Term } from "@/components/terms-picker";
import { Button, ErrorNote, Loading, SelectField, TextArea, TextField, useAction, useLoad } from "@/components/ui";
import { api } from "@/lib/api";
import { inr } from "@/lib/format";
import { LOCALES, useI18n } from "@/lib/i18n";

type Draft = {
  id: string; label: string; invoice_date: string | null; due_date: string | null; notes: string | null; payment_instructions: string | null; locale: string;
  total: string; row_version: number; terms_list: Term[]; buyer: { name: string; address: string | null; gstin: string | null };
};

function Form({ d, onDone }: { d: Draft; onDone: () => void }) {
  const { t } = useI18n();
  const { run, busy, fieldErrors } = useAction();
  const [terms, setTerms] = useState(d.terms_list);
  const [f, set] = useForm({
    label: d.label, invoice_date: d.invoice_date ?? "", due_date: d.due_date ?? "", locale: d.locale, payment_instructions: d.payment_instructions ?? "", notes: d.notes ?? "",
    name: d.buyer.name, address: d.buyer.address ?? "", gstin: d.buyer.gstin ?? "",
  });
  return (
    <form className="grid gap-3 sm:grid-cols-2" onSubmit={async (e) => {
      e.preventDefault();
      const { name, address, gstin, ...rest } = f;
      const body = { ...clean(rest), buyer: clean({ name, address, gstin }), terms_list: terms, row_version: d.row_version };
      if (await run(() => api.patch(`/invoices/${d.id}`, body), t("common.saved"))) onDone();
    }}>
      <p className="muted sm:col-span-2">{t("invoice.edit_hint", { amount: inr(d.total) })}</p>
      <TextField label={t("finance.invoice_label")} required maxLength={200} value={f.label} onChange={set("label")} />
      <SelectField label={t("common.language")} value={f.locale} onChange={set("locale")} options={LOCALES.map((l) => ({ value: l.code, label: l.label }))} />
      <TextField label={t("finance.invoice_date")} type="date" value={f.invoice_date} onChange={set("invoice_date")} hint={t("invoice.date_hint")} />
      <TextField label={t("common.due_date")} type="date" value={f.due_date} onChange={set("due_date")} hint={t("invoice.due_hint")} error={fieldErrors.due_date} />
      <TextField label={t("quote.buyer_name")} required value={f.name} onChange={set("name")} />
      <TextField label={t("common.gstin")} value={f.gstin} onChange={set("gstin")} />
      <TextField className="sm:col-span-2" label={t("quote.buyer_address")} value={f.address} onChange={set("address")} />
      <TextArea className="sm:col-span-2" label={t("finance.payment_instructions")} value={f.payment_instructions} onChange={set("payment_instructions")} />
      <TextArea className="sm:col-span-2" label={t("common.notes")} value={f.notes} onChange={set("notes")} />
      <div className="sm:col-span-2"><TermsPicker value={terms} onChange={setTerms} locale={f.locale} /></div>
      <Button type="submit" busy={busy} className="sm:col-span-2">{t("common.save")}</Button>
    </form>
  );
}

/** What can be set on a draft invoice. Its amount comes from the quotation and the payment split. */
export function EditInvoice({ id, onDone }: { id: string; onDone: () => void }) {
  const res = useLoad((s) => api.get<Draft>(`/invoices/${id}`, s), [id]);
  if (res.error) return <ErrorNote error={res.error} onRetry={res.reload} />;
  return res.data ? <Form d={res.data} onDone={onDone} /> : <Loading />;
}

/** Another payment split for what is not invoiced yet. */
export function SplitRest({ projectId, drafts, rest, onDone }: { projectId: string; drafts: { label: string; total: string; due_date: string | null }[]; rest: number; onDone: () => void }) {
  const { t } = useI18n();
  const { run, busy } = useAction();
  const [parts, setParts] = useState<SplitPart[]>(drafts.length ? drafts.map((d) => ({ label: d.label, percent: null, amount: d.total, due_note: null, due_date: d.due_date }))
    : [{ label: t("billing.full"), percent: "100", amount: null, due_note: null, due_date: null }]);
  return (
    <form className="grid gap-4" onSubmit={async (e) => {
      e.preventDefault();
      const body = { parts: parts.map(({ label, percent, amount, due_date }) => ({ label, percent, amount, due_date })) };
      if (await run(() => api.put(`/projects/${projectId}/invoice-split`, body), t("common.saved"))) onDone();
    }}>
      <p className="notice">{t("billing.rest_hint", { amount: inr(rest) })}</p>
      <SplitEditor ofRest parts={parts} onChange={setParts} total={rest} />
      <Button type="submit" busy={busy} disabled={!splitOk(parts, rest, true)}>{t("common.save")}</Button>
    </form>
  );
}
