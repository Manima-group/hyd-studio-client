"use client";

import { Fragment, useState } from "react";

import { ActionButton, ACTIONS_ROW, MediaUploader, clean, useForm, type Media, type TabProps } from "@/components/project/common";
import { EditInvoice, SplitRest } from "@/components/invoice-edit";
import type { QVersion } from "@/components/project/quotations";
import { ViewButton } from "@/components/review-sheet";
import {
  Button, Empty, ErrorNote, Line, Loading, Metric, Metrics, Modal, Panel, SelectField, StatusTag, TextArea, TextField, useAction, useLoad,
} from "@/components/ui";
import { Num, Row, Table } from "@/components/ui/table";
import { api, newIdempotencyKey } from "@/lib/api";
import { addDaysISO, fmtDate, inr, todayISO } from "@/lib/format";
import { LOCALES, useI18n } from "@/lib/i18n";
import { useSession } from "@/lib/session";

export const METHODS = ["cash", "upi", "bank_transfer", "cheque", "other"];
type Invoice = {
  id: string; number: string | null; kind: string; label: string; status: string; invoice_date: string | null; due_date: string | null; net: string; tax: string;
  total: string; paid: string; balance: string; overdue: boolean; pending_verification: string; cancel_reason: string | null; has_pdf?: boolean;
  document_media_id: string | null; auto: boolean; ready: boolean; credited: string; credit_notes: CreditNote[];
};
type CreditNote = { id: string; number: string | null; status: string; reason: string; total: string; note_date: string | null };
type Payment = {
  id: string; kind: string; amount: string; method: string; reference: string | null; paid_on: string; status: string; notes: string | null;
  duplicate_warning: boolean; rejection_reason: string | null; reversal_reason: string | null; recorded_by: string; proof_media_id: string | null;
  allocations: { invoice_id: string; invoice_number: string; amount: string }[]; unallocated: string;
  receipt: { id: string; number: string; status: string } | null;
};
type VendorPayment = { id: string; amount: string; method: string; reference: string | null; paid_on: string; status: string; vendor_name?: string | null; bill_id: string | null };

function NewInvoice({ project, onDone }: { project: TabProps["project"]; onDone: () => void }) {
  const { t } = useI18n();
  const { run, busy, fieldErrors } = useAction();
  const accepted = useLoad((s) => (project.accepted_quotation_version_id
    ? api.get<QVersion>(`/quotation-versions/${project.accepted_quotation_version_id}`, s) : Promise.resolve(null)), [project.accepted_quotation_version_id]);
  const [mode, setMode] = useState<"percent" | "amount">("percent");
  const [f, set] = useForm({
    kind: "advance", label: "", percent: "", amount: "", milestone_id: "", invoice_date: todayISO(), due_date: addDaysISO(7),
    notes: "", payment_instructions: "", locale: "en",
  });
  const milestones = (accepted.data?.snapshot.milestones ?? []) as unknown as { id: string; label: string; percent: string | null; amount: string | null }[];
  return (
    <form className="grid gap-3 sm:grid-cols-2" onSubmit={async (e) => {
      e.preventDefault();
      const body = { ...clean(f), percent: mode === "percent" ? f.percent || null : null, amount: mode === "amount" ? f.amount || null : null };
      if (await run(() => api.post(`/projects/${project.id}/invoices`, body), t("finance.invoice_drafted"))) onDone();
    }}>
      <SelectField label={t("finance.invoice_kind")} value={f.kind} onChange={set("kind")}
        options={["advance", "milestone", "progress", "partial", "final"].map((k) => ({ value: k, label: t(`invoice_kind.${k}`) }))} />
      <TextField label={t("finance.invoice_label")} required value={f.label} onChange={set("label")} />
      {milestones.length ? <SelectField className="sm:col-span-2" label={t("quote.milestone")} value={f.milestone_id} onChange={set("milestone_id")} placeholder={t("common.none")}
        options={milestones.map((m) => ({ value: m.id, label: `${m.label} (${m.percent ? `${Number(m.percent)}%` : inr(m.amount)})` }))} /> : null}
      <SelectField label={t("finance.basis")} value={mode} onChange={(e) => setMode(e.target.value as "percent" | "amount")}
        options={[{ value: "percent", label: t("finance.percent_of_contract") }, { value: "amount", label: t("finance.fixed_amount") }]} />
      {mode === "percent" ? <TextField label="%" type="number" min="0.001" max="100" step="0.001" required value={f.percent} onChange={set("percent")} error={fieldErrors.percent} />
        : <TextField label={t("finance.amount_incl_tax")} type="number" min="0.01" step="0.01" required value={f.amount} onChange={set("amount")} error={fieldErrors.amount} />}
      <TextField label={t("finance.invoice_date")} type="date" required value={f.invoice_date} onChange={set("invoice_date")} />
      <TextField label={t("common.due_date")} type="date" required value={f.due_date} onChange={set("due_date")} />
      <SelectField label={t("common.language")} value={f.locale} onChange={set("locale")} options={LOCALES.map((l) => ({ value: l.code, label: l.label }))} />
      <TextArea className="sm:col-span-2" label={t("finance.payment_instructions")} value={f.payment_instructions} onChange={set("payment_instructions")} />
      <TextArea className="sm:col-span-2" label={t("common.notes")} value={f.notes} onChange={set("notes")} />
      <Button type="submit" busy={busy} className="sm:col-span-2">{t("finance.create_draft")}</Button>
    </form>
  );
}

