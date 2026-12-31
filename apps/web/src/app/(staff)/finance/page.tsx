"use client";

import { FileText, Plus, Wallet } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { ActionButton, ACTIONS_ROW, clean, useForm } from "@/components/project/common";
import { METHODS } from "@/components/project/finance";
import { ViewButton } from "@/components/review-sheet";
import {
  Button, Check, Empty, ErrorNote, Loading, Metric, Metrics, PageHead, Pager, Panel, SelectField, StatusTag, TextField, useAction, useLoad,
} from "@/components/ui";
import { Num, Row, Table } from "@/components/ui/table";
import { api, newIdempotencyKey, type Page } from "@/lib/api";
import { fmtDate, inr, todayISO } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import { usePaged } from "@/lib/paged";
import { resolveLink } from "@/lib/links";
import { useSession } from "@/lib/session";

type Inv = { id: string; project_id: string; project_title: string; number: string | null; label: string; status: string; invoice_date: string | null; due_date: string | null; ready: boolean; total: string; paid: string; balance: string; overdue: boolean };
type Pay = { recorded_by: string; id: string; project_id: string; project_title: string; kind: string; amount: string; method: string; reference: string | null; paid_on: string; status: string; duplicate_warning: boolean };
type Totals = { invoiced: string; received: string; outstanding: string; vendor_paid: string; vendor_to_pay: string };

/** A payment against one open invoice. Anything more involved is recorded in the project. */
function RecordPayment({ invoices, onDone }: { invoices: Inv[]; onDone: () => void }) {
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

export default function FinancePage() {
  const { t, locale } = useI18n();
  const { can, me } = useSession();
  const [overdue, setOverdue] = useState(false);
  const totals = useLoad((s) => api.get<Totals>("/finance/overview", s), []);
  const invoices = usePaged<Inv>("/invoices", { overdue: overdue || undefined });
  const open = useLoad((s) => (can("payments.record") ? api.get<Page<Inv>>("/invoices?status=issued,partially_paid&limit=100", s) : Promise.resolve(null)), [can]);
  const payments = usePaged<Pay>("/payments");
  const done = () => { totals.reload(); invoices.reload(); open.reload(); payments.reload(); };
  const f = totals.data;
  return (
    <>
      <PageHead title={t("nav.finance")} />
      {f ? <Metrics>
        <Metric label={t("portal.invoiced")} value={inr(f.invoiced)} />
        <Metric label={t("finance.received")} value={inr(f.received)} hint={t("finance.verified_payments")} strong />
        <Metric label={t("finance.outstanding")} value={inr(f.outstanding)} hint={t("finance.outstanding_hint")} />
        <Metric label={t("finance.vendor_payments")} value={inr(f.vendor_paid)} hint={t("finance.approved_to_pay", { amount: inr(f.vendor_to_pay) })} />
      </Metrics> : totals.error ? <ErrorNote error={totals.error} onRetry={totals.reload} /> : <Loading />}
      <Panel title={t("finance.invoices")} icon={FileText} actions={<Check label={t("finance.overdue_only")} checked={overdue} onChange={(e) => setOverdue(e.target.checked)} />}>
        {invoices.error ? <ErrorNote error={invoices.error} /> : !invoices.data ? <Loading /> : invoices.data.items.length === 0 ? <Empty>{t("finance.no_invoices")}</Empty> : (
          <Table label={t("finance.invoices")} head={[t("finance.invoice"), t("reports.project"), t("common.due_date"), { label: t("common.amount"), num: true }, { label: t("finance.received"), num: true }, t("common.status")]}>
            {invoices.data.items.map((i) => (
              <Row key={i.id} item={i.id} title={<Link className="hover:underline" href={resolveLink(`/invoices/${i.id}`, i.project_id)}>{i.number ?? t("status.draft")}</Link>} hint={[i.label, i.invoice_date ? fmtDate(i.invoice_date, locale) : null].filter(Boolean).join(" · ")}>
                <td>{i.project_title}</td>
                <td className="whitespace-nowrap">{i.due_date ? fmtDate(i.due_date, locale) : "—"}</td>
                <Num>{inr(i.total)}</Num><Num>{inr(i.paid)}</Num>
                <td><StatusTag status={i.overdue ? "overdue" : i.status} label={i.status === "draft" && !i.ready ? t("invoice.waits_client") : undefined} /></td>
              </Row>
            ))}
          </Table>
        )}
        <Pager page={invoices.data} onChange={invoices.setOffset} />
      </Panel>
      <Panel title={t("portal.payments_received")} icon={Wallet}>
        {payments.error ? <ErrorNote error={payments.error} /> : !payments.data ? <Loading /> : payments.data.items.length === 0 ? <Empty>{t("finance.no_payments")}</Empty> : (
          <Table label={t("portal.payments_received")} head={[t("finance.reference"), t("reports.project"), t("common.date"), t("finance.method"), { label: t("common.amount"), num: true }, t("common.status"), ""]}>
            {payments.data.items.map((p) => (
              <Row key={p.id} item={p.id} title={<Link className="hover:underline" href={resolveLink(`/payments/${p.id}`, p.project_id)}>{p.reference ?? t("finance.no_reference")}</Link>}
                hint={p.duplicate_warning ? <span className="tag-warn whitespace-normal">{t("finance.possible_duplicate")}</span> : undefined}>
                <td>{p.project_title}</td>
                <td className="whitespace-nowrap">{fmtDate(p.paid_on, locale)}</td>
                <td>{t(`method.${p.method}`)}</td>
                <Num>{p.kind === "refund" ? "−" : ""}{inr(p.amount)}</Num>
                <td><StatusTag status={p.status} /></td>
                <td><div className={ACTIONS_ROW}>
                  <ViewButton of={{ kind: "payment", id: p.id }} name={p.reference ?? undefined} />
                  {p.status === "pending" && p.recorded_by !== me?.id && can("payments.verify", p.project_id) ? <>
                    <ActionButton path={`/payments/${p.id}/verify`} check={{ kind: "payment", id: p.id }} label={t("common.verify")} variant="primary" onDone={done} />
                    <ActionButton path={`/payments/${p.id}/reject`} label={t("common.reject")} reason={t("common.reason")} variant="ghost" onDone={done} />
                  </> : null}
                </div></td>
              </Row>
            ))}
          </Table>
        )}
        <Pager page={payments.data} onChange={payments.setOffset} />
      </Panel>
      {can("payments.record") ? <Panel title={t("finance.record_received")} icon={Plus}>
        {open.data ? <RecordPayment invoices={open.data.items} onDone={done} /> : <Loading />}
        <p className="muted mt-2">{t("finance.verify_other")}</p>
      </Panel> : null}
    </>
  );
}
