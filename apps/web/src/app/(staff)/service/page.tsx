"use client";

import { CalendarCheck } from "lucide-react";
import { useState } from "react";

import { TicketTable, type Ticket } from "@/components/tickets";
import { Empty, ErrorNote, Loading, PageHead, Pager, Panel, SelectField } from "@/components/ui";
import { items } from "@/lib/api";
import { usePaged } from "@/lib/paged";
import { useI18n } from "@/lib/i18n";

const STATUSES = ["open", "assigned", "scheduled", "in_progress", "resolved", "verified", "closed", "reopened"];

export default function ServicePage() {
  const { t } = useI18n();
  const [status, setStatus] = useState("");
  const res = usePaged<Ticket>("/service-tickets", { status });
  return (
    <>
      <PageHead title={t("nav.service")} />
      <Panel title={t("nav.service")} icon={CalendarCheck} sub={t("service.intro")} actions={
        <SelectField className="w-44" label={t("common.status")} value={status} onChange={(e) => setStatus(e.target.value)} placeholder={t("common.all")}
          options={STATUSES.map((s) => ({ value: s, label: t(`status.${s}`) }))} />}>
        {res.error ? <ErrorNote error={res.error} onRetry={res.reload} /> : !res.data ? <Loading /> : res.data.items.length === 0 ? <Empty>{t("quality.no_tickets")}</Empty> :
          <TicketTable tickets={res.data.items} onChange={res.reload} />}
        <Pager page={res.data} onChange={res.setOffset} />
      </Panel>
    </>
  );
}