function RecordPayment({ project, invoices, onDone }: { project: TabProps["project"]; invoices: Invoice[]; onDone: () => void }) {
  const { t } = useI18n();
  const { run, busy, fieldErrors } = useAction();
  const [key] = useState(newIdempotencyKey);
  const [f, set] = useForm({ amount: "", method: "upi", reference: "", paid_on: todayISO(), notes: "" });
  const [proof, setProof] = useState<Media | null>(null);
  const open = invoices.filter((i) => ["issued", "partially_paid"].includes(i.status));
  const [alloc, setAlloc] = useState<Record<string, string>>({});
  const allocated = Object.values(alloc).reduce((s, v) => s + Number(v || 0), 0);
  return (
    <form className="grid gap-3 sm:grid-cols-2" onSubmit={async (e) => {
      e.preventDefault();
      const allocations = Object.entries(alloc).filter(([, v]) => Number(v) > 0).map(([invoice_id, amount]) => ({ invoice_id, amount }));
      const r = await run(() => api.post(`/projects/${project.id}/payments`, { ...clean(f), proof_media_id: proof?.id ?? null, allocations }, key),
        t("finance.payment_recorded"));
      if (r) onDone();
    }}>
      <TextField label={t("common.amount")} type="number" min="0.01" step="0.01" required value={f.amount} onChange={set("amount")} error={fieldErrors.amount} />
      <SelectField label={t("finance.method")} value={f.method} onChange={set("method")} options={METHODS.map((m) => ({ value: m, label: t(`method.${m}`) }))} />
      <TextField label={t("finance.reference")} value={f.reference} onChange={set("reference")} hint={t("finance.reference_hint")} />
      <TextField label={t("finance.paid_on")} type="date" required value={f.paid_on} onChange={set("paid_on")} />
      {open.length ? (
        <fieldset className="rounded-lg border border-line p-3 sm:col-span-2">
          <legend className="field-label px-1">{t("finance.allocate")}</legend>
          {open.map((i) => (
            <div key={i.id} className="grid grid-cols-[1fr_140px] items-end gap-2">
              <span className="text-[13px]">{i.number} · {i.label} <span className="muted">({t("finance.balance")} {inr(i.balance)})</span></span>
              <TextField label={t("common.amount")} type="number" min="0" step="0.01" value={alloc[i.id] ?? ""} onChange={(e) => setAlloc({ ...alloc, [i.id]: e.target.value })} />
            </div>
          ))}
          <p className={allocated > Number(f.amount || 0) ? "text-bad mt-1 text-xs" : "muted mt-1"}>{t("finance.allocated", { amount: inr(allocated) })}</p>
        </fieldset>
      ) : null}
      <div className="sm:col-span-2">
        <MediaUploader projectId={project.id} kind="evidence" multiple={false} label={t("finance.attach_proof")} onUploaded={(m) => setProof(m[0])} />
        {proof ? <p className="muted mt-1">{proof.original_name}</p> : null}
      </div>
      <TextArea className="sm:col-span-2" label={t("common.notes")} value={f.notes} onChange={set("notes")} />
      <p className="muted sm:col-span-2">{t("finance.verify_note")}</p>
      <Button type="submit" busy={busy} className="sm:col-span-2">{t("finance.record_payment")}</Button>
    </form>
  );
}

