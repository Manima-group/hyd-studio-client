"use client";

import { useState } from "react";

import { ActionButton } from "@/components/project/common";
import { Check, Empty, ErrorNote, Loading, PageHead, Pager, Panel, TextField } from "@/components/ui";
import { fmtDateTime } from "@/lib/format";
import { useDebounced } from "@/lib/hooks";
import { useI18n } from "@/lib/i18n";
import { usePaged } from "@/lib/paged";

type Failure = { id: string; source: string; kind: string; message: string; place: string; trace: string; path: string | null; count: number;
  created_at: string; last_seen_at: string; last_reference: string | null; last_user_name: string | null; release: string | null; resolved_at: string | null };

/** For developers: every unexpected error, grouped by the place in the code, with what is needed to find it in the logs. */
export default function Errors() {
  const { t, locale } = useI18n();
  const [reference, setReference] = useState("");
  const [all, setAll] = useState(false);
  const list = usePaged<Failure>("/errors", { reference: useDebounced(reference), open_only: !all }, 25);
  return (
    <>
      <PageHead title={t("nav.errors")} subtitle={t("errlog.subtitle")} />
      <Panel>
        <div className="mb-3 grid gap-2 sm:grid-cols-[1fr_auto] sm:items-end">
          <TextField label={t("errlog.reference")} value={reference} onChange={(e) => setReference(e.target.value)} hint={t("errlog.reference_hint")} />
          <Check label={t("errlog.show_fixed")} checked={all} onChange={(e) => setAll(e.target.checked)} />
        </div>
        {list.error ? <ErrorNote error={list.error} onRetry={list.reload} /> : !list.data ? <Loading /> : list.data.items.length === 0 ? <Empty>{t("errlog.none")}</Empty> :
          list.data.items.map((e) => (
            <details key={e.id} className="border-b border-line py-2.5 last:border-b-0">
              <summary className="cursor-pointer">
                <strong className="text-[13px] break-words">{e.kind}: {e.message.slice(0, 160)}</strong>
                <span className="muted block break-all">{e.place}</span>
                <span className="muted block">{t("errlog.times", { n: e.count })} · {fmtDateTime(e.last_seen_at, locale)}{e.path ? ` · ${e.path}` : ""}</span>
              </summary>
              <dl className="muted mt-2 grid gap-1 break-all">
                <div>{t("errlog.reference")}: <code>{e.last_reference ?? "—"}</code></div>
                <div>{t("errlog.person")}: {e.last_user_name ?? "—"}</div>
                <div>{t("errlog.first_seen")}: {fmtDateTime(e.created_at, locale)}</div>
                <div>{t("errlog.release")}: {e.release ?? "—"}</div>
              </dl>
              <pre tabIndex={0} className="my-2 max-h-80 overflow-auto rounded-lg bg-[#f6f6f1] p-3 text-[11px]">{e.trace}</pre>
              {e.resolved_at ? <span className="tag-ok">{t("errlog.fixed")}</span>
                : <ActionButton path={`/errors/${e.id}/resolve`} label={t("errlog.mark_fixed")} onDone={list.reload} />}
            </details>
          ))}
        <Pager page={list.data} onChange={list.setOffset} />
      </Panel>
    </>
  );
}
