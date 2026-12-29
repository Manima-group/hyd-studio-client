"use client";

import Link from "next/link";
import { useState } from "react";

import { PrepareQuotation } from "@/components/prepare-quotation";
import { Empty, ErrorNote, Line, Loading, PageHead, Panel, SelectField, StatusTag, TextField, useLoad } from "@/components/ui";
import { api } from "@/lib/api";
import { fmtDate, inr } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import { useSession } from "@/lib/session";

type Lead = { enquiry_id: string; client_name: string; requirements: string | null; site_address: string | null; visit_id: string | null; visited_at: string | null; rooms: number };
type Row = {
  id: string; number: string; title: string; revision: number; status: string; total: string | null; issued_at: string | null; valid_until: string | null;
  client_name: string; project_id: string; project_code: string; project_title: string; project_status: string;
};

/** Every quotation in one place: the leads whose visit is approved, then what was prepared, sent and approved. */
export default function Quotations() {
  const { t, locale } = useI18n();
  const { can } = useSession();
  const [q, setQ] = useState("");
  const [status, setStatus] = useState("");
  const res = useLoad((s) => api.get<{ leads: Lead[]; quotations: Row[] }>("/quotations", s), []);
  if (res.error) return <ErrorNote error={res.error} onRetry={res.reload} />;
  if (!res.data) return <Loading />;
  const { leads, quotations } = res.data;
  const statuses = Array.from(new Set(quotations.map((r) => r.status)));
  const shown = quotations.filter((r) => (!status || r.status === status)
    && `${r.number} ${r.title} ${r.client_name} ${r.project_title}`.toLowerCase().includes(q.trim().toLowerCase()));
  return (
    <>
      <PageHead title={t("nav.quotations")} subtitle={t("quotations.subtitle")} />
      {can("quote.manage") ? (
        <Panel title={`${t("quotations.ready")} (${leads.length})`}>
          {leads.length === 0 ? <Empty>{t("quotations.ready_none")}</Empty> : leads.map((e) => (
            <Line key={e.enquiry_id} item={e.enquiry_id}
              title={e.visit_id && (can("crm.manage") || can("visits.approve")) ? <Link className="hover:underline" href={`/visits/${e.visit_id}`}>{e.client_name}</Link> : e.client_name}
              hint={[e.requirements, e.site_address, t("visits.rooms_n", { n: e.rooms }), fmtDate(e.visited_at, locale)].filter(Boolean).join(" · ")}
              right={<PrepareQuotation enquiryId={e.enquiry_id} name={e.client_name} />} />
          ))}
        </Panel>
      ) : null}
      <Panel title={t("quotations.all")}>
        <div className="mb-3 grid gap-2 sm:grid-cols-[1fr_220px]">
          <TextField label={t("common.search")} value={q} onChange={(e) => setQ(e.target.value)} />
          <SelectField label={t("common.status")} value={status} onChange={(e) => setStatus(e.target.value)} placeholder={t("common.all")}
            options={statuses.map((s) => ({ value: s, label: t(`status.${s}`) }))} />
        </div>
        {shown.length === 0 ? <Empty>{t("quote.none")}</Empty> : shown.map((r) => (
          <Line key={r.id} item={r.id}
            title={<Link className="hover:underline" href={`/projects/${r.project_id}?tab=quotations&item=${r.id}&kind=quotation`}>{r.client_name} · {r.number} R{r.revision}</Link>}
            hint={[r.title, r.project_status === "quoting" ? null : `${r.project_code} ${r.project_title}`, r.issued_at ? `${t("quote.issued_at")}: ${fmtDate(r.issued_at, locale)}` : null,
              r.valid_until ? `${t("quote.valid_until")}: ${fmtDate(r.valid_until, locale)}` : null].filter(Boolean).join(" · ")}
            right={<div className="grid justify-items-end gap-1"><StatusTag status={r.status} />{r.total ? <strong className="text-[13px]">{inr(r.total)}</strong> : null}</div>} />
        ))}
      </Panel>
    </>
  );
}
