"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";

import { QuoteRequests, type QuoteRequest } from "@/components/project/quotations";
import { VisitLine, type Visit } from "@/components/visits";
import { Directions } from "@/components/site-location";
import { ErrorNote, Line, Loading, Metric, PageHead, Panel, Progress, StatusTag, useLoad, Empty } from "@/components/ui";
import { api } from "@/lib/api";
import { fmtDate, fmtDateTime, inr } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import { useSession } from "@/lib/session";

type Todo = {
  directions_url: string | null; kind: "visit" | "task"; id: string; title: string; detail: string | null; at: string | null; due: string | null;
  priority: string; status: string; overdue: boolean };
type Dash = {
  projects: { id: string; code: string; title: string; status: string; progress: string; handover: string | null;
    overdue_tasks: number; delayed: boolean }[];
  metrics: { active_projects: number; delayed_projects: number; open_enquiries?: number; followups_due?: number };
  finance?: { outstanding: string; overdue: string; collected_this_month: string; payments_pending_verification: number; contract_value: string };
  attendance?: { checked_in_now: number; sessions_today: number; open_exceptions: number };
  quotation_requests?: QuoteRequest[];
  visits?: { today: Visit[]; to_decide: Visit[] };
  my: { tasks_open: number; tasks_overdue: number; approvals: number; todo: Todo[]; upcoming_visits: Visit[] };
};

export default function Dashboard() {
  const { t, locale } = useI18n();
  const { me } = useSession();
  const router = useRouter();
  const { data, error, loading, reload } = useLoad((s) => api.get<Dash>("/dashboard", s), []);
  if (loading && !data) return <Loading />;
  if (error) return <ErrorNote error={error} onRetry={reload} />;
  if (!data) return null;
  return (
    <>
      <PageHead title={t("dashboard.title", { name: me?.display_name.split(" ")[0] })} subtitle={t("dashboard.subtitle")} />
      <div className="grid grid-cols-2 gap-2.5 lg:grid-cols-4">
        <Metric href="/projects" label={t("dashboard.active_projects")} value={data.metrics.active_projects}
          hint={t("dashboard.delayed_n", { n: data.metrics.delayed_projects })} />
        <Metric href="/my/tasks" label={t("dashboard.my_tasks")} value={data.my.tasks_open} hint={t("dashboard.overdue_n", { n: data.my.tasks_overdue })} />
        <Metric href="/approvals" label={t("dashboard.approvals")} value={data.my.approvals}
          hint={t("dashboard.awaiting_you")} />
        {data.metrics.open_enquiries !== undefined ? (
          <Metric href="/enquiries" label={t("dashboard.open_enquiries")} value={data.metrics.open_enquiries}
            hint={t("dashboard.followups_due", { n: data.metrics.followups_due ?? 0 })} />
        ) : data.attendance ? (
          <Metric href="/attendance" label={t("dashboard.on_site_now")} value={data.attendance.checked_in_now}
            hint={t("dashboard.exceptions_n", { n: data.attendance.open_exceptions })} />
        ) : null}
      </div>
      {data.quotation_requests?.length ? <QuoteRequests items={data.quotation_requests} onChange={reload}
        onRevised={(r, id) => router.push(`/projects/${r.project_id}?tab=quotations&item=${id}&kind=quotation`)} /> : null}
      <div className="grid items-start gap-4 lg:grid-cols-2">
        <Panel title={t("dashboard.todo")} className={data.visits ? "" : "lg:col-span-2"}>
          {data.my.todo.length === 0 ? <Empty>{t("dashboard.todo_none")}</Empty> : data.my.todo.map((x) => (
            <Line key={x.id} item={x.id}
              title={<Link className="hover:underline" href={x.kind === "visit" ? `/visits/${x.id}` : `/tasks/${x.id}`}>
                {x.kind === "visit" ? `${t("channel.site_visit")}: ` : ""}{x.title}</Link>}
              hint={<>{x.at ? fmtDateTime(x.at, locale) : `${t("tasks.due")} ${fmtDate(x.due, locale)}`}{x.detail ? ` · ${x.detail}` : ""}
                {x.directions_url ? <span className="mt-1.5 block"><Directions href={x.directions_url} label={x.title} small /></span> : null}</>}
              right={<div className="grid justify-items-end gap-1"><StatusTag status={x.status} />
                {x.overdue ? <StatusTag status="overdue" /> : null}
                {x.kind === "visit" && x.priority !== "normal" ? <span className="tag-warn">{t(`priority.${x.priority}`)}</span> : null}</div>} />
          ))}
          {data.my.upcoming_visits.length ? (
            <div className="mt-3 border-t border-line pt-3">
              <h3 className="muted font-semibold">{t("dashboard.upcoming_visits")}</h3>
              {data.my.upcoming_visits.map((v) => <VisitLine key={v.id} visit={v} />)}
            </div>
          ) : null}
        </Panel>
        {data.visits ? (
          <Panel title={t("dashboard.team_visits")} actions={<Link className="btn-secondary" href="/visits">{t("common.view_all")}</Link>}>
            {data.visits.today.length === 0 ? <Empty>{t("visits.none")}</Empty> : data.visits.today.map((v) => <VisitLine key={v.id} visit={v} showAssignee />)}
            {data.visits.to_decide.length ? (
              <div className="mt-3 border-t border-line pt-3">
                <h3 className="muted font-semibold">{t("dashboard.leads_to_decide")}</h3>
                {data.visits.to_decide.map((v) => <VisitLine key={v.id} visit={v} showAssignee href={`/enquiries?open=${v.enquiry_id}`} />)}
              </div>
            ) : null}
          </Panel>
        ) : null}
      </div>
      {data.finance ? (
        <div className="grid grid-cols-2 gap-2.5 lg:grid-cols-4">
          <Metric href="/finance" label={t("finance.outstanding")} value={inr(data.finance.outstanding)} hint={t("finance.overdue_amount", { amount: inr(data.finance.overdue) })} />
          <Metric href="/finance" label={t("finance.collected_month")} value={inr(data.finance.collected_this_month)} />
          <Metric href="/finance" label={t("finance.pending_verification")} value={data.finance.payments_pending_verification} />
          <Metric href="/projects" label={t("finance.contract_value")} value={inr(data.finance.contract_value)} />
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
