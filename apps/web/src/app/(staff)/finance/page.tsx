"use client";

import Link from "next/link";
import { useState } from "react";

import { ActionButton, ACTIONS_ROW } from "@/components/project/common";
import { ViewButton } from "@/components/review-sheet";
import { Check, Empty, ErrorNote, Line, Loading, Metric, PageHead, Panel, StatusTag, useLoad } from "@/components/ui";
import { api, qs, type Page } from "@/lib/api";
import { fmtDate, inr } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import { resolveLink } from "@/lib/links";
import { useSession } from "@/lib/session";

type Inv = { id: string; project_id: string; number: string | null; label: string; status: string; due_date: string; total: string; balance: string; overdue: boolean };
type Pay = { id: string; project_id: string; kind: string; amount: string; method: string; reference: string | null; paid_on: string; status: string; duplicate_warning: boolean };
type Dash = { finance?: { outstanding: string; overdue: string; collected_this_month: string; payments_pending_verification: number; contract_value: string } };

export default function FinancePage() {
  const { t, locale } = useI18n();
  const { can } = useSession();
  const [overdue, setOverdue] = useState(false);
  const dash = useLoad((s) => api.get<Dash>("/dashboard", s), []);
  const invoices = useLoad((s) => api.get<Page<Inv>>(`/invoices${qs({ overdue: overdue || undefined, limit: 100 })}`, s), [overdue]);
  const pending = useLoad((s) => api.get<Page<Pay>>("/payments?status=pending&limit=100", s), []);
  const f = dash.data?.finance;
  return (
    <>
      <PageHead title={t("nav.finance")} subtitle={t("finance.subtitle")} />
      {f ? <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <Metric label={t("finance.outstanding")} value={inr(f.outstanding)} />
        <Metric label={t("finance.overdue")} value={inr(f.overdue)} />
        <Metric label={t("finance.collected_this_month")} value={inr(f.collected_this_month)} />
        <Metric label={t("finance.pending_verification")} value={String(f.payments_pending_verification)} />
      </div> : null}
      <Panel title={t("finance.payments_to_verify")}>
        {pending.error ? <ErrorNote error={pending.error} /> : !pending.data ? <Loading /> : pending.data.items.length === 0 ? <Empty>{t("finance.nothing_to_verify")}</Empty> :
          pending.data.items.map((p) => (
            <Line key={p.id} item={p.id} title={<Link className="hover:underline" href={resolveLink(`/payments/${p.id}`, p.project_id)}>{inr(p.amount)} · {t(`method.${p.method}`)}</Link>}
              hint={<>{p.reference ?? t("finance.no_reference")} · {fmtDate(p.paid_on, locale)}{p.duplicate_warning ? <span className="tag-warn ml-1">{t("finance.possible_duplicate")}</span> : null}</>}
              right={can("payments.verify", p.project_id) ? <div className={ACTIONS_ROW}>
                <ViewButton of={{ kind: "payment", id: p.id }} />
                <ActionButton path={`/payments/${p.id}/verify`} check={{ kind: "payment", id: p.id }} label={t("common.verify")} variant="primary" onDone={pending.reload} />
                <ActionButton path={`/payments/${p.id}/reject`} label={t("common.reject")} reason={t("common.reason")} variant="ghost" onDone={pending.reload} />
              </div> : <StatusTag status={p.status} />} />
          ))}
      </Panel>
      <Panel title={t("finance.invoices")} actions={<Check label={t("finance.overdue_only")} checked={overdue} onChange={(e) => setOverdue(e.target.checked)} />}>
        {invoices.error ? <ErrorNote error={invoices.error} /> : !invoices.data ? <Loading /> : invoices.data.items.length === 0 ? <Empty>{t("finance.no_invoices")}</Empty> :
          invoices.data.items.map((i) => (
            <Line key={i.id} title={<Link className="hover:underline" href={resolveLink(`/invoices/${i.id}`, i.project_id)}>{i.number ?? t("status.draft")} · {i.label}</Link>}
              hint={<>{t("common.due_date")}: {fmtDate(i.due_date, locale)}{i.overdue ? <span className="tag-bad ml-1">{t("status.overdue")}</span> : null}</>}
              right={<div className="text-right"><b>{inr(i.balance)}</b><span className="muted block">{t("common.total")} {inr(i.total)}</span><StatusTag status={i.status} /></div>} />
          ))}
      </Panel>
    </>
  );
}
