"use client";

import { Phone } from "lucide-react";
import type { ReactNode } from "react";

import { Directions } from "@/components/site-location";
import { ErrorNote, Loading, StatusTag, useLoad } from "@/components/ui";
import { VisitRooms } from "@/components/visit-rooms";
import type { VisitDetail } from "@/components/visits";
import { api } from "@/lib/api";
import { inr } from "@/lib/format";
import { useI18n } from "@/lib/i18n";

type Details = {
  enquiry_id: string; status: string; ready: boolean; client: Record<string, string | null>; site_address: string | null; directions_url: string | null;
  requirements: string | null; preferences: string | null; budget_min: string | null; budget_max: string | null; source: string | null; visit: VisitDetail | null;
};

/** Everything the enquiry and its site visit hold, read afresh, for whoever prepares the quotation. */
export function LeadDetails({ enquiryId, action }: { enquiryId: string; action?: (ready: boolean) => ReactNode }) {
  const { t } = useI18n();
  const res = useLoad((s) => api.get<Details>(`/enquiries/${enquiryId}/quotation-details`, s), [enquiryId]);
  if (res.error) return <ErrorNote error={res.error} onRetry={res.reload} />;
  const d = res.data;
  if (!d) return <Loading />;
  const budget = [d.budget_min, d.budget_max].filter(Boolean).map((x) => inr(x)).join(" – ");
  const facts: [string, string | null][] = [
    [t("common.name"), d.client.name], [t("common.phone"), [d.client.phone, d.client.alt_phone].filter(Boolean).join(", ")], [t("common.email"), d.client.email],
    [t("projects.site_address"), d.site_address ?? d.visit?.address ?? null], [t("common.gstin"), d.client.gstin], [t("enquiries.budget"), budget],
    [t("enquiries.source"), d.source], [t("enquiries.requirements"), [d.requirements, d.preferences].filter(Boolean).join("\n")],
    [t("visits.summary"), d.visit?.outcome ?? null],
  ];
  return (
    <div className="grid gap-3">
      <div className="flex flex-wrap items-center gap-2">
        <StatusTag status={d.status} />
        {d.client.phone ? <a className="btn-secondary" href={`tel:${d.client.phone.replace(/[^+\d]/g, "")}`}><Phone size={14} aria-hidden />{d.client.phone}</a> : null}
        <Directions href={d.directions_url ?? d.visit?.directions_url ?? null} />
        {action?.(d.ready)}
      </div>
      <dl className="grid gap-x-4 gap-y-2 text-[13px] sm:grid-cols-2">
        {facts.filter(([, v]) => v).map(([k, v]) => <div key={k} className="min-w-0"><dt className="muted">{k}</dt><dd className="break-words whitespace-pre-wrap">{v}</dd></div>)}
      </dl>
      {d.visit && (d.visit.measurements.length || d.visit.photos.length) ? <VisitRooms visit={d.visit} /> : <p className="muted">{t("quotations.no_rooms")}</p>}
    </div>
  );
}