function Refund({ project, payment, onDone }: { project: TabProps["project"]; payment: Payment; onDone: () => void }) {
  const { t } = useI18n();
  const { run, busy } = useAction();
  const [f, set] = useForm({ amount: "", method: payment.method, reference: "", paid_on: todayISO(), notes: "" });
  return (
    <form className="grid gap-3 sm:grid-cols-2" onSubmit={async (e) => {
      e.preventDefault();
      if (await run(() => api.post(`/projects/${project.id}/refunds`, { ...clean(f), original_payment_id: payment.id }), t("finance.refund_recorded"))) onDone();
    }}>
      <TextField label={t("common.amount")} type="number" min="0.01" max={payment.amount} step="0.01" required value={f.amount} onChange={set("amount")} />
      <SelectField label={t("finance.method")} value={f.method} onChange={set("method")} options={METHODS.map((m) => ({ value: m, label: t(`method.${m}`) }))} />
      <TextField label={t("finance.reference")} value={f.reference} onChange={set("reference")} />
      <TextField label={t("finance.paid_on")} type="date" required value={f.paid_on} onChange={set("paid_on")} />
      <TextArea className="sm:col-span-2" label={t("common.reason")} required value={f.notes} onChange={set("notes")} />
      <Button type="submit" busy={busy} className="sm:col-span-2">{t("finance.record_refund")}</Button>
    </form>
  );
}

function VendorPayments({ project }: TabProps) {
  const { t, locale } = useI18n();
  const { can } = useSession();
  const list = useLoad((s) => api.get<VendorPayment[]>(`/projects/${project.id}/vendor-payments`, s), [project.id]);
  if (list.error) return <ErrorNote error={list.error} />;
  return (
    <Panel title={t("finance.vendor_payments")}>
      {!list.data ? <Loading /> : list.data.length === 0 ? <Empty>{t("finance.no_vendor_payments")}</Empty> : list.data.map((v) => (
        <Line key={v.id} title={<>{inr(v.amount)} · {t(`method.${v.method}`)}</>} hint={[v.vendor_name, v.reference, fmtDate(v.paid_on, locale)].filter(Boolean).join(" · ")}
          right={<div className={ACTIONS_ROW}><StatusTag status={v.status} />
            {v.status !== "reversed" && can("vendorpayments.manage", project.id) ?
              <ActionButton path={`/vendor-payments/${v.id}/reverse`} label={t("finance.reverse")} reason={t("common.reason")} variant="ghost" onDone={list.reload} /> : null}
          </div>} />
      ))}
      <p className="muted mt-2">{t("finance.vendor_payment_hint")}</p>
    </Panel>
  );
}

function Breakdown({ project }: TabProps) {
  const { t } = useI18n();
  const [by, setBy] = useState("category");
  const res = useLoad((s) => api.get<{ key: string; amount: string }[]>(`/projects/${project.id}/expense-breakdown?by=${by}`, s), [project.id, by]);
  return (
    <Panel title={t("finance.expense_breakdown")} actions={<SelectField label={t("finance.group_by")} className="w-40" value={by} onChange={(e) => setBy(e.target.value)}
      options={["category", "vendor", "month"].map((k) => ({ value: k, label: t(`finance.by_${k}`) }))} />}>
      {res.error ? <ErrorNote error={res.error} /> : !res.data ? <Loading /> : res.data.length === 0 ? <Empty>{t("finance.no_expenses")}</Empty> :
        res.data.map((r) => <Line key={r.key} title={by === "category" ? t(`bill_cat.${r.key}`) : r.key} right={inr(r.amount)} />)}
    </Panel>
  );
}

