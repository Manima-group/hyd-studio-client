"use client";

import Link from "next/link";

import { ErrorNote, Line, Loading, Metric, PageHead, Panel, Progress, StatusTag, useLoad, Empty } from "@/components/ui";
import { api } from "@/lib/api";
import { fmtDate, inr } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import { useSession } from "@/lib/session";

type Dash = {
  projects: { id: string; code: string; title: string; status: string; progress: string; handover: string | null;
    overdue_tasks: number; delayed: boolean }[];
  metrics: { active_projects: number; delayed_projects: number; open_enquiries?: number; followups_due?: number };
  finance?: { outstanding: string; overdue: string; collected_this_month: string; payments_pending_verification: number; contract_value: string };
  attendance?: { checked_in_now: number; sessions_today: number; open_exceptions: number };
  my: { tasks_open: number; tasks_overdue: number; approvals: number };
};

export default function Dashboard() {
  const { t, locale } = useI18n();
  const { me } = useSession();
  const { data, error, loading, reload } = useLoad((s) => api.get<Dash>("/dashboard", s), []);
  if (loading && !data) return <Loading />;
  if (error) return <ErrorNote error={error} onRetry={reload} />;
  if (!data) return null;
  return (
    <>
      <PageHead title={t("dashboard.title", { name: me?.display_name.split(" ")[0] })} subtitle={t("dashboard.subtitle")} />
      <div className="grid grid-cols-2 gap-2.5 lg:grid-cols-4">
        <Metric label={t("dashboard.active_projects")} value={data.metrics.active_projects}
          hint={t("dashboard.delayed_n", { n: data.metrics.delayed_projects })} />
        <Metric label={t("dashboard.my_tasks")} value={data.my.tasks_open} hint={t("dashboard.overdue_n", { n: data.my.tasks_overdue })} />
        <Metric label={t("dashboard.approvals")} value={<Link href="/approvals" className="underline decoration-brand">{data.my.approvals}</Link>}
          hint={t("dashboard.awaiting_you")} />
        {data.metrics.open_enquiries !== undefined ? (
          <Metric label={t("dashboard.open_enquiries")} value={data.metrics.open_enquiries}
            hint={t("dashboard.followups_due", { n: data.metrics.followups_due ?? 0 })} />
        ) : data.attendance ? (
          <Metric label={t("dashboard.on_site_now")} value={data.attendance.checked_in_now}
            hint={t("dashboard.exceptions_n", { n: data.attendance.open_exceptions })} />
        ) : null}
      </div>
      {data.finance ? (
        <div className="grid grid-cols-2 gap-2.5 lg:grid-cols-4">
          <Metric label={t("finance.outstanding")} value={inr(data.finance.outstanding)} hint={t("finance.overdue_amount", { amount: inr(data.finance.overdue) })} />
          <Metric label={t("finance.collected_month")} value={inr(data.finance.collected_this_month)} />
          <Metric label={t("finance.pending_verification")} value={data.finance.payments_pending_verification} />
          <Metric label={t("finance.contract_value")} value={inr(data.finance.contract_value)} />
        </div>
      ) : null}
      <Panel title={t("dashboard.projects")} actions={<Link className="btn-secondary" href="/projects">{t("common.view_all")}</Link>}>
        {data.projects.length === 0 ? <Empty>{t("projects.none")}</Empty> : data.projects.map((p) => (
          <Line key={p.id}
            title={<Link href={`/projects/${p.id}`} className="hover:underline">{p.code} · {p.title}</Link>}
            hint={<>
              <Progress value={p.progress} label={t("projects.progress")} />
              {t("projects.progress_pct", { n: p.progress })} · {t("projects.handover")}: {fmtDate(p.handover, locale)}
              {p.overdue_tasks ? ` · ${t("dashboard.overdue_n", { n: p.overdue_tasks })}` : ""}
            </>}
            right={<div className="grid justify-items-end gap-1"><StatusTag status={p.status} />{p.delayed ? <StatusTag status="overdue" label={t("projects.delayed")} /> : null}</div>}
          />
        ))}
      </Panel>
    </>
  );
}
