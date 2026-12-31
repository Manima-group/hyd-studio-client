"use client";

import { BookOpen, Building2, ClipboardCheck, ListChecks, MapPin } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";

import { ActivityText } from "@/components/activity";
import { QueueList, type QueueItem } from "@/components/approval-queue";
import { QuoteRequests, type QuoteRequest } from "@/components/project/quotations";
import { VisitLine, type Visit } from "@/components/visits";
import { Directions } from "@/components/site-location";
import { ErrorNote, Line, Loading, Metric, Metrics, PageHead, Panel, Progress, StatusTag, useLoad, Empty } from "@/components/ui";
import { api } from "@/lib/api";
import { fmtDate, fmtDateTime, inr } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import { useSession } from "@/lib/session";

type Todo = {
  directions_url: string | null; kind: "visit" | "task"; id: string; title: string; detail: string | null; at: string | null; due: string | null;
  priority: string; status: string; overdue: boolean };
type Dash = {
  projects: { id: string; code: string; title: string; client_name: string; status: string; progress: string; handover: string | null;
    overdue_tasks: number; delayed: boolean }[];
  metrics: { active_projects: number; delayed_projects: number; open_enquiries?: number; followups_due?: number };
  finance?: { received: string; outstanding: string; overdue: string; bills_open: number; bills_open_amount: string };
  attendance?: { checked_in_now: number; sessions_today: number; open_exceptions: number };
  site?: { materials_on_the_way: number; photos_shared_week: number };
  activity: { id: string; at: string; action: string; actor_name: string | null; by_client: boolean; project_code: string | null; project_title: string | null }[];
  quotation_requests?: QuoteRequest[];
  visits?: { today: Visit[]; to_decide: Visit[] };
  my: { tasks_open: number; tasks_overdue: number; approvals: number; todo: Todo[]; upcoming_visits: Visit[] };
};
type Kpi = { href: string; label: string; value: string | number; hint: string };

/** The four figures that matter for what the person does: running projects, keeping the books, or working on site. */
function useKpis(d: Dash): Kpi[] {
  const { t } = useI18n();
  const { can } = useSession();
  const waiting = { href: "/approvals", label: t("dashboard.waiting_on_me"), value: d.my.approvals, hint: t("dashboard.needs_action") };
  const projects = { href: "/projects", label: t("dashboard.active_projects"), value: d.metrics.active_projects, hint: t("dashboard.delayed_n", { n: d.metrics.delayed_projects }) };
  const tasks = { href: "/my/tasks", label: t("dashboard.my_open_tasks"), value: d.my.tasks_open, hint: t("dashboard.overdue_n", { n: d.my.tasks_overdue }) };
  const money = can("payments.record") ? "/finance" : "/projects";
  if (d.finance) {
    const received = { href: money, label: t("finance.received"), value: inr(d.finance.received), hint: t("finance.verified_payments") };
    const outstanding = { href: money, label: t("finance.outstanding"), value: inr(d.finance.outstanding), hint: t("finance.outstanding_hint") };
    if (can("projects.manage")) return [projects, waiting, received, outstanding];
    return [received, outstanding,
      { href: "/bills", label: t("dashboard.bills_open"), value: inr(d.finance.bills_open_amount), hint: t("dashboard.bills_n", { n: d.finance.bills_open }) }, waiting];
  }
  if (d.site) {
    return [tasks, waiting, { href: "/materials", label: t("dashboard.materials_coming"), value: d.site.materials_on_the_way, hint: t("dashboard.materials_coming_hint") },
      { href: "/projects", label: t("dashboard.photos_shared"), value: d.site.photos_shared_week, hint: t("dashboard.photos_shared_hint") }];
  }
  return [projects, waiting, tasks];
}

export default function Dashboard() {
  const { t } = useI18n();
  const res = useLoad((s) => api.get<Dash>("/dashboard", s), []);
  if (res.error) return <ErrorNote error={res.error} onRetry={res.reload} />;
  return <><PageHead title={t("nav.dashboard")} />{res.data ? <Content data={res.data} reload={res.reload} /> : <Loading />}</>;
}

