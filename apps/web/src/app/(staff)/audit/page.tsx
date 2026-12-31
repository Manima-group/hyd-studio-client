"use client";

import { useState } from "react";

import { DataTable } from "@/components/project/common";
import { Empty, ErrorNote, Loading, PageHead, Pager, Panel, TextField } from "@/components/ui";
import { fmtDateTime } from "@/lib/format";
import { useDebounced } from "@/lib/hooks";
import { useI18n } from "@/lib/i18n";
import { usePaged } from "@/lib/paged";

type Ev = { id: string; at: string; action: string; actor_name: string | null; actor_grant_id: string | null; resource_type: string; resource_id: string | null;
  project_id: string | null; authority: string | null; summary: Record<string, unknown> | null; correlation_id: string | null };

export default function Audit() {
  const { t, locale } = useI18n();
  const [action, setAction] = useState("");
  const [type, setType] = useState("");
  const settled = { action: useDebounced(action), resource_type: useDebounced(type) };
  const res = usePaged<Ev>("/audit", settled, 100);
  return (
    <>
      <PageHead title={t("nav.audit")} subtitle={t("audit.subtitle")} />
      <Panel>
        <div className="mb-3 grid gap-2 sm:grid-cols-2">
          <TextField label={t("audit.action")} value={action} onChange={(e) => setAction(e.target.value)} placeholder="quotation.issued" />
          <TextField label={t("audit.resource_type")} value={type} onChange={(e) => setType(e.target.value)} placeholder="payment" />
        </div>
        {res.error ? <ErrorNote error={res.error} /> : !res.data ? <Loading /> : (
          <>
            <DataTable empty={<Empty>{t("audit.none")}</Empty>} head={[t("audit.when"), t("audit.who"), t("audit.action"), t("audit.resource"), t("audit.authority"), t("audit.details")]}
              rows={res.data.items.map((e) => [fmtDateTime(e.at, locale), e.actor_name ?? (e.actor_grant_id ? t("audit.client") : t("audit.system")), e.action,
                `${e.resource_type}${e.resource_id ? ` · ${e.resource_id.slice(0, 8)}` : ""}`, e.authority ?? "—",
                <code key="s" className="text-[11px] break-all">{e.summary ? JSON.stringify(e.summary) : ""}</code>])} />
            <Pager page={res.data} onChange={res.setOffset} />
            <p className="muted mt-2">{t("audit.append_only")}</p>
          </>
        )}
      </Panel>
    </>
  );
}
