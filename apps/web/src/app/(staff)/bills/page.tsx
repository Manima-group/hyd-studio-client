"use client";

import Link from "next/link";
import { useState } from "react";

import type { Bill } from "@/components/project/bills";
import { Button, Empty, ErrorNote, Line, Loading, PageHead, Pager, Panel, SelectField, StatusTag } from "@/components/ui";
import { api, qs, type Page } from "@/lib/api";
import { fmtDate, inr } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import { usePaged } from "@/lib/paged";
import { resolveLink } from "@/lib/links";

const STATUSES = ["submitted", "project_verified", "accounts_reviewed", "approved", "partially_paid", "paid", "returned", "rejected", "reversed", "draft"];

export default function BillsPage() {
  const { t, locale } = useI18n();
  const [status, setStatus] = useState("");
  const res = usePaged<Bill>("/bills", { status });
  return (
    <>
      <PageHead title={t("nav.bills")} subtitle={t("bills.subtitle")} />
      <Panel actions={<SelectField className="w-48" label={t("common.status")} value={status} onChange={(e) => setStatus(e.target.value)} placeholder={t("common.all")}
        options={STATUSES.map((s) => ({ value: s, label: t(`status.${s}`) }))} />}>
        {res.error ? <ErrorNote error={res.error} /> : !res.data ? <Loading /> : res.data.items.length === 0 ? <Empty>{t("bills.none")}</Empty> : <>
          {res.data.items.map((b) => (
            <Line key={b.id} item={b.id} title={<Link className="hover:underline" href={resolveLink(`/bills/${b.id}`, b.project_id)}>{b.vendor_name ?? t("bills.unnamed_vendor")} · {b.bill_number ?? "—"}</Link>}
              hint={`${fmtDate(b.bill_date, locale)}${b.category ? ` · ${t(`bill_cat.${b.category}`)}` : ""}${b.duplicate_flags?.length ? ` · ${t("bills.possible_duplicate")}` : ""}`}
              right={<div className="text-right"><b>{inr(b.amount)}</b><div><StatusTag status={b.status} /></div></div>} />
          ))}
          <Pager page={res.data} onChange={res.setOffset} />
        </>}
      </Panel>
    </>
  );
}