function Content({ data, reload }: { data: Dash; reload: () => void }) {
  const { t, locale } = useI18n();
  const router = useRouter();
  const kpis = useKpis(data);
  const queue = useLoad((s) => api.get<QueueItem[]>("/approvals", s), []);
  const active = data.projects.filter((p) => p.status !== "handed_over");
  return (
    <>
      <Metrics>{kpis.map((k, i) => <Metric key={k.label} {...k} strong={i === 1} />)}</Metrics>
      {data.quotation_requests?.length ? <QuoteRequests items={data.quotation_requests} onChange={reload}
        onRevised={(r, id) => router.push(`/projects/${r.project_id}?tab=quotations&item=${id}&kind=quotation`)} /> : null}
      <div className="grid items-start gap-3.5 lg:grid-cols-2">
        <Panel title={t("dashboard.todo")} icon={ListChecks} className={data.visits ? "" : "lg:col-span-2"}>
          {data.my.todo.length === 0 ? <Empty>{t("dashboard.todo_none")}</Empty> : data.my.todo.map((x) => (
            <Line key={x.id} item={x.id}
              title={<Link className="hover:underline" href={x.kind === "visit" ? `/visits/${x.id}` : `/tasks/${x.id}`}>
                {x.kind === "visit" ? `${t("channel.site_visit")}: ` : ""}{x.title}</Link>}
              hint={<>{x.at ? fmtDateTime(x.at, locale) : `${t("tasks.due")} ${fmtDate(x.due, locale)}`}{x.detail ? ` · ${x.detail}` : ""}</>}
              right={<div className="flex flex-wrap items-center justify-end gap-1.5">
                {x.directions_url ? <Directions href={x.directions_url} label={x.title} small /> : null}
                {x.kind === "visit" && x.priority !== "normal" ? <span className="tag-warn">{t(`priority.${x.priority}`)}</span> : null}
                <StatusTag status={x.overdue ? "overdue" : x.status} /></div>} />
          ))}
          {data.my.upcoming_visits.length ? <><h3 className="mt-3.5 mb-1 text-[13.5px] font-bold">{t("dashboard.upcoming_visits")}</h3>
            {data.my.upcoming_visits.map((v) => <VisitLine key={v.id} visit={v} />)}</> : null}
        </Panel>
        {data.visits ? (
          <Panel title={t("dashboard.team_visits")} icon={MapPin} actions={<Link className="btn-secondary min-h-8 px-2.5 text-xs" href="/visits">{t("common.view_all")}</Link>}>
            {data.visits.today.length === 0 ? <Empty>{t("visits.none")}</Empty> : data.visits.today.map((v) => <VisitLine key={v.id} visit={v} showAssignee />)}
            {data.visits.to_decide.length ? <><h3 className="mt-3.5 mb-1 text-[13.5px] font-bold">{t("dashboard.leads_to_decide")}</h3>
              {data.visits.to_decide.map((v) => <VisitLine key={v.id} visit={v} showAssignee href={`/enquiries?open=${v.enquiry_id}`} />)}</> : null}
          </Panel>
        ) : null}
      </div>
      <div className="grid items-start gap-3.5 lg:grid-cols-2">
        <Panel title={t("dashboard.attention")} icon={ClipboardCheck}
          actions={(queue.data?.length ?? 0) > 5 ? <Link className="btn-secondary min-h-8 px-2.5 text-xs" href="/approvals">{t("common.view_all")}</Link> : null}>
          {queue.error ? <ErrorNote error={queue.error} onRetry={queue.reload} /> : !queue.data ? <Loading /> : queue.data.length === 0
            ? <Empty>{t("approvals.none")}</Empty> : <QueueList items={queue.data.slice(0, 5)} onDone={() => { queue.reload(); reload(); }} decide />}
        </Panel>
        <Panel title={t("dashboard.at_a_glance")} icon={Building2} actions={<Link className="btn-secondary min-h-8 px-2.5 text-xs" href="/projects">{t("common.view_all")}</Link>}>
          {active.length === 0 ? <Empty>{t("projects.none")}</Empty> : active.slice(0, 6).map((p) => (
            <Line key={p.id}
              title={<Link href={`/projects/${p.id}`} className="hover:underline">{p.title} <span className="text-[11.5px] font-normal text-muted">{p.code}</span></Link>}
              hint={<>{p.client_name} · {t("projects.handover")}: {fmtDate(p.handover, locale)}
                {p.overdue_tasks ? ` · ${t("dashboard.overdue_n", { n: p.overdue_tasks })}` : ""}
                <Progress value={p.progress} label={t("projects.progress")} /></>}
              right={<div className="grid justify-items-end gap-1"><StatusTag status={p.status} />
                <span className="muted">{t("projects.progress_pct", { n: Math.round(Number(p.progress)) })}</span>
                {p.delayed ? <StatusTag status="overdue" label={t("projects.delayed")} /> : null}</div>} />
          ))}
        </Panel>
      </div>
      <Panel title={t("dashboard.latest")} icon={BookOpen}>
        {data.activity.length === 0 ? <Empty>{t("dashboard.latest_none")}</Empty> : data.activity.map((a) => (
          <Line key={a.id} title={<ActivityText action={a.action} />}
            hint={[a.project_title, fmtDateTime(a.at, locale), a.actor_name ?? (a.by_client ? t("audit.client") : t("audit.system"))].filter(Boolean).join(" · ")} />
        ))}
      </Panel>
    </>
  );
}
