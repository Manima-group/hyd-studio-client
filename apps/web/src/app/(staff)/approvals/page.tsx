"use client";

import Link from "next/link";

import { Empty, ErrorNote, Line, Loading, PageHead, Panel, useLoad } from "@/components/ui";
import { api } from "@/lib/api";
import { fmtDateTime } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import { resolveLink } from "@/lib/links";

type Item = { kind: string; id: string; project_id: string | null; project_code: string | null; title: string; link: string; since: string };

export default function Approvals() {
  const { t, locale } = useI18n();
  const res = useLoad((s) => api.get<Item[]>("/approvals", s), []);
  const groups = Array.from(new Set((res.data ?? []).map((i) => i.kind)));
  return (
    <>
      <PageHead title={t("nav.approvals")} subtitle={t("approvals.subtitle")} />
      {res.error ? <ErrorNote error={res.error} onRetry={res.reload} /> : !res.data ? <Loading /> : res.data.length === 0 ? <Panel><Empty>{t("approvals.none")}</Empty></Panel> :
        groups.map((g) => (
          <Panel key={g} title={`${t(`approval_kind.${g}`)} (${res.data!.filter((i) => i.kind === g).length})`}>
            {res.data!.filter((i) => i.kind === g).map((i) => (
              <Line key={`${i.kind}-${i.id}`} title={<Link className="hover:underline" href={resolveLink(i.link, i.project_id)}>{i.title}</Link>}
                hint={`${i.project_code ? `${i.project_code} · ` : ""}${t("approvals.waiting_since", { time: fmtDateTime(i.since, locale) })}`} />
            ))}
          </Panel>
        ))}
      <p className="muted">{t("approvals.own_excluded")}</p>
    </>
  );
}