const DETAIL = ["outstanding_invoiced", "pending_verification", "overdue", "budget", "approved_expenses", "committed_po", "vendor_outstanding", "projected_final_cost", "projected_margin"];

/** What the project is worth, what came in and what went out. The API leaves out costs and margins the person may not see. */
function Figures({ project }: { project: TabProps["project"] }) {
  const { t } = useI18n();
  const res = useLoad((s) => api.get<Record<string, string | boolean>>(`/projects/${project.id}/finance-summary`, s), [project.id]);
  if (res.error) return <ErrorNote error={res.error} onRetry={res.reload} />;
  const f = res.data;
  if (!f) return <Loading />;
  const money = (k: string) => (f[k] === undefined || f[k] === null ? "—" : inr(f[k] as string));
  const more = DETAIL.filter((k) => f[k] !== undefined && f[k] !== null);
  return (
    <>
      <Metrics>
        <Metric label={t("finance.contract_value")} value={money("contract_value")} />
        <Metric label={t("portal.invoiced")} value={money("invoiced")} />
        <Metric label={t("finance.received")} value={money("verified_collections")} strong />
        {f.vendor_paid === undefined ? null : <Metric label={t("finance.vendor_paid")} value={money("vendor_paid")} />}
      </Metrics>
      {more.length ? <Panel title={t("finance.summary")}>
        <dl className="grid grid-cols-2 gap-x-4 gap-y-2.5 sm:grid-cols-3 lg:grid-cols-5">
          {more.map((k) => <div key={k}><dt className="muted">{t(`finance.${k}`)}</dt><dd className="font-semibold tabular-nums">{money(k)}</dd></div>)}
        </dl>
        {f.overrun ? <p className="notice mt-3">{t("finance.overrun_warning")}</p> : null}
      </Panel> : null}
    </>
  );
}

