"use client";

import { useState } from "react";

import { clean, useForm } from "@/components/project/common";
import { METHODS } from "@/components/project/finance";
import { Button, Empty, SelectField, TextField, useAction } from "@/components/ui";
import { api, newIdempotencyKey } from "@/lib/api";
import { inr, todayISO } from "@/lib/format";
import { useI18n } from "@/lib/i18n";

type OpenInvoice = { id: string; project_id: string; project_title: string; number: string | null; status: string; balance: string };

/** A payment against one open invoice. Anything more involved is recorded in the project. */
export function RecordPayment({ invoices, onDone }: { invoices: OpenInvoice[]; onDone: () => void }) {
  const { t } = useI18n();
  const { run, busy, fieldErrors } = useAction();
  const [key, setKey] = useState(newIdempotencyKey);
  const blank = { invoice: "", amount: "", method: "bank_transfer", reference: "", paid_on: todayISO() };
  const [f, set, setF] = useForm(blank);
  const open = invoices.filter((i) => ["issued", "partially_paid"].includes(i.status));
  if (!open.length) return <Empty>{t("finance.no_open_invoices")}</Empty>;
  const inv = open.find((i) => i.id === f.invoice) ?? open[0];
  return (
    <form className="grid items-end gap-2.5 sm:grid-cols-2 lg:grid-cols-[1.6fr_1fr_1fr_1fr_1fr_auto]" onSubmit={async (e) => {
      e.preventDefault();
      const body = { ...clean({ method: f.method, reference: f.reference, paid_on: f.paid_on }), amount: f.amount, allocations: [{ invoice_id: inv.id, amount: f.amount }] };
      if (await run(() => api.post(`/projects/${inv.project_id}/payments`, body, key), t("finance.payment_recorded"))) { setF(blank); setKey(newIdempotencyKey()); onDone(); }
    }}>
      <SelectField label={t("finance.invoice")} value={inv.id} onChange={set("invoice")}
        options={open.map((i) => ({ value: i.id, label: `${i.number} · ${i.project_title} · ${t("finance.balance")} ${inr(i.balance)}` }))} />
      <TextField label={`${t("common.amount")} (₹)`} type="number" min="0.01" step="0.01" max={inv.balance} required value={f.amount} onChange={set("amount")} error={fieldErrors.amount} />
      <SelectField label={t("finance.method")} value={f.method} onChange={set("method")} options={METHODS.map((m) => ({ value: m, label: t(`method.${m}`) }))} />
      <TextField label={t("finance.reference")} value={f.reference} onChange={set("reference")} />
      <TextField label={t("finance.paid_on")} type="date" required value={f.paid_on} onChange={set("paid_on")} />
      <Button type="submit" busy={busy}>{t("finance.record")}</Button>
    </form>
  );
}
