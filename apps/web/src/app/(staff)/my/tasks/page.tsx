"use client";

import { ListChecks } from "lucide-react";

import { TaskTable, type Task } from "@/components/project/planning";
import { Empty, ErrorNote, Loading, PageHead, Panel, useLoad } from "@/components/ui";
import { api } from "@/lib/api";
import { useI18n } from "@/lib/i18n";

type MyTask = Task & { project_code?: string; project_title?: string };

export default function MyTasks() {
  const { t } = useI18n();
  const res = useLoad((s) => api.get<MyTask[]>("/my/tasks", s), []);
  return (
    <>
      <PageHead title={t("nav.my_tasks")} />
      <Panel title={t("nav.my_tasks")} icon={ListChecks} sub={t("tasks.my_subtitle")}>
        {res.error ? <ErrorNote error={res.error} onRetry={res.reload} /> : !res.data ? <Loading /> : res.data.length === 0 ? <Empty>{t("tasks.none_mine")}</Empty> :
          <TaskTable tasks={res.data} />}
      </Panel>
    </>
  );
}
