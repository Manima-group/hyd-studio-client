"use client";

import { Eye } from "lucide-react";
import { useState, type ReactNode } from "react";

import type { Media } from "@/components/project/common";
import { Button, ErrorNote, Loading, Modal, StatusTag, useLoad } from "@/components/ui";
import { useCardLabels } from "@/components/ui/table";
import { api } from "@/lib/api";
import { fmtDate, fmtDateTime, inr, qty } from "@/lib/format";
import { useI18n } from "@/lib/i18n";

/** What to open: the kind of record, as in the approvals list, and its id. */
export type ReviewRef = { kind: string; id: string };
type Fact = { key: string; type: string; value: unknown };
type Sheet = {
  kind: string; id: string; title: string; status: string | null; project_id: string | null; project: string | null; facts: Fact[];
  notes: { key: string; value: string }[]; people: { key: string; name: string; at: string | null }[]; warnings: string[]; media: Media[];
  table: { columns: { key: string; type: string }[]; rows: unknown[][] } | null;
};

const NUMERIC = ["money", "qty", "percent"];

function useShow() {
  const { t, locale } = useI18n();
  function show(type: string, v: unknown): ReactNode {
    if (v === null || v === undefined || v === "") return "—";
    const s = String(v);
    switch (type) {
      case "text": return s;
      case "money": return inr(s);
      case "qty": return qty(s);
      case "percent": return `${qty(s)}%`;
      case "date": return fmtDate(s, locale);
      case "datetime": return fmtDateTime(s, locale);
      case "map": return <a className="underline" href={s} target="_blank" rel="noreferrer">{t("review.open_map")}</a>;
      default: { // a code, with its translations under this type
        const words = (Array.isArray(v) ? v : [v]).map((x) => { const key = `${type}.${x}`; const w = t(key); return w === key ? String(x) : w; });
        return words.join(", ");
      }
    }
  }
  return show;
}

function Attachment({ m }: { m: Media & { room_name?: string | null } }) {
  const { t } = useI18n();
  const name = [m.room_name, m.caption ?? (m.room_name ? null : m.original_name ?? t("media.attachment"))].filter(Boolean).join(" · ");
  return (
    <figure className="overflow-hidden rounded-lg border border-line bg-[#f6f6f1]">
      <a href={m.url} target="_blank" rel="noreferrer">
        {m.mime.startsWith("image/")
          ? <img src={m.variants.includes("web") ? `${m.url}?variant=web` : m.url} alt={name} loading="lazy" className="max-h-72 w-full object-contain" />
          : <span className="flex h-24 items-center justify-center p-2 text-center text-xs underline">{t("review.open_file")}</span>}
        <figcaption className="truncate p-1.5 text-[11px]">{name}</figcaption>
      </a>
    </figure>
  );
}

/** Everything that was sent, read-only. The API decides what this person may see. */
export function ReviewSheet({ of }: { of: ReviewRef }) {
  const table = useCardLabels();
  const { t, locale } = useI18n();
  const show = useShow();
  const res = useLoad((s) => api.get<Sheet>(`/review/${of.kind}/${of.id}`, s), [of.kind, of.id]);
  if (res.error) return <ErrorNote error={res.error} onRetry={res.reload} />;
  const d = res.data;
  if (!d) return <Loading />;
  const label = (key: string) => t(key.includes(".") ? key : `review.${key}`);
  return (
    <div className="grid gap-4" data-testid="review-sheet">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div><p className="font-semibold">{d.title}</p>{d.project ? <p className="muted">{d.project}</p> : null}</div>
        {d.status ? <StatusTag status={d.status} /> : null}
      </div>
      {d.warnings.map((w) => <p key={w} className="notice">{t(`review.warn_${w}`)}</p>)}
      <dl className="grid gap-x-4 gap-y-2 sm:grid-cols-2">
        {d.people.map((x) => (
          <div key={`${x.key}-${x.name}`}><dt className="muted">{label(x.key)}</dt><dd className="text-[13px]">{x.name}{x.at ? ` · ${fmtDateTime(x.at, locale)}` : ""}</dd></div>
        ))}
        {d.facts.map((x) => <div key={x.key}><dt className="muted">{label(x.key)}</dt><dd className="text-[13px] font-medium break-words">{show(x.type, x.value)}</dd></div>)}
      </dl>
      {d.table ? (
        <div className="table-wrap">
          <table ref={table} className="data-table">
            <thead><tr>{d.table.columns.map((c) => <th key={c.key} className={NUMERIC.includes(c.type) ? "num" : ""}>{label(c.key)}</th>)}</tr></thead>
            <tbody>{d.table.rows.map((r, i) => (
              <tr key={i}>{r.map((v, j) => <td key={j} className={NUMERIC.includes(d.table!.columns[j].type) ? "num" : ""}>{show(d.table!.columns[j].type, v)}</td>)}</tr>
            ))}</tbody>
          </table>
        </div>
      ) : null}
      {d.notes.map((x) => <div key={x.key}><p className="muted">{label(x.key)}</p><p className="text-[13px] whitespace-pre-wrap">{x.value}</p></div>)}
      {d.media.length ? <div><p className="muted mb-1">{t("review.files_n", { n: d.media.length })}</p>
        <div className="grid gap-2 sm:grid-cols-2">{d.media.map((m) => <Attachment key={m.id} m={m} />)}</div></div> : null}
    </div>
  );
}

/** Opens the full details of one record. `children` are the decisions offered underneath, given a way to close the dialog. */
export function ViewButton({ of, name, primary, children }: { of: ReviewRef; name?: string; primary?: boolean; children?: (close: () => void) => ReactNode }) {
  const { t } = useI18n();
  const [open, setOpen] = useState(false);
  return (
    <>
      <Button variant={primary ? "primary" : "secondary"} className="min-h-8 px-2.5 text-xs" data-item={of.id} data-view onClick={() => setOpen(true)} aria-label={name ? `${t("review.view")}: ${name}` : undefined}>
        <Eye size={14} aria-hidden />{t("review.view")}
      </Button>
      <Modal open={open} onClose={() => setOpen(false)} title={t(`approval_kind.${of.kind}`)} wide>
        <ReviewSheet of={of} />
        {children ? <div className="mt-4 flex flex-wrap items-center gap-2 border-t border-line pt-4">{children(() => setOpen(false))}</div> : null}
      </Modal>
    </>
  );
}
