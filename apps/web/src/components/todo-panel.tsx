"use client";

import Link from "next/link";

import { Line, Panel } from "@/components/ui";
import { useI18n } from "@/lib/i18n";
import { resolveLink } from "@/lib/links";
import { usePending } from "@/lib/pending";

/** What waits for the person in their projects, or in one of them. Each line leads to the exact record. */
export function TodoPanel({ projectId }: { projectId?: string }) {
  const { t } = useI18n();
  const items = usePending().items.filter((x) => x.project_id && (projectId ? x.project_id === projectId : !x.lead));
  if (!items.length) return null;
  return (
    <Panel title={`${t("dashboard.awaiting_you")} (${items.length})`}>
      <p className="muted mb-2">{t("pending.hint")}</p>
      {items.map((x) => (
        <Line key={`${x.kind}-${x.link}`} item={x.id} title={<Link className="hover:underline" href={resolveLink(x.link, x.project_id)}>{x.title}</Link>}
          hint={`${t(`approval_kind.${x.kind}`)}${projectId ? "" : ` · ${x.project_code}`}`} right={<span aria-hidden className="text-muted">›</span>} />
      ))}
    </Panel>
  );
}
