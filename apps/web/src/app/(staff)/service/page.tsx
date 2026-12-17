"use client";

import { useState } from "react";

import { TicketLine, type Ticket } from "@/components/tickets";
import { Empty, ErrorNote, Loading, PageHead, Panel, SelectField, useLoad } from "@/components/ui";
import { api } from "@/lib/api";
import { useI18n } from "@/lib/i18n";

export default function ServicePage() {
  const { t } = useI18n();
  const [status, setStatus] = useState("");
  const res = useLoad((s) => api.get<Ticket[]>(`/service-tickets${status ? `?status=${status}` : ""}`, s), [status]);
  return (
    <>
      <PageHead title={t("nav.service")} subtitle={t("service.subtitle")} />
      <Panel actions={<SelectField className="w-44" label={t("common.status")} value={status} onChange={(e) => setStatus(e.target.value)} placeholder={t("common.all")}
        options={["open", "assigned", "scheduled", "in_progress", "resolved", "verified", "closed", "reopened"].map((s) => ({ value: s, label: t(`status.${s}`) }))} />}>
        {res.error ? <ErrorNote error={res.error} /> : !res.data ? <Loading /> : res.data.length === 0 ? <Empty>{t("quality.no_tickets")}</Empty> :
          res.data.map((x) => <TicketLine key={x.id} ticket={x} onChange={res.reload} />)}
      </Panel>
    </>
  );
}
