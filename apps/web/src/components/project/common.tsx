"use client";

import { useRef, useState, type FormEvent, type ReactNode } from "react";

import { ReviewSheet, type ReviewRef } from "@/components/review-sheet";
import { Button, Check, ConfirmButton, Modal, SelectField, TextArea, useAction, useUploaded } from "@/components/ui";
import { useCardLabels } from "@/components/ui/table";
import type { Project } from "@/app/(staff)/projects/page";
import { api, uploadWithProgress } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { doneText } from "@/lib/messages";
import { lighterPhoto } from "@/lib/photo";

export type TabProps = { project: Project; reload: () => void };

export type Room = { id: string; name: string; floor: string | null; room_type: string; notes: string | null; sort: number; row_version: number };
export type Stage = { id: string; name: string; weight: string; sort: number; milestone_review: boolean; milestone_status: string; row_version: number };

export type Media = {
  id: string; kind: string; original_name: string | null; mime: string; size_bytes: number; caption: string | null; status: string;
  room_id: string | null; stage_id: string | null; task_id: string | null; created_at: string; taken_at: string | null;
  url: string; thumb_url: string | null; variants: string[]; client_visible?: boolean;
};

/** Strips empty strings so optional API fields are sent as null rather than "". */
export function clean<T extends Record<string, unknown>>(o: T): Record<string, unknown> {
  return Object.fromEntries(Object.entries(o).map(([k, v]) => [k, v === "" ? null : v]));
}

/** Small form-state helper: `const [f, set, setF] = useForm({...})` then `onChange={set("field")}`. */
type Widen<T> = { [K in keyof T]: T[K] extends boolean ? boolean : string };

export function useForm<T extends Record<string, string | boolean>>(initial: T) {
  const [f, setF] = useState<Widen<T>>(initial as Widen<T>);
  const set = (k: keyof T) => (e: { target: { value: string; type?: string; checked?: boolean } }) =>
    setF((prev) => ({ ...prev, [k]: e.target.type === "checkbox" ? Boolean(e.target.checked) : e.target.value }));
  return [f, set, setF] as const;
}

/**
 * A button that posts to an endpoint and then refreshes. When `reason` is set, a dialog asks for the reason first
 * (the API requires a written reason for returns, rejections, withdrawals and reversals). When `check` is set, the full
 * record is shown first, so that nobody sends or approves something they have not seen. `tick` is a statement the person
 * must confirm before the button works; it is sent as `key: true`.
 */
export function ActionButton({ path, body, label, success, onDone, reason, reasonKey = "reason", variant = "secondary", confirm, minReason = 3, check, tick }: {
  path: string; body?: Record<string, unknown>; label: string; success?: string; onDone?: (r: unknown) => void;
  reason?: string; reasonKey?: string; variant?: "primary" | "secondary" | "danger" | "ghost"; confirm?: string; minReason?: number;
  check?: ReviewRef; tick?: { key: string; label: string };
}) {
  const { t } = useI18n();
  const { run, busy } = useAction();
  const [open, setOpen] = useState(false);
  const [text, setText] = useState("");
  const [ticked, setTicked] = useState(false);
  const tickBox = tick ? <div className="w-full"><Check label={tick.label} checked={ticked} onChange={(e) => setTicked(e.target.checked)} /></div> : null;
  const send = async (extra: Record<string, unknown> = {}) => {
    const r = await run(() => api.post(path, { ...(body ?? {}), ...(tick ? { [tick.key]: ticked } : {}), ...extra }), success ?? doneText(t, path, { ...(body ?? {}), ...extra }));
    if (r !== undefined) {
      setOpen(false);
      setText("");
      onDone?.(r);
    }
  };
  if (check) {
    return (
      <>
        <Button variant={variant} className="min-h-8 px-2.5 text-xs" onClick={() => setOpen(true)}>{label}</Button>
        <Modal open={open} onClose={() => setOpen(false)} title={label} wide>
          <p className="muted mb-3">{t("review.check_first")}</p>
          <ReviewSheet of={check} />
          <div className="mt-4 flex flex-wrap items-center gap-2 border-t border-line pt-4">
            {tickBox}
            <Button variant={variant} busy={busy} disabled={Boolean(tick) && !ticked} onClick={() => void send()}>{label}</Button>
            <Button variant="ghost" onClick={() => setOpen(false)}>{t("common.cancel")}</Button>
            {confirm ? <span className="muted">{confirm}</span> : null}
          </div>
        </Modal>
      </>
    );
  }
  if (!reason) {
    return (
      <>
        {tickBox}
        {confirm ? <ConfirmButton variant={variant} busy={busy} disabled={Boolean(tick) && !ticked} className="min-h-8 px-2.5 text-xs" label={label} text={confirm} onConfirm={() => send()} />
          : <Button variant={variant} busy={busy} disabled={Boolean(tick) && !ticked} className="min-h-8 px-2.5 text-xs" onClick={() => void send()}>{label}</Button>}
      </>
    );
  }
  return (
    <>
      <Button variant={variant} className="min-h-8 px-2.5 text-xs" onClick={() => setOpen(true)}>{label}</Button>
      <Modal open={open} onClose={() => setOpen(false)} title={label}>
        <form onSubmit={(e: FormEvent) => { e.preventDefault(); void send({ [reasonKey]: text }); }} className="grid gap-3">
          <TextArea label={reason} required minLength={minReason} value={text} onChange={(e) => setText(e.target.value)} />
          <Button type="submit" busy={busy} variant={variant === "danger" ? "danger" : "primary"}>{label}</Button>
        </form>
      </Modal>
    </>
  );
}

