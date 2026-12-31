"use client";

import { BookOpen } from "lucide-react";
import { useState } from "react";

import { activityText } from "@/components/activity";
import { DataTable } from "@/components/project/common";
import { Empty, ErrorNote, Loading, PageHead, Pager, Panel, TextField, useLoad } from "@/components/ui";
import { api, qs, type Page } from "@/lib/api";
import { fmtDateTime } from "@/lib/format";
import { useI18n } from "@/lib/i18n";

type Ev = { id: string; at: string; action: string; actor_name: string | null; actor_grant_id: string | null; resource_type: string; resource_id: string | null;
  project_id: string | null; authority: string | null; summary: Record<string, unknown> | null; correlation_id: string | null };

export default function Audit() {
  const { t, locale } = useI18n();
  const [action, setAction] = useState("");
  const [type, setType] = useState("");
  const [offset, setOffset] = useState(0);
  const res = useLoad((s) => api.get<Page<Ev>>(`/audit${qs({ action, resource_type: type, limit: 100, offset })}`, s), [action, type, offset]);
  return (
    <>
      <PageHead title={t("nav.audit")} />
      <Panel title={t("nav.audit")} icon={BookOpen} sub={t("audit.intro")}>
        <div className="mb-3 grid gap-2 sm:grid-cols-2">
          <TextField label={t("audit.action")} value={action} onChange={(e) => { setAction(e.target.value); setOffset(0); }} placeholder="quotation.issued" />
          <TextField label={t("audit.resource_type")} value={type} onChange={(e) => { setType(e.target.value); setOffset(0); }} placeholder="payment" />
        </div>
        {res.error ? <ErrorNote error={res.error} /> : !res.data ? <Loading /> : (
          <>
            <DataTable empty={<Empty>{t("audit.none")}</Empty>} head={[t("audit.when"), t("audit.who"), t("audit.what"), t("audit.details")]}
              rows={res.data.items.map((e) => [<span key="w" className="whitespace-nowrap">{fmtDateTime(e.at, locale)}</span>,
                e.actor_name ?? (e.actor_grant_id ? t("audit.client") : t("audit.system")), <b key="a" className="font-semibold">{activityText(t, e.action)}</b>,
                <details key="s"><summary className="cursor-pointer text-[11.5px] text-muted">{e.action}{e.resource_id ? ` · ${e.resource_id.slice(0, 8)}` : ""}</summary>
                  <p className="text-[11.5px]">{t("audit.authority")}: {e.authority ?? "—"}</p>
                  <code className="text-[11px] break-all">{e.summary ? JSON.stringify(e.summary) : ""}</code></details>])} />
            <Pager page={res.data} onChange={setOffset} />
            <p className="muted mt-2">{t("audit.append_only")}</p>
          </>
        )}
      </Panel>
    </>
  );
}
