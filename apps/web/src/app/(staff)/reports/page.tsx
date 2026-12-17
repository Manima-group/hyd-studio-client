"use client";

import { useState } from "react";

import { DataTable } from "@/components/project/common";
import { Button, Empty, ErrorNote, Loading, PageHead, Panel, SelectField, TextField, useAction, useLoad } from "@/components/ui";
import { api, items, qs, type Page } from "@/lib/api";
import { addDaysISO, todayISO } from "@/lib/format";
import { tOr, useI18n } from "@/lib/i18n";

type Out = { key: string; title: string; rows: Record<string, unknown>[] };

export default function ReportsPage() {
  const { t } = useI18n();
  const { run, busy } = useAction();
  const list = useLoad((s) => api.get<{ key: string; title: string }[]>("/reports", s), []);
  const projects = useLoad((s) => api.get<Page<{ id: string; code: string; title: string }>>("/projects?limit=200", s).then(items), []);
  const [key, setKey] = useState("");
  const [project, setProject] = useState("");
  const [start, setStart] = useState(addDaysISO(-30));
  const [end, setEnd] = useState(todayISO());
  const [out, setOut] = useState<Out | null>(null);
  const params = { project_id: project, start, end };
  const cols = out?.rows.length ? Object.keys(out.rows[0]) : [];
  return (
    <>
      <PageHead title={t("nav.reports")} subtitle={t("reports.subtitle")} />
      <Panel>
        {list.error ? <ErrorNote error={list.error} /> : !list.data ? <Loading /> : (
          <form className="grid gap-2 sm:grid-cols-2 lg:grid-cols-[1fr_1fr_150px_150px_auto_auto] lg:items-end" onSubmit={async (e) => {
            e.preventDefault();
            const r = await run(() => api.get<Out>(`/reports/${key}${qs(params)}`));
            if (r) setOut(r);
          }}>
            <SelectField label={t("reports.report")} required value={key} onChange={(e) => { setKey(e.target.value); setOut(null); }} placeholder={t("common.choose")}
              options={list.data.map((r) => ({ value: r.key, label: tOr(t, `report.${r.key}`, r.title) }))} />
            <SelectField label={t("reports.project")} value={project} onChange={(e) => setProject(e.target.value)} placeholder={t("reports.all_projects")}
              options={(projects.data ?? []).map((p) => ({ value: p.id, label: `${p.code} · ${p.title}` }))} />
            <TextField label={t("reports.from")} type="date" value={start} onChange={(e) => setStart(e.target.value)} />
            <TextField label={t("reports.to")} type="date" value={end} onChange={(e) => setEnd(e.target.value)} />
            <Button type="submit" busy={busy} disabled={!key}>{t("reports.run")}</Button>
            <a className={`btn-secondary ${key ? "" : "pointer-events-none opacity-50"}`} href={key ? `/api/v1/reports/${key}${qs({ ...params, format: "csv" })}` : undefined}>{t("reports.csv")}</a>
          </form>
        )}
      </Panel>
      {out ? (
        <Panel title={tOr(t, `report.${out.key}`, out.title)}>
          <DataTable empty={<Empty>{t("reports.no_rows")}</Empty>} head={cols.map((c) => tOr(t, `col.${c}`, c.replace(/_/g, " ")))}
            rows={out.rows.map((r) => cols.map((c) => { const v = r[c]; return v === null || v === undefined ? "—" : typeof v === "object" ? JSON.stringify(v) : String(v); }))} />
        </Panel>
      ) : null}
    </>
  );
}
