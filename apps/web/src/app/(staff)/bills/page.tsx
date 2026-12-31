"use client";

import { Plus, Receipt } from "lucide-react";
import { useState } from "react";

import { BillsTable, BillStatusFilter, SubmitBill, type Bill } from "@/components/project/bills";
import { Empty, ErrorNote, Loading, PageHead, Pager, Panel } from "@/components/ui";
import { usePaged } from "@/lib/paged";
import { useI18n } from "@/lib/i18n";
import { useSession } from "@/lib/session";

export default function BillsPage() {
  const { t } = useI18n();
  const { can } = useSession();
  const [status, setStatus] = useState("");
  const res = usePaged<Bill>("/bills", { status });
  return (
    <>
      <PageHead title={t("nav.bills")} />
      <Panel title={t("nav.bills")} icon={Receipt} sub={t("bills.intro")} actions={<BillStatusFilter value={status} onChange={(v) => setStatus(v)} />}>
        {res.error ? <ErrorNote error={res.error} onRetry={res.reload} /> : !res.data ? <Loading /> : res.data.items.length === 0 ? <Empty>{t("bills.none")}</Empty> :
          <BillsTable bills={res.data.items} onDone={res.reload} showProject />}
        <Pager page={res.data} onChange={res.setOffset} />
      </Panel>
      {can("bills.submit") ? <Panel title={t("bills.new")} icon={Plus}><SubmitBill onDone={res.reload} /></Panel> : null}
    </>
  );
}
