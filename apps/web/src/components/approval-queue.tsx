"use client";

import Link from "next/link";

import { ActionButton, ACTIONS_ROW } from "@/components/project/common";
import { ViewButton } from "@/components/review-sheet";
import { Line, StatusTag } from "@/components/ui";
import { fmtDateTime, inr } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import { resolveLink } from "@/lib/links";

export type QueueItem = {
  kind: string; id: string; project_id: string | null; project_code: string | null; project_title: string | null; title: string; link: string; since: string;
  status: string | null; amount: string | null;
};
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

/** One line per record that waits for a decision. View shows everything that was sent, with the decisions underneath. */
export function QueueList({ items, onDone, decide }: { items: QueueItem[]; onDone: () => void; decide?: boolean }) {
  const { t, locale } = useI18n();
  return items.map((i) => {
    const href = resolveLink(i.link, i.project_id);
    return (
      <Line key={`${i.kind}-${i.id}`} item={i.link.split("/").pop()}
        title={<><span className="tag mr-2">{t(`record.${i.kind}`)}</span><Link className="hover:underline" href={href}>{i.title}</Link></>}
        hint={[i.project_title, i.amount ? inr(i.amount) : null, t("approvals.waiting_since", { time: fmtDateTime(i.since, locale) })].filter(Boolean).join(" · ")}
        right={<div className={ACTIONS_ROW}>{!decide && i.status ? <StatusTag status={i.status} /> : null}<ViewButton of={i} name={i.title} primary={decide}>
          {(close) => <div className={ACTIONS_ROW}>
            {decide ? (DECIDE[i.kind]?.(i.id) ?? []).map((s, n) => (
              <ActionButton key={s.label} path={s.path} body={s.body} label={t(s.label)} variant={n === 0 ? "primary" : "secondary"}
                reason={s.reason ? t(s.reason) : undefined} reasonKey={s.reasonKey}
                tick={s.tick ? { ...s.tick, label: t(s.tick.label) } : undefined} onDone={() => { close(); onDone(); }} />
            )) : null}
            <Link className={decide && !DECIDE[i.kind] ? "btn-primary" : "btn-ghost"} href={href}>{decide && !DECIDE[i.kind] ? t("review.decide_there") : t("review.open_there")}</Link>
          </div>}
        </ViewButton></div>} />
    );
  });
}
