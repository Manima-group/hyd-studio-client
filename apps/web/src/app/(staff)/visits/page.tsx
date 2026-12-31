"use client";

import { useState } from "react";

import { Button, Empty, ErrorNote, Loading, PageHead, Pager, Panel, TextField } from "@/components/ui";
import { VisitLine, type Visit } from "@/components/visits";
import { items } from "@/lib/api";
import { usePaged } from "@/lib/paged";
import { useI18n } from "@/lib/i18n";

function Group({ title, status, day, hideEmpty }: { title: string; status: string; day: string; hideEmpty?: boolean }) {
  const { t } = useI18n();
  const list = usePaged<Visit>("/site-visits", { status, start: day, end: day });
  const rows = list.data ? list.data.items : [];
  if (hideEmpty && list.data && !rows.length) return null;
  return (
    <Panel title={title}>
      {list.error ? <ErrorNote error={list.error} onRetry={list.reload} /> : !list.data ? <Loading /> : rows.length === 0 ? <Empty>{t("visits.none")}</Empty> :
        rows.map((v) => <VisitLine key={v.id} visit={v} showAssignee />)}
      <Pager page={list.data} onChange={list.setOffset} />
    </Panel>
  );
}

export default function Visits() {
  const { t } = useI18n();
  const [day, setDay] = useState("");
  return (
    <>
      <PageHead title={t("nav.visits")} subtitle={t("visits.subtitle")} actions={<>
        <TextField label={t("visits.day")} type="date" value={day} onChange={(e) => setDay(e.target.value)} />
        {day ? <Button variant="ghost" className="self-end" onClick={() => setDay("")}>{t("common.all")}</Button> : null}</>} />
      <Group key={`r${day}`} title={t("visits.view_review")} status="submitted" day={day} hideEmpty />
      <Group key={`o${day}`} title={t("visits.view_open")} status="open" day={day} />
      <Group key={`c${day}`} title={t("visits.view_completed")} status="completed" day={day} />
    </>
  );
}
