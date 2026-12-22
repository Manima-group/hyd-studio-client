"use client";

import Link from "next/link";

import type { Task } from "@/components/project/planning";
import { Empty, ErrorNote, Line, Loading, PageHead, Panel, StatusTag, useLoad } from "@/components/ui";
import { api } from "@/lib/api";
import { fmtDate } from "@/lib/format";
import { useI18n } from "@/lib/i18n";

type MyTask = Task & { project_code?: string; project_title?: string };

export default function MyTasks() {
  const { t, locale } = useI18n();
  const res = useLoad((s) => api.get<MyTask[]>("/my/tasks", s), []);
  return (
    <>
      <PageHead title={t("nav.tasks")} subtitle={t("tasks.my_subtitle")} />
      <Panel>
        {res.error ? <ErrorNote error={res.error} onRetry={res.reload} /> : !res.data ? <Loading /> : res.data.length === 0 ? <Empty>{t("tasks.none_mine")}</Empty> :
          res.data.map((x) => (
            <Line key={x.id} item={x.id} title={<Link className="hover:underline" href={`/tasks/${x.id}`}>{x.title}</Link>}
              hint={<>{x.project_code ? `${x.project_code} · ` : ""}{x.effective_due ? `${t("tasks.due")} ${fmtDate(x.effective_due, locale)}` : t("tasks.no_due")}
                {x.overdue ? <span className="tag-bad ml-1">{t("tasks.overdue")}</span> : null}</>}
              right={<StatusTag status={x.status} />} />
          ))}
      </Panel>
    </>
  );
}
