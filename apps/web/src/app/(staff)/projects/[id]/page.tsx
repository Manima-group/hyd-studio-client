"use client";

import Link from "next/link";
import { useParams, useRouter, useSearchParams } from "next/navigation";
import { useMemo, type ComponentType } from "react";

import { ErrorNote, Loading, PageHead, StatusTag, Tabs, useLoad } from "@/components/ui";
import { Directions } from "@/components/site-location";
import type { TabProps } from "@/components/project/common";
import { AccessTab } from "@/components/project/access";
import { AttendanceTab } from "@/components/project/attendance";
import { BillsTab } from "@/components/project/bills";
import { ChangeOrdersTab } from "@/components/project/change-orders";
import { DesignTab } from "@/components/project/design";
import { EstimatesTab } from "@/components/project/estimates";
import { FinanceTab } from "@/components/project/finance";
import { MaterialsTab } from "@/components/project/materials";
import { MeasurementsTab } from "@/components/project/measurements";
import { MediaTab } from "@/components/project/media";
import { OverviewTab } from "@/components/project/overview";
import { PlanningTab } from "@/components/project/planning";
import { QualityTab } from "@/components/project/quality";
import { QuotationsTab } from "@/components/project/quotations";
import type { Project } from "@/app/(staff)/projects/page";
import { api } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { usePending } from "@/lib/pending";
import { useMarkMenu } from "@/lib/menu";
import { useSession } from "@/lib/session";

type TabDef = { id: string; perms: string[]; C: ComponentType<TabProps> };

/** Tabs and the permissions that reveal them (the API enforces the same rules; hiding is only a convenience). */
const TABS: TabDef[] = [
  { id: "overview", perms: [], C: OverviewTab },
  { id: "planning", perms: ["tasks.manage", "tasks.verify", "tasks.submit", "projects.manage"], C: PlanningTab },
  { id: "measurements", perms: ["survey.edit", "survey.verify", "survey.publish"], C: MeasurementsTab },
  { id: "estimates", perms: ["estimate.manage", "estimate.approve", "costing.view"], C: EstimatesTab },
  { id: "design", perms: ["design.manage", "design.publish"], C: DesignTab },
  { id: "quotations", perms: ["quote.manage", "quote.issue", "finance.view"], C: QuotationsTab },
  { id: "change_orders", perms: ["changeorder.request", "changeorder.approve", "tasks.verify"], C: ChangeOrdersTab },
  { id: "materials", perms: ["materials.request", "materials.validate", "materials.approve", "procurement.manage", "stock.adjust"], C: MaterialsTab },
  { id: "bills", perms: ["bills.submit", "bills.verify", "bills.review", "bills.approve"], C: BillsTab },
  { id: "finance", perms: ["invoices.manage", "payments.record", "payments.verify", "vendorpayments.manage"], C: FinanceTab },
  { id: "media", perms: ["media.upload", "updates.publish", "reports.daily", "projects.view"], C: MediaTab },
  { id: "attendance", perms: ["attendance.configure", "attendance.review", "attendance.self"], C: AttendanceTab },
  { id: "quality", perms: ["quality.manage", "quality.verify", "handover.finalize", "warranty.manage"], C: QualityTab },
  { id: "client_access", perms: ["client_access.manage"], C: AccessTab },
];

/** Before the client approves the quotation there is no project yet, only what the quotation needs. */
const QUOTING_TABS = ["quotations", "measurements", "media", "client_access"];

export default function ProjectWorkspace() {
  const { id } = useParams<{ id: string }>();
  const search = useSearchParams();
  const router = useRouter();
  const { t } = useI18n();
  const { can, canAny } = useSession();
  const counts = usePending().projects[id] ?? {};
  const res = useLoad((s) => api.get<Project>(`/projects/${id}`, s), [id]);
  const quoting = res.data?.status === "quoting";
  useMarkMenu(quoting ? "/quotations" : null);
  const visible = useMemo(() => TABS.filter((tab) => (!tab.perms.length || canAny(tab.perms, id)) && (!quoting || QUOTING_TABS.includes(tab.id)))
    .sort((a, b) => (quoting ? QUOTING_TABS.indexOf(a.id) - QUOTING_TABS.indexOf(b.id) : 0)), [canAny, id, quoting]);
  const active = visible.find((tab) => tab.id === search.get("tab")) ?? visible[0];

  if (res.error) return <ErrorNote error={res.error} onRetry={res.reload} />;
  if (!res.data) return <Loading />;
  const p = res.data;
  const Active = active.C;
  return (
    <>
      <PageHead title={p.title} crumb={`${t(quoting ? "nav.quotations" : "projects.title")} / ${p.code}`} />
      <section className="panel !px-4 !py-2.5">
        <div className="flex flex-wrap items-center gap-2.5">
          <span className="min-w-0 flex-1 basis-52 text-[12px] text-muted"><Link href={quoting ? "/quotations" : "/projects"} className="underline">{t(quoting ? "nav.quotations" : "projects.title")}</Link>
            {[p.code, p.client_name, p.site_address].filter(Boolean).map((x) => ` · ${x}`)}</span>
          <Directions href={p.directions_url} small /><StatusTag status={p.status} />
        </div>
        <Tabs tabs={visible.map((tab) => ({ id: tab.id, label: t(`project_tabs.${tab.id}`), count: counts[tab.id] }))} active={active.id}
          onChange={(tab) => router.replace(`/projects/${id}?tab=${tab}`, { scroll: false })} />
      </section>
      {quoting ? (
        <div className="notice flex flex-wrap items-center justify-between gap-2">
          <span className="min-w-0 flex-1 basis-60">{t(p.accepted_quotation_version_id ? "quotations.approved_start" : "quotations.not_yet_project")}</span>
          {p.accepted_quotation_version_id && p.enquiry_id && can("crm.manage") ? <Link className="btn-primary" href={`/enquiries?open=${p.enquiry_id}`}>{t("enquiries.start_project")}</Link> : null}
        </div>
      ) : null}
      <Active project={p} reload={res.reload} />
    </>
  );
}