export function FinanceTab({ project, reload }: TabProps) {
  const { t, locale } = useI18n();
  const { can, me } = useSession();
  const invoices = useLoad((s) => api.get<Invoice[]>(`/projects/${project.id}/invoices`, s), [project.id]);
  const payments = useLoad((s) => api.get<Payment[]>(`/projects/${project.id}/payments`, s), [project.id]);
  const [dialog, setDialog] = useState<"invoice" | "payment" | "split" | { edit: string } | Payment | null>(null);
  const done = () => { setDialog(null); invoices.reload(); payments.reload(); reload(); };
  const manageInv = can("invoices.manage", project.id);
  const agreed = Boolean(project.accepted_quotation_version_id);
  const drafts = (invoices.data ?? []).filter((i) => i.auto && i.status === "draft");
  // What is not invoiced yet. While automatic drafts exist they are all of it.
  const rest = drafts.reduce((a, i) => a + Number(i.total), 0);
  const verify = can("payments.verify", project.id);
  return (
    <div className="grid gap-[18px]">
      <Figures project={project} />
      <Panel title={t("finance.invoices")} sub={drafts.length ? t(agreed ? "invoice.auto_agreed" : "invoice.auto_waiting") : undefined}
        actions={manageInv && agreed && invoices.data ? (rest > 0 ? <Button variant="secondary" onClick={() => setDialog("split")}>{t("billing.change_split")}</Button>
          : invoices.data.some((i) => i.auto) ? null : <Button onClick={() => setDialog("invoice")}>{t("finance.new_invoice")}</Button>) : null}>
        {!agreed && !drafts.length ? <p className="notice mb-2">{t("finance.no_contract")}</p> : null}
        {invoices.error ? <ErrorNote error={invoices.error} /> : !invoices.data ? <Loading /> : (
          invoices.data.length === 0 ? <Empty>{t("finance.no_invoices")}</Empty> : (
            <Table label={t("finance.invoices")} head={[t("finance.invoice"), t("common.due_date"), { label: t("common.total"), num: true }, { label: t("finance.paid"), num: true }, { label: t("finance.balance"), num: true }, ""]}>
              {invoices.data.map((i) => (
                <Fragment key={i.id}>
                  <Row item={i.id} title={i.number ? `${i.number} · ${i.label}` : i.label}
                    hint={[i.invoice_date ? fmtDate(i.invoice_date, locale) : null, Number(i.tax) ? t("billing.with_gst", { amount: inr(i.tax) }) : t("billing.without_gst")].filter(Boolean).join(" · ")}>
                    <td>{i.due_date ? fmtDate(i.due_date, locale) : t("invoice.due_on_send")}{i.overdue ? <span className="tag-bad ml-1">{t("status.overdue")}</span> : null}</td>
                    <Num>{inr(i.total)}{Number(i.credited) ? <span className="muted block">−{inr(i.credited)} {t("invoice.credited")}</span> : null}</Num><Num>{inr(i.paid)}</Num><Num>{inr(i.balance)}</Num>
                    <td><div className={ACTIONS_ROW}>
                      <StatusTag status={i.status} />
                      <ViewButton of={{ kind: "invoice", id: i.id }} name={i.label} />
                      {i.status === "draft" && manageInv ? <Button variant="secondary" className="min-h-8 px-2.5 text-xs" aria-label={`${t("common.edit")}: ${i.label}`} onClick={() => setDialog({ edit: i.id })}>{t("common.edit")}</Button> : null}
                      {i.status === "draft" && i.ready && manageInv ? <ActionButton path={`/invoices/${i.id}/issue`} check={{ kind: "invoice", id: i.id }} label={t("finance.issue")} variant="primary" confirm={t("finance.issue_confirm")} onDone={done} /> : null}
                      {(i.status === "issued" || (i.status === "draft" && !i.auto)) && manageInv && Number(i.paid) === 0 && Number(i.credited) === 0 ?
                        <ActionButton path={`/invoices/${i.id}/cancel`} label={t("common.cancel")} reason={t("common.reason")} variant="ghost" onDone={done} /> : null}
                      {i.document_media_id || i.status === "draft" ? <a className="btn-ghost min-h-8 px-2 text-xs" href={`/api/v1/invoices/${i.id}/pdf?inline=true`} target="_blank" rel="noreferrer">{t("common.pdf")}</a> : null}
                    </div></td>
                  </Row>
                  {i.credit_notes.map((c) => (
                    <Row key={c.id} item={c.id} title={`↳ ${t("approval_kind.credit_note")}${c.number ? ` ${c.number}` : ""}`} hint={`${i.number} · ${c.reason}`}>
                      <td>{c.note_date ? fmtDate(c.note_date, locale) : "—"}</td><Num>−{inr(c.total)}</Num><Num>—</Num><Num>—</Num>
                      <td><div className={ACTIONS_ROW}><StatusTag status={c.status} /><ViewButton of={{ kind: "credit_note", id: c.id }} />
                        {c.status === "draft" && manageInv ? <ActionButton path={`/credit-notes/${c.id}/issue`} check={{ kind: "credit_note", id: c.id }} label={t("invoice.issue_credit")} variant="primary" confirm={t("invoice.issue_credit_confirm")} onDone={done} /> : null}
                        <a className="btn-ghost min-h-8 px-2 text-xs" href={`/api/v1/credit-notes/${c.id}/pdf?inline=true`} target="_blank" rel="noreferrer">{t("common.pdf")}</a></div></td>
                    </Row>
                  ))}
                </Fragment>
              ))}
            </Table>
          )
        )}
      </Panel>

      <Panel title={t("finance.payments")} actions={can("payments.record", project.id) ? <Button onClick={() => setDialog("payment")}>{t("finance.record_payment")}</Button> : null}>
        {payments.error ? <ErrorNote error={payments.error} /> : !payments.data ? <Loading /> : payments.data.length === 0 ? <Empty>{t("finance.no_payments")}</Empty> :
          payments.data.map((p) => (
            <Line key={p.id} item={p.id} title={<>{p.kind === "refund" ? `${t("finance.refund")} · ` : ""}{inr(p.amount)} · {t(`method.${p.method}`)} · {fmtDate(p.paid_on, locale)}</>}
              hint={<>
                {p.reference ?? t("finance.no_reference")}{p.allocations.length ? ` · ${p.allocations.map((a) => `${a.invoice_number}: ${inr(a.amount)}`).join(", ")}` : ""}
                {Number(p.unallocated) > 0 ? ` · ${t("finance.unallocated")}: ${inr(p.unallocated)}` : ""}
                {p.duplicate_warning ? <span className="tag-warn ml-1">{t("finance.possible_duplicate")}</span> : null}
                {p.rejection_reason ? <span className="block text-bad">{p.rejection_reason}</span> : null}
                {p.reversal_reason ? <span className="block">{t("finance.reversal_reason")}: {p.reversal_reason}</span> : null}
                {p.proof_media_id ? <a className="ml-1 underline" href={`/api/v1/media/${p.proof_media_id}/file`} target="_blank" rel="noreferrer">{t("finance.proof")}</a> : null}
              </>}
              right={<div className={ACTIONS_ROW}>
                <StatusTag status={p.status} />
                <ViewButton of={{ kind: "payment", id: p.id }} />
                {p.status === "pending" && verify && p.recorded_by !== me?.id ? <>
                  <ActionButton path={`/payments/${p.id}/verify`} check={{ kind: "payment", id: p.id }} label={t("common.verify")} variant="primary" onDone={done} />
                  <ActionButton path={`/payments/${p.id}/reject`} label={t("common.reject")} reason={t("common.reason")} variant="ghost" onDone={done} />
                </> : null}
                {p.status === "verified" && p.kind === "payment" && can("payments.record", project.id) ? <>
                  <ActionButton path={`/payments/${p.id}/request-reversal`} label={t("finance.request_reversal")} reason={t("common.reason")} variant="ghost" onDone={done} />
                  <Button variant="ghost" className="min-h-8 px-2 text-xs" onClick={() => setDialog(p)}>{t("finance.refund")}</Button>
                </> : null}
                {p.status === "reversal_pending" && verify ? <>
                  <ActionButton path={`/payments/${p.id}/decide-reversal`} body={{ approve: true }} check={{ kind: "payment_reversal", id: p.id }} label={t("finance.approve_reversal")} variant="danger" onDone={done} />
                  <ActionButton path={`/payments/${p.id}/decide-reversal`} body={{ approve: false }} label={t("finance.keep_payment")} onDone={done} />
                </> : null}
                {p.receipt ? <a className="btn-ghost min-h-8 px-2 text-xs" href={`/api/v1/receipts/${p.receipt.id}/pdf`} target="_blank" rel="noreferrer">
                  {t("finance.receipt")} {p.receipt.number}</a> : null}
              </div>} />
          ))}
      </Panel>

      <div className="grid gap-4 lg:grid-cols-2">
        {can("vendorpayments.manage", project.id) || can("finance.view", project.id) ? <VendorPayments project={project} reload={reload} /> : null}
        {can("costing.view", project.id) ? <Breakdown project={project} reload={reload} /> : null}
      </div>

      <Modal open={dialog !== null} onClose={() => setDialog(null)} wide
        title={dialog === "invoice" ? t("finance.new_invoice") : dialog === "split" ? t("billing.change_split") : dialog && typeof dialog === "object" && "edit" in dialog ? t("invoice.edit") : dialog === "payment" ? t("finance.record_payment") : t("finance.refund")}>
        {dialog === "invoice" ? <NewInvoice project={project} onDone={done} /> : null}
        {dialog === "payment" ? <RecordPayment project={project} invoices={invoices.data ?? []} onDone={done} /> : null}
        {dialog === "split" ? <SplitRest projectId={project.id} drafts={drafts} rest={rest} onDone={done} /> : null}
        {dialog && typeof dialog === "object" && "edit" in dialog ? <EditInvoice id={dialog.edit} onDone={done} /> : null}
        {dialog && typeof dialog === "object" && !("edit" in dialog) ? <Refund project={project} payment={dialog} onDone={done} /> : null}
      </Modal>
    </div>
  );
}
