"use client";

import Link from "next/link";
import { useState } from "react";

import type { Bill } from "@/components/project/bills";
import { Button, Empty, ErrorNote, Line, Loading, PageHead, Panel, SelectField, StatusTag, useLoad } from "@/components/ui";
import { api, qs, type Page } from "@/lib/api";
import { fmtDate, inr } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import { resolveLink } from "@/lib/links";

const STATUSES = ["submitted", "project_verified", "accounts_reviewed", "approved", "partially_paid", "paid", "returned", "rejected", "reversed", "draft"];

export default function BillsPage() {
  const { t, locale } = useI18n();
  const [status, setStatus] = useState("");
  const [offset, setOffset] = useState(0);
  const res = useLoad((s) => api.get<Page<Bill>>(`/bills${qs({ status, limit: 50, offset })}`, s), [status, offset]);
  return (
    <>
      <PageHead title={t("nav.bills")} subtitle={t("bills.subtitle")} />
      <Panel actions={<SelectField className="w-48" label={t("common.status")} value={status} onChange={(e) => { setStatus(e.target.value); setOffset(0); }} placeholder={t("common.all")}
        options={STATUSES.map((s) => ({ value: s, label: t(`status.${s}`) }))} />}>
        {res.error ? <ErrorNote error={res.error} /> : !res.data ? <Loading /> : res.data.items.length === 0 ? <Empty>{t("bills.none")}</Empty> : <>
          {res.data.items.map((b) => (
            <Line key={b.id} item={b.id} title={<Link className="hover:underline" href={resolveLink(`/bills/${b.id}`, b.project_id)}>{b.vendor_name ?? t("bills.unnamed_vendor")} · {b.bill_number ?? "—"}</Link>}
              hint={`${fmtDate(b.bill_date, locale)}${b.category ? ` · ${t(`bill_cat.${b.category}`)}` : ""}${b.duplicate_flags?.length ? ` · ${t("bills.possible_duplicate")}` : ""}`}
              right={<div className="text-right"><b>{inr(b.amount)}</b><div><StatusTag status={b.status} /></div></div>} />
          ))}
          <div className="mt-3 flex gap-2">
            <Button variant="secondary" disabled={offset === 0} onClick={() => setOffset(offset - 50)}>{t("common.previous")}</Button>
            <Button variant="secondary" disabled={offset + 50 >= res.data.total} onClick={() => setOffset(offset + 50)}>{t("common.next")}</Button>
          </div>
        </>}
      </Panel>
    </>
  );
}
