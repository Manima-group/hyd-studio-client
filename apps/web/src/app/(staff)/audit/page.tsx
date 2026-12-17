"use client";

import { useState } from "react";

import { DataTable } from "@/components/project/common";
import { Button, Empty, ErrorNote, Loading, PageHead, Panel, TextField, useLoad } from "@/components/ui";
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
      <PageHead title={t("nav.audit")} subtitle={t("audit.subtitle")} />
      <Panel>
        <div className="mb-3 grid gap-2 sm:grid-cols-2">
          <TextField label={t("audit.action")} value={action} onChange={(e) => { setAction(e.target.value); setOffset(0); }} placeholder="quotation.issued" />
          <TextField label={t("audit.resource_type")} value={type} onChange={(e) => { setType(e.target.value); setOffset(0); }} placeholder="payment" />
        </div>
        {res.error ? <ErrorNote error={res.error} /> : !res.data ? <Loading /> : (
          <>
            <DataTable empty={<Empty>{t("audit.none")}</Empty>} head={[t("audit.when"), t("audit.who"), t("audit.action"), t("audit.resource"), t("audit.authority"), t("audit.details")]}
              rows={res.data.items.map((e) => [fmtDateTime(e.at, locale), e.actor_name ?? (e.actor_grant_id ? t("audit.client") : t("audit.system")), e.action,
                `${e.resource_type}${e.resource_id ? ` · ${e.resource_id.slice(0, 8)}` : ""}`, e.authority ?? "—",
                <code key="s" className="text-[11px] break-all">{e.summary ? JSON.stringify(e.summary) : ""}</code>])} />
            <div className="mt-3 flex items-center gap-2">
              <Button variant="secondary" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - 100))}>{t("common.previous")}</Button>
              <span className="muted">{t("common.showing", { from: res.data.total ? offset + 1 : 0, to: offset + res.data.items.length, total: res.data.total })}</span>
              <Button variant="secondary" disabled={offset + 100 >= res.data.total} onClick={() => setOffset(offset + 100)}>{t("common.next")}</Button>
            </div>
            <p className="muted mt-2">{t("audit.append_only")}</p>
          </>
        )}
      </Panel>
    </>
  );
}
