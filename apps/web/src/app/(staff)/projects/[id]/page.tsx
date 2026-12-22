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
  { id: "change_orders", perms: ["changeorder.request", "changeorder.approve"], C: ChangeOrdersTab },
  { id: "materials", perms: ["materials.request", "materials.validate", "materials.approve", "procurement.manage", "stock.adjust"], C: MaterialsTab },
  { id: "bills", perms: ["bills.submit", "bills.verify", "bills.review", "bills.approve"], C: BillsTab },
  { id: "finance", perms: ["finance.view", "invoices.manage", "payments.record", "payments.verify", "vendorpayments.manage"], C: FinanceTab },
  { id: "media", perms: ["media.upload", "updates.publish", "reports.daily", "projects.view"], C: MediaTab },
  { id: "attendance", perms: ["attendance.configure", "attendance.review", "attendance.self"], C: AttendanceTab },
  { id: "quality", perms: ["quality.manage", "quality.verify", "handover.finalize", "warranty.manage"], C: QualityTab },
  { id: "client_access", perms: ["client_access.manage"], C: AccessTab },
];

export default function ProjectWorkspace() {
  const { id } = useParams<{ id: string }>();
  const search = useSearchParams();
  const router = useRouter();
  const { t } = useI18n();
  const { canAny } = useSession();
  const counts = usePending().projects[id] ?? {};
  const res = useLoad((s) => api.get<Project>(`/projects/${id}`, s), [id]);
  const visible = useMemo(() => TABS.filter((tab) => !tab.perms.length || canAny(tab.perms, id)), [canAny, id]);
  const active = visible.find((tab) => tab.id === search.get("tab")) ?? visible[0];

  if (res.error) return <ErrorNote error={res.error} onRetry={res.reload} />;
  if (!res.data) return <Loading />;
  const p = res.data;
  const Active = active.C;
  return (
    <>
      <PageHead title={`${p.code} · ${p.title}`}
        subtitle={<><Link href="/projects" className="underline">{t("projects.title")}</Link> · {p.client_name}</>}
        actions={<><Directions href={p.directions_url} /><StatusTag status={p.status} /></>} />
      <Tabs tabs={visible.map((tab) => ({ id: tab.id, label: t(`project_tabs.${tab.id}`), count: counts[tab.id] }))} active={active.id}
        onChange={(tab) => router.replace(`/projects/${id}?tab=${tab}`, { scroll: false })} />
      <Active project={p} reload={res.reload} />
    </>
  );
}
