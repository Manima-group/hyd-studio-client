"use client";

import { ReceiptIndianRupee } from "lucide-react";
import { useSearchParams } from "next/navigation";
import { useState } from "react";

import { EditInvoice } from "@/components/invoice-edit";
import { InvoiceTable, type Invoice, type InvoiceOfProject } from "@/components/invoice-table";
import { RecordPayment } from "@/components/record-payment";
import { Empty, ErrorNote, Loading, Metric, Metrics, Modal, PageHead, Pager, Panel, TextField, useLoad } from "@/components/ui";
import { api, qs } from "@/lib/api";
import { inr } from "@/lib/format";
import { useDebounced } from "@/lib/hooks";
import { useI18n } from "@/lib/i18n";
import { usePaged } from "@/lib/paged";
import { useSession } from "@/lib/session";

/** Where an invoice stands, in the order it goes through. */
const STAGES = ["waiting", "ready", "sent", "overdue", "paid", "cancelled"] as const;
type Stage = (typeof STAGES)[number];
type Summary = { quotations: number; quotations_approved: number; stages: Partial<Record<Stage, { count: number; total: string; balance: string }>> };

function Invoices({ search }: { search: string }) {
  const { t } = useI18n();
  const { me } = useSession();
  const [q, setQ] = useState(search); // a quotation's number, when coming from that quotation
  const [stage, setStage] = useState<Stage | "">("");
  const [dialog, setDialog] = useState<{ edit: string } | { pay: InvoiceOfProject } | null>(null);
  const summary = useLoad((s) => api.get<Summary>("/invoices/summary", s), []);
  const sought = useDebounced(q);
  const found = useLoad((s) => api.get<Summary>(`/invoices/summary${qs({ q: sought })}`, s), [sought]); // the counts on the filters follow the search
  const list = usePaged<InvoiceOfProject>("/invoices", { q, stage });
  const done = () => { setDialog(null); summary.reload(); found.reload(); list.reload(); };
  const n = (...of: Stage[]) => of.reduce((a, s) => a + (summary.data?.stages[s]?.count ?? 0), 0);
  const owed = (...of: Stage[]) => of.reduce((a, s) => a + Number(summary.data?.stages[s]?.balance ?? 0), 0);
  const hits = (...of: Stage[]) => of.reduce((a, s) => a + (found.data?.stages[s]?.count ?? 0), 0);
  const chip = (id: Stage | "", label: string, count: number) => (
    <button key={id} type="button" aria-pressed={stage === id} onClick={() => setStage(id)}
      className={`min-h-9 rounded-full border px-3.5 text-[13px] font-medium ${stage === id ? "border-ink bg-ink text-white" : "border-line bg-white hover:border-ink"}`}>{label} <span className="tabular-nums">({count})</span></button>
  );
  return (
    <>
      <PageHead title={t("nav.invoices")} subtitle={t("invoices.subtitle")} />
      {summary.data ? <Metrics>
        <Metric label={t("nav.quotations")} value={summary.data.quotations} hint={t("invoices.approved_n", { n: summary.data.quotations_approved })} href={me?.modules.includes("quotations") ? "/quotations" : undefined} />
        <Metric label={t("nav.invoices")} value={n("waiting", "ready", "sent", "overdue", "paid")} hint={t("invoices.sent_and_drafts", { sent: n("sent", "overdue", "paid"), drafts: n("waiting", "ready") })} strong />
        <Metric label={t("invoices.to_receive")} value={inr(owed("sent", "overdue"))} hint={t("invoices.count_n", { n: n("sent", "overdue") })} />
        <Metric label={t("status.overdue")} value={inr(owed("overdue"))} hint={t("invoices.count_n", { n: n("overdue") })} />
      </Metrics> : summary.error ? <ErrorNote error={summary.error} onRetry={summary.reload} /> : <Loading />}
      <Panel title={t("invoices.all")} icon={ReceiptIndianRupee}>
        <div className="mb-3 grid gap-3">
          <TextField label={t("common.search")} value={q} onChange={(e) => setQ(e.target.value)} hint={t("invoices.search_hint")} />
          <div role="group" aria-label={t("common.status")} className="flex flex-wrap gap-2">
            {chip("", t("common.all"), hits(...STAGES))}
            {STAGES.filter((s) => hits(s) || s === stage).map((s) => chip(s, t(`invoices.stage_${s}`), hits(s)))}
          </div>
        </div>
        {list.error ? <ErrorNote error={list.error} onRetry={list.reload} /> : !list.data ? <Loading />
          : list.data.items.length === 0 ? <Empty>{t(q || stage ? "invoices.none_found" : "invoices.none")}</Empty>
            : <InvoiceTable invoices={list.data.items} onEdit={(id) => setDialog({ edit: id })} onPay={(i: Invoice) => setDialog({ pay: i as InvoiceOfProject })} onDone={done} />}
        <Pager page={list.data} onChange={list.setOffset} />
      </Panel>
      <Modal open={dialog !== null} onClose={() => setDialog(null)} wide title={t(dialog && "pay" in dialog ? "finance.record_payment" : "invoice.edit")}>
        {dialog && "edit" in dialog ? <EditInvoice id={dialog.edit} onDone={done} /> : null}
        {dialog && "pay" in dialog ? <><RecordPayment invoices={[dialog.pay]} onDone={done} /><p className="muted mt-3">{t("finance.verify_other")}</p></> : null}
      </Modal>
    </>
  );
}

/** Every invoice of every project, with the quotation it came from and its next step. */
export default function InvoicesPage() {
  const search = useSearchParams().get("q") ?? "";
  return <Invoices key={search} search={search} />;
}
