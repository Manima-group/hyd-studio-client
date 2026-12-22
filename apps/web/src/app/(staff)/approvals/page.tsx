"use client";

import Link from "next/link";

import { ActionButton, ACTIONS_ROW } from "@/components/project/common";
import { ViewButton } from "@/components/review-sheet";
import { Empty, ErrorNote, Line, Loading, PageHead, Panel, useLoad } from "@/components/ui";
import { api } from "@/lib/api";
import { fmtDateTime } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import { resolveLink } from "@/lib/links";

type Item = { kind: string; id: string; project_id: string | null; project_code: string | null; title: string; link: string; since: string };
type Step = { path: string; label: string; body?: Record<string, unknown>; reason?: string; reasonKey?: string; tick?: { key: string; label: string } };

const back = (path: string, reasonKey?: string, body?: Record<string, unknown>): Step => ({ path, label: "common.return", reason: "common.reason", reasonKey, body });

/**
 * The decisions that can be taken right under the details: first the approval, then the way to send it back. Kinds that are
 * missing here need more than a yes or no (which stage a bill is at, text for the client), and are decided on their own screen.
 */
const DECIDE: Record<string, (id: string) => Step[]> = {
  work_update: (id) => [{ path: `/work-updates/${id}/verify`, label: "common.verify" }, back(`/work-updates/${id}/return`)],
  survey: (id) => [{ path: `/surveys/${id}/verify`, label: "common.verify" }, back(`/surveys/${id}/return`)],
  estimate: (id) => [{ path: `/estimates/${id}/approve`, label: "common.approve" }, back(`/estimates/${id}/return`)],
  design: (id) => [{ path: `/design-versions/${id}/send-to-client`, label: "design.send_to_client" }, back(`/design-versions/${id}/return-to-draft`)],
  change_order: (id) => [{ path: `/change-orders/${id}/owner-decision`, label: "common.approve", body: { decision: "approve" } },
    back(`/change-orders/${id}/owner-decision`, "note", { decision: "return" })],
  material_request: (id) => [{ path: `/material-requests/${id}/decision`, label: "common.approve", body: { decision: "approve" },
    tick: { key: "need_verified", label: "materials.need_verified" } },
    { path: `/material-requests/${id}/decision`, label: "common.reject", reason: "common.reason", reasonKey: "note", body: { decision: "reject" } }],
  purchase_order: (id) => [{ path: `/purchase-orders/${id}/action`, label: "common.approve", body: { action: "approve" } }],
  payment: (id) => [{ path: `/payments/${id}/verify`, label: "common.verify" },
    { path: `/payments/${id}/reject`, label: "common.reject", reason: "common.reason" }],
  payment_reversal: (id) => [{ path: `/payments/${id}/decide-reversal`, label: "finance.approve_reversal", body: { approve: true } },
    { path: `/payments/${id}/decide-reversal`, label: "finance.keep_payment", body: { approve: false } }],
  site_visit: (id) => [{ path: `/site-visits/${id}/approve`, label: "visits.approve" }, back(`/site-visits/${id}/return`)],
  snag: (id) => [{ path: `/snags/${id}/verify`, label: "common.verify", body: { accepted: true } }, back(`/snags/${id}/verify`, "note", { accepted: false })],
};

function Items({ items, onDone, decide }: { items: Item[]; onDone: () => void; decide?: boolean }) {
  const { t, locale } = useI18n();
  return Array.from(new Set(items.map((i) => i.kind))).map((kind) => (
    <Panel key={kind} title={`${t(`approval_kind.${kind}`)} (${items.filter((i) => i.kind === kind).length})`}>
      {items.filter((i) => i.kind === kind).map((i) => {
        const href = resolveLink(i.link, i.project_id);
        return (
          <Line key={i.id} title={<Link className="hover:underline" href={href}>{i.title}</Link>}
            hint={`${i.project_code ? `${i.project_code} · ` : ""}${t("approvals.waiting_since", { time: fmtDateTime(i.since, locale) })}`}
            right={<ViewButton of={i} name={i.title}>
              {(close) => <div className={ACTIONS_ROW}>
                {decide ? (DECIDE[kind]?.(i.id) ?? []).map((s, n) => (
                  <ActionButton key={s.label} path={s.path} body={s.body} label={t(s.label)} variant={n === 0 ? "primary" : "secondary"}
                    reason={s.reason ? t(s.reason) : undefined} reasonKey={s.reasonKey}
                    tick={s.tick ? { ...s.tick, label: t(s.tick.label) } : undefined} onDone={() => { close(); onDone(); }} />
                )) : null}
                <Link className={decide && !DECIDE[kind] ? "btn-primary" : "btn-ghost"} href={href}>{decide && !DECIDE[kind] ? t("review.decide_there") : t("review.open_there")}</Link>
              </div>}
            </ViewButton>} />
        );
      })}
    </Panel>
  ));
}

export default function Approvals() {
  const { t } = useI18n();
  const mine = useLoad((s) => api.get<Item[]>("/approvals", s), []);
  const sent = useLoad((s) => api.get<Item[]>("/approvals/sent", s), []);
  return (
    <>
      <PageHead title={t("nav.approvals")} subtitle={t("approvals.subtitle")} />
      {mine.error ? <ErrorNote error={mine.error} onRetry={mine.reload} /> : !mine.data ? <Loading /> : mine.data.length === 0
        ? <Panel><Empty>{t("approvals.none")}</Empty></Panel> : <Items items={mine.data} onDone={mine.reload} decide />}
      <h2 className="mt-2 text-lg font-bold">{t("approvals.sent")}</h2>
      {sent.error ? <ErrorNote error={sent.error} onRetry={sent.reload} /> : !sent.data ? <Loading /> : sent.data.length === 0
        ? <Panel><Empty>{t("approvals.sent_none")}</Empty></Panel> : <Items items={sent.data} onDone={sent.reload} />}
    </>
  );
}