/** Uploads one or more files as project media and reports their ids. */
export function MediaUploader({ projectId, kind = "photo", accept = "image/*,application/pdf", multiple = true, label, onUploaded, extra, capture }: {
  projectId: string; kind?: string; accept?: string; multiple?: boolean; label?: string; onUploaded: (media: Media[]) => void;
  extra?: Record<string, string>; capture?: boolean;
}) {
  const { t } = useI18n();
  const { run } = useAction();
  const uploaded = useUploaded();
  const input = useRef<HTMLInputElement>(null);
  const [pct, setPct] = useState<number | null>(null);
  const upload = async (files: FileList | null) => {
    if (!files?.length) return;
    const total = files.length; // the list empties with the input
    const done: Media[] = [];
    for (const file of Array.from(files)) {
      const form = new FormData();
      form.set("file", kind === "photo" ? await lighterPhoto(file) : file);
      form.set("kind", kind);
      for (const [k, v] of Object.entries(extra ?? {})) if (v) form.set(k, v);
      const m = await run(() => uploadWithProgress<Media>(`/projects/${projectId}/media`, form, setPct));
      if (m) done.push(m);
    }
    setPct(null);
    if (input.current) input.current.value = "";
    uploaded(done.length, total);
    if (done.length) onUploaded(done);
  };
  return (
    <div className="flex items-center gap-2">
      <label className="btn-secondary min-h-8 cursor-pointer px-2.5 text-xs">
        {label ?? t("media.upload")}
        <input ref={input} type="file" className="sr-only" accept={accept} multiple={multiple}
          capture={capture ? "environment" : undefined} onChange={(e) => void upload(e.target.files)} />
      </label>
      {pct !== null ? <span className="muted" role="status">{t("media.uploading", { pct })}</span> : null}
    </div>
  );
}

export function MediaThumbs({ ids }: { ids: string[] }) {
  const { t } = useI18n();
  if (!ids?.length) return null;
  return (
    <div className="mt-1 flex flex-wrap gap-1.5">
      {ids.map((id) => (
        <a key={id} href={`/api/v1/media/${id}/file`} target="_blank" rel="noreferrer" className="text-[11px] underline">
          {t("media.attachment")}
        </a>
      ))}
    </div>
  );
}

/** Inline select for a status transition among allowed targets. */
export function TransitionSelect({ targets, onPick, label }: { targets: string[]; onPick: (to: string) => void; label: string }) {
  const { t } = useI18n();
  if (!targets.length) return null;
  return (
    <SelectField label={label} value="" placeholder={t("common.choose")} onChange={(e) => e.target.value && onPick(e.target.value)}
      options={targets.map((s) => ({ value: s, label: t(`status.${s}`) }))} />
  );
}

export function Grid({ children, cols = 2 }: { children: ReactNode; cols?: 2 | 3 | 4 }) {
  const c = cols === 4 ? "lg:grid-cols-4 sm:grid-cols-2" : cols === 3 ? "lg:grid-cols-3 sm:grid-cols-2" : "sm:grid-cols-2";
  return <div className={`grid gap-3 ${c}`}>{children}</div>;
}

export function DataTable({ head, rows, empty }: { head: ReactNode[]; rows: ReactNode[][]; empty?: ReactNode }) {
  const table = useCardLabels();
  if (!rows.length && empty) return <>{empty}</>;
  return (
    <div className="table-wrap">
      <table ref={table} className="data-table">
        <thead><tr>{head.map((h, i) => <th key={i}>{h}</th>)}</tr></thead>
        <tbody>{rows.map((r, i) => <tr key={i}>{r.map((c, j) => <td key={j}>{c}</td>)}</tr>)}</tbody>
      </table>
    </div>
  );
}

export const ACTIONS_ROW = "flex flex-wrap items-center gap-1.5";
