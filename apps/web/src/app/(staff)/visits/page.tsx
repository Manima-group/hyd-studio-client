"use client";

import { useState } from "react";

import { Empty, ErrorNote, Loading, PageHead, Pager, Panel, SelectField, TextField } from "@/components/ui";
import { VisitLine, type Visit } from "@/components/visits";
import { todayISO } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import { usePaged } from "@/lib/paged";

const VIEWS = ["open", "review", "today", "completed", "all"] as const;

export default function Visits() {
  const { t } = useI18n();
  const [view, setView] = useState<string>("open");
  const [day, setDay] = useState("");
  const on = day || (view === "today" ? todayISO() : "");
  const status = view === "review" ? "submitted" : view === "open" || view === "completed" ? view : "";
  const list = usePaged<Visit>("/site-visits", { status, start: on, end: on });
  return (
    <>
      <PageHead title={t("nav.visits")} subtitle={t("visits.subtitle")} />
      <Panel>
        <div className="mb-3 grid gap-2 sm:grid-cols-2">
          <SelectField label={t("visits.show")} value={view} onChange={(e) => { setView(e.target.value); if (e.target.value === "today") setDay(""); }}
            options={VIEWS.map((v) => ({ value: v, label: t(`visits.view_${v}`) }))} />
          <TextField label={t("visits.day")} type="date" value={on} onChange={(e) => { setDay(e.target.value); if (view === "today") setView("all"); }} />
        </div>
        {list.error ? <ErrorNote error={list.error} onRetry={list.reload} /> : !list.data ? <Loading /> : list.data.items.length === 0 ? <Empty>{t("visits.none")}</Empty> :
          list.data.items.map((v) => <VisitLine key={v.id} visit={v} showAssignee />)}
        <Pager page={list.data} onChange={list.setOffset} />
      </Panel>
    </>
  );
}
