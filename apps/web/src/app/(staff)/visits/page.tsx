"use client";

import { useState } from "react";

import { Button, Empty, ErrorNote, Loading, PageHead, Pager, Panel, TextField, useLoad } from "@/components/ui";
import { VisitLine, type Visit } from "@/components/visits";
import { api, items, qs, type Page } from "@/lib/api";
import { useI18n } from "@/lib/i18n";

function Group({ title, status, day, hideEmpty }: { title: string; status: string; day: string; hideEmpty?: boolean }) {
  const { t } = useI18n();
  const [offset, setOffset] = useState(0);
  const list = useLoad((s) => api.get<Visit[] | Page<Visit>>(`/site-visits${qs({ status, start: day, end: day, limit: 50, offset })}`, s), [status, day, offset]);
  const rows = list.data ? items(list.data) : [];
  if (hideEmpty && list.data && !rows.length) return null;
  return (
    <Panel title={title}>
      {list.error ? <ErrorNote error={list.error} onRetry={list.reload} /> : !list.data ? <Loading /> : rows.length === 0 ? <Empty>{t("visits.none")}</Empty> :
        rows.map((v) => <VisitLine key={v.id} visit={v} showAssignee />)}
      {list.data && !Array.isArray(list.data) ? <Pager page={list.data} onChange={setOffset} /> : null}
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
