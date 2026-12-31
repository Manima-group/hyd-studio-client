"use client";

import { Eye, FileText, Users } from "lucide-react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useState } from "react";

import { LeadDetails } from "@/components/lead-details";
import { ACTIONS_ROW } from "@/components/project/common";
import { PrepareQuotation } from "@/components/prepare-quotation";
import { Button, Empty, ErrorNote, Line, Loading, PageHead, Pager, Panel, SelectField, StatusTag, TextField } from "@/components/ui";
import type { Page } from "@/lib/api";
import { fmtDate, inr } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import { usePaged } from "@/lib/paged";
import { useSession } from "@/lib/session";

type Lead = { enquiry_id: string; client_name: string; requirements: string | null; site_address: string | null; status: string; ready: boolean; rooms: number; photos: number };
type Row = {
  id: string; number: string; title: string; revision: number; status: string; total: string | null; issued_at: string | null; valid_until: string | null;
  client_name: string; project_id: string; project_code: string; project_title: string; project_status: string; invoices: number;
};

const STATUSES = ["draft", "review", "issued", "accepted", "correction_requested", "new_requested", "superseded", "expired", "withdrawn"];

/** Every enquiry with all its details, ready to be quoted once its visit is approved, then what was prepared, sent and approved. */
export default function Quotations() {
  const { t, locale } = useI18n();
  const { can, me } = useSession();
  const linked = useSearchParams().get("item"); // from a notification
  const [picked, setPicked] = useState<string | null>(null);
  const [q, setQ] = useState("");
  const [status, setStatus] = useState("");
  const res = usePaged<Row, Page<Row> & { leads: Lead[]; quotations: Row[] }>("/quotations", { q, status });
  if (res.error) return <ErrorNote error={res.error} onRetry={res.reload} />;
  if (!res.data) return <Loading />;
  const { leads, quotations: shown } = res.data;
  const chosen = leads.find((e) => e.enquiry_id === (picked ?? linked));
  const pick = (id: string) => { setPicked(id); window.scrollTo({ top: 0, behavior: "smooth" }); };
  return (
    <>
      <PageHead title={t("nav.quotations")} subtitle={t("quotations.subtitle")} />
      {can("quote.manage") ? (
        <Panel title={`${t("quotations.clients")} (${leads.length})`} icon={Users} sub={t("quotations.clients_hint")}>
          {leads.length === 0 ? <Empty>{t("quotations.no_clients")}</Empty> : <>
            <SelectField label={t("quotations.choose_client")} value={chosen?.enquiry_id ?? ""} onChange={(e) => setPicked(e.target.value)} placeholder={t("common.choose")}
              options={leads.map((e) => ({ value: e.enquiry_id, label: `${e.client_name} · ${e.ready ? t("quotations.ready") : t(`status.${e.status}`)}` }))} />
            {chosen ? (
              <section aria-label={t("quotations.details")} className="my-3 rounded-lg border border-line p-3">
                <h3 className="mb-2 font-semibold">{chosen.client_name}</h3>
                <LeadDetails key={chosen.enquiry_id} enquiryId={chosen.enquiry_id}
                  action={(ready) => (ready ? <PrepareQuotation enquiryId={chosen.enquiry_id} /> : <p className="notice w-full">{t("quotations.after_visit")}</p>)} />
              </section>
            ) : null}
            {leads.map((e) => (
              <Line key={e.enquiry_id} item={e.enquiry_id}
                title={<button type="button" className="text-left hover:underline" aria-expanded={chosen === e} onClick={() => (chosen === e ? setPicked("") : pick(e.enquiry_id))}>{e.client_name}</button>}
                hint={[e.requirements, e.site_address, t("visits.rooms_n", { n: e.rooms }), t("visits.photos_n", { n: e.photos })].filter(Boolean).join(" · ")}
                right={<div className={ACTIONS_ROW}>
                  {e.ready ? null : <StatusTag status={e.status} />}
                  <Button variant="secondary" className="min-h-8 px-2.5 text-xs" aria-label={`${t("review.view")}: ${e.client_name}`} onClick={() => pick(e.enquiry_id)}><Eye size={14} aria-hidden />{t("review.view")}</Button>
                  {e.ready ? <PrepareQuotation enquiryId={e.enquiry_id} name={e.client_name} small /> : null}
                </div>} />
            ))}
          </>}
        </Panel>
      ) : null}
      <Panel title={t("quotations.all")} icon={FileText}>
        <div className="mb-3 grid gap-2 sm:grid-cols-[1fr_220px]">
          <TextField label={t("common.search")} value={q} onChange={(e) => setQ(e.target.value)} />
          <SelectField label={t("common.status")} value={status} onChange={(e) => setStatus(e.target.value)} placeholder={t("common.all")}
            options={STATUSES.map((s) => ({ value: s, label: t(`status.${s}`) }))} />
        </div>
        {shown.length === 0 ? <Empty>{t("quote.none")}</Empty> : shown.map((r) => (
          <Line key={r.id} item={r.id}
            title={<Link className="hover:underline" href={`/projects/${r.project_id}?tab=quotations&item=${r.id}&kind=quotation`}>{r.client_name} · {r.number} R{r.revision}</Link>}
            hint={[r.title, r.project_status === "quoting" ? null : `${r.project_code} ${r.project_title}`, r.issued_at ? `${t("quote.issued_at")}: ${fmtDate(r.issued_at, locale)}` : null,
              r.valid_until ? `${t("quote.valid_until")}: ${fmtDate(r.valid_until, locale)}` : null].filter(Boolean).join(" · ")}
            right={<div className={ACTIONS_ROW}>
              {r.invoices && me?.modules.includes("invoices") ? <Link className="btn-secondary min-h-8 px-2.5 text-xs" aria-label={`${t("invoices.count_n", { n: r.invoices })}: ${r.number}`} href={`/invoices?q=${encodeURIComponent(r.number)}`}>{t("invoices.count_n", { n: r.invoices })}</Link> : null}
              {r.total ? <strong className="text-[13px] tabular-nums">{inr(r.total)}</strong> : null}<StatusTag status={r.status} />
              <Link className="btn-secondary min-h-8 px-2.5 text-xs" aria-label={`${t("portal.open")}: ${r.number}`} href={`/projects/${r.project_id}?tab=quotations&item=${r.id}&kind=quotation`}>{t("portal.open")}</Link></div>} />
        ))}
        <Pager page={res.data} onChange={res.setOffset} />
      </Panel>
    </>
  );
}
