"use client";

import { CalendarCheck } from "lucide-react";
import { useState } from "react";

import { TicketTable, type Ticket } from "@/components/tickets";
import { Empty, ErrorNote, Loading, PageHead, Pager, Panel, SelectField, useLoad } from "@/components/ui";
import { api, items, qs, type Page } from "@/lib/api";
import { useI18n } from "@/lib/i18n";

const STATUSES = ["open", "assigned", "scheduled", "in_progress", "resolved", "verified", "closed", "reopened"];

export default function ServicePage() {
  const { t } = useI18n();
  const [status, setStatus] = useState("");
  const [offset, setOffset] = useState(0);
  const res = useLoad((s) => api.get<Ticket[] | Page<Ticket>>(`/service-tickets${qs({ status, limit: 50, offset })}`, s), [status, offset]);
  return (
    <>
      <PageHead title={t("nav.service")} />
      <Panel title={t("nav.service")} icon={CalendarCheck} sub={t("service.intro")} actions={
        <SelectField className="w-44" label={t("common.status")} value={status} onChange={(e) => { setStatus(e.target.value); setOffset(0); }} placeholder={t("common.all")}
          options={STATUSES.map((s) => ({ value: s, label: t(`status.${s}`) }))} />}>
        {res.error ? <ErrorNote error={res.error} onRetry={res.reload} /> : !res.data ? <Loading /> : items(res.data).length === 0 ? <Empty>{t("quality.no_tickets")}</Empty> :
          <TicketTable tickets={items(res.data)} onChange={res.reload} />}
        {res.data && !Array.isArray(res.data) ? <Pager page={res.data} onChange={setOffset} /> : null}
      </Panel>
    </>
  );
}
