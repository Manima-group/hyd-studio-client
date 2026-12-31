"use client";

import { Plus, Receipt } from "lucide-react";
import { useState } from "react";

import { BillsTable, BillStatusFilter, SubmitBill, type Bill } from "@/components/project/bills";
import { Empty, ErrorNote, Loading, PageHead, Pager, Panel, useLoad } from "@/components/ui";
import { api, qs, type Page } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { useSession } from "@/lib/session";

export default function BillsPage() {
  const { t } = useI18n();
  const { can } = useSession();
  const [status, setStatus] = useState("");
  const [offset, setOffset] = useState(0);
  const res = useLoad((s) => api.get<Page<Bill>>(`/bills${qs({ status, limit: 50, offset })}`, s), [status, offset]);
  return (
    <>
      <PageHead title={t("nav.bills")} />
      <Panel title={t("nav.bills")} icon={Receipt} sub={t("bills.intro")} actions={<BillStatusFilter value={status} onChange={(v) => { setStatus(v); setOffset(0); }} />}>
        {res.error ? <ErrorNote error={res.error} onRetry={res.reload} /> : !res.data ? <Loading /> : res.data.items.length === 0 ? <Empty>{t("bills.none")}</Empty> :
          <BillsTable bills={res.data.items} onDone={res.reload} showProject />}
        <Pager page={res.data} onChange={setOffset} />
      </Panel>
      {can("bills.submit") ? <Panel title={t("bills.new")} icon={Plus}><SubmitBill onDone={res.reload} /></Panel> : null}
    </>
  );
}
