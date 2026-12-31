"use client";

import Link from "next/link";
import { Fragment } from "react";

import { ActionButton, ACTIONS_ROW } from "@/components/project/common";
import { ViewButton } from "@/components/review-sheet";
import { Button, StatusTag } from "@/components/ui";
import { Num, Row, Table } from "@/components/ui/table";
import { fmtDate, inr } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import { useSession } from "@/lib/session";

type CreditNote = { id: string; number: string | null; status: string; reason: string; total: string; note_date: string | null };
export type Invoice = {
  id: string; project_id: string; number: string | null; kind: string; label: string; status: string; invoice_date: string | null; due_date: string | null; net: string; tax: string;
  total: string; paid: string; balance: string; overdue: boolean; pending_verification: string; cancel_reason: string | null; has_pdf?: boolean;
  document_media_id: string | null; auto: boolean; ready: boolean; credited: string; credit_notes: CreditNote[];
};
/** An invoice in a list of several projects, with where it comes from. */
export type InvoiceOfProject = Invoice & {
  client_name: string; project_code: string; project_title: string; project_status: string; quotation_version_id: string; quotation_number: string; quotation_revision: number;
};

/** Client, quotation and project of an invoice, the last two as links. */
function Origin({ i }: { i: InvoiceOfProject }) {
  const { t } = useI18n();
  return (
    <span className="block">{i.client_name}{" · "}
      <Link className="underline" href={`/projects/${i.project_id}?tab=quotations&item=${i.quotation_version_id}&kind=quotation`}>{t("invoices.from_quotation", { number: `${i.quotation_number} R${i.quotation_revision}` })}</Link>
      {i.project_status === "quoting" ? null : <>{" · "}<Link className="underline" href={`/projects/${i.project_id}`}>{i.project_code} {i.project_title}</Link></>}
    </span>
  );
}

/** Invoices with their credit notes, and the next step for each. In a list of several projects every row says where it belongs. */
export function InvoiceTable({ invoices, projectId, onEdit, onPay, onDone }: {
  invoices: (Invoice | InvoiceOfProject)[]; projectId?: string; onEdit: (id: string) => void; onPay?: (i: Invoice) => void; onDone: () => void;
}) {
  const { t, locale } = useI18n();
  const { can } = useSession();
  return (
    <Table label={t("finance.invoices")} head={[t("finance.invoice"), t("common.due_date"), { label: t("common.total"), num: true }, { label: t("finance.paid"), num: true }, { label: t("finance.balance"), num: true }, ""]}>
      {invoices.map((i) => {
        const manage = can("invoices.manage", i.project_id);
        const waits = i.status === "draft" && !i.ready;
        return (
          <Fragment key={i.id}>
            <Row item={i.id} title={i.number ? `${i.number} · ${i.label}` : i.label}
              hint={<>{!projectId && "client_name" in i ? <Origin i={i} /> : null}
                {[i.invoice_date ? fmtDate(i.invoice_date, locale) : null, Number(i.tax) ? t("billing.with_gst", { amount: inr(i.tax) }) : t("billing.without_gst")].filter(Boolean).join(" · ")}</>}>
              <td>{i.due_date ? fmtDate(i.due_date, locale) : t("invoice.due_on_send")}{i.overdue ? <span className="tag-bad ml-1">{t("status.overdue")}</span> : null}</td>
              <Num>{inr(i.total)}{Number(i.credited) ? <span className="muted block">−{inr(i.credited)} {t("invoice.credited")}</span> : null}</Num><Num>{inr(i.paid)}</Num><Num>{inr(i.balance)}</Num>
              <td><div className={ACTIONS_ROW}>
                <StatusTag status={i.status} label={waits && !projectId ? t("invoice.waits_client") : undefined} />
                <ViewButton of={{ kind: "invoice", id: i.id }} name={i.label} />
                {i.status === "draft" && manage ? <Button variant="secondary" className="min-h-8 px-2.5 text-xs" aria-label={`${t("common.edit")}: ${i.label}`} onClick={() => onEdit(i.id)}>{t("common.edit")}</Button> : null}
                {i.status === "draft" && i.ready && manage ? <ActionButton path={`/invoices/${i.id}/issue`} check={{ kind: "invoice", id: i.id }} label={t("finance.issue")} variant="primary" confirm={t("finance.issue_confirm")} onDone={onDone} /> : null}
                {onPay && ["issued", "partially_paid"].includes(i.status) && Number(i.balance) > 0 && can("payments.record", i.project_id) ?
                  <Button className="min-h-8 px-2.5 text-xs" aria-label={`${t("finance.record_payment")}: ${i.number}`} onClick={() => onPay(i)}>{t("finance.record_payment")}</Button> : null}
                {(i.status === "issued" || (i.status === "draft" && !i.auto)) && manage && Number(i.paid) === 0 && Number(i.credited) === 0 ?
                  <ActionButton path={`/invoices/${i.id}/cancel`} label={t("common.cancel")} reason={t("common.reason")} variant="ghost" onDone={onDone} /> : null}
                {i.document_media_id || i.status === "draft" ? <a className="btn-ghost min-h-8 px-2 text-xs" href={`/api/v1/invoices/${i.id}/pdf?inline=true`} target="_blank" rel="noreferrer">{t("common.pdf")}</a> : null}
                {Number(i.pending_verification) ? <span className="muted">{t("finance.pending_verification")}: {inr(i.pending_verification)}</span> : null}
              </div></td>
            </Row>
            {i.credit_notes.map((c) => (
              <Row key={c.id} item={c.id} title={`↳ ${t("approval_kind.credit_note")}${c.number ? ` ${c.number}` : ""}`} hint={`${i.number} · ${c.reason}`}>
                <td>{c.note_date ? fmtDate(c.note_date, locale) : "—"}</td><Num>−{inr(c.total)}</Num><Num>—</Num><Num>—</Num>
                <td><div className={ACTIONS_ROW}><StatusTag status={c.status} /><ViewButton of={{ kind: "credit_note", id: c.id }} />
                  {c.status === "draft" && manage ? <ActionButton path={`/credit-notes/${c.id}/issue`} check={{ kind: "credit_note", id: c.id }} label={t("invoice.issue_credit")} variant="primary" confirm={t("invoice.issue_credit_confirm")} onDone={onDone} /> : null}
                  <a className="btn-ghost min-h-8 px-2 text-xs" href={`/api/v1/credit-notes/${c.id}/pdf?inline=true`} target="_blank" rel="noreferrer">{t("common.pdf")}</a></div></td>
              </Row>
            ))}
          </Fragment>
        );
      })}
    </Table>
  );
}
