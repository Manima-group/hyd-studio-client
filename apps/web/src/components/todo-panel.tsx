"use client";

import Link from "next/link";
import { useState } from "react";

import { Button, Line, Panel } from "@/components/ui";
import { useI18n } from "@/lib/i18n";
import { resolveLink } from "@/lib/links";
import { usePending } from "@/lib/pending";

const FEW = 8;

/** What waits for the person in their projects, or in one of them. Each line leads to the exact record. */
export function TodoPanel({ projectId }: { projectId?: string }) {
  const { t } = useI18n();
  const [all, setAll] = useState(false);
  const items = usePending().items.filter((x) => x.project_id && (projectId ? x.project_id === projectId : !x.lead));
  if (!items.length) return null;
  return (
    <Panel title={`${t("dashboard.awaiting_you")} (${items.length})`}>
      <p className="muted mb-2">{t("pending.hint")}</p>
      {(all ? items : items.slice(0, FEW)).map((x) => (
        <Line key={`${x.kind}-${x.link}`} item={x.id} title={<Link className="hover:underline" href={resolveLink(x.link, x.project_id)}>{x.title}</Link>}
          hint={`${t(`approval_kind.${x.kind}`)}${projectId ? "" : ` · ${x.project_code}`}`} right={<span aria-hidden className="text-muted">›</span>} />
      ))}
      {items.length > FEW && !all ? <Button variant="secondary" className="mt-3" onClick={() => setAll(true)}>{t("common.show_all", { n: items.length })}</Button> : null}
    </Panel>
  );
}
