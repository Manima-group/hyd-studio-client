"use client";

import type { LucideIcon } from "lucide-react";
import Link from "next/link";
import {
  useCallback, useEffect, useId, useRef, useState,
  type ButtonHTMLAttributes, type InputHTMLAttributes, type MouseEvent, type ReactNode, type SelectHTMLAttributes, type TextareaHTMLAttributes,
} from "react";

import { useSetPageTitle } from "@/components/page-title";
import { useToast } from "@/components/toast";
import { ApiError, type Page } from "@/lib/api";
import { errorText, useI18n } from "@/lib/i18n";
import { fieldTexts } from "@/lib/messages";
import { usePending } from "@/lib/pending";
import { useModalDialog } from "@/lib/top-dialog";

// ---------------------------------------------------------------- layout
/** Names the page in the header, and puts what it is for and its main actions at the top of the content. */
export function PageHead({ title, crumb, subtitle, actions }: { title: string; crumb?: string; subtitle?: ReactNode; actions?: ReactNode }) {
  useSetPageTitle(title, crumb);
  if (!subtitle && !actions) return null;
  return (
    <div className="flex flex-wrap items-center justify-between gap-3">
      {subtitle ? <p className="min-w-0 flex-1 basis-60 text-[12.5px] text-muted">{subtitle}</p> : <span />}
      {actions ? <div className="flex flex-wrap items-center gap-2">{actions}</div> : null}
    </div>
  );
}

export function Panel({ title, icon: Icon, sub, actions, children, className = "" }: {
  title?: ReactNode; icon?: LucideIcon; sub?: ReactNode; actions?: ReactNode; children: ReactNode; className?: string;
}) {
  return (
    <section className={`panel ${className}`}>
      {title || actions ? (
        <div className={`${sub ? "mb-1" : "mb-2.5"} flex flex-wrap items-center justify-between gap-2`}>
          {title ? <h2 className="flex items-center gap-2 text-[15px] font-bold tracking-[-0.01em]">{Icon ? <Icon size={16} aria-hidden className="shrink-0" /> : null}<span>{title}</span></h2> : <span />}
          {actions ? <div className="flex flex-wrap items-end gap-2">{actions}</div> : null}
        </div>
      ) : null}
      {sub ? <p className="mb-3 text-[12.5px] text-muted">{sub}</p> : null}
      {children}
    </section>
  );
}

/** One figure. `strong` marks the figure that matters most in its row. */
export function Metric({ label, value, hint, href, strong }: { label: string; value: ReactNode; hint?: ReactNode; href?: string; strong?: boolean }) {
  const soft = strong ? "text-[#c0c3b8]" : "text-muted";
  const box = `block rounded-xl border px-4 py-3.5 ${strong ? "border-sidebar bg-sidebar" : "border-line bg-white"}`;
  const body = (
    <>
      <span className={`block text-xs ${soft}`}>{label}</span>
      <strong className={`mt-1 block text-[19px] leading-snug font-bold tracking-[-0.03em] break-words sm:text-[23px] ${strong ? "text-brand" : ""}`}>{value}</strong>
      {hint ? <span className={`mt-0.5 block text-[11.5px] ${soft}`}>{hint}</span> : null}
    </>
  );
  return href ? <Link href={href} className={`${box} hover:border-brand-deep`}>{body}</Link> : <div className={box}>{body}</div>;
}

export function Metrics({ children }: { children: ReactNode }) {
  return <div className="grid grid-cols-2 gap-3.5 lg:grid-cols-4">{children}</div>;
}

/** Says that this record waits for the signed-in person: something to do, or something of somebody else's to check. */
export function TodoTag({ id }: { id?: string }) {
  const { t } = useI18n();
  const found = usePending().items.find((x) => x.id === id);
  return found ? <span data-todo={found.act} className="mr-1.5 inline-block rounded bg-bad px-1.5 py-0.5 align-middle text-[10px] leading-none font-bold text-white">{t(`pending.${found.act}`)}</span> : null;
}

const CONTROLS = "a, button, input, select, textarea, label, summary, dialog";
/** A press anywhere on a row does the same as its title, or its View button when the title leads nowhere. */
export function openRow(e: MouseEvent<HTMLElement>) {
  if ((e.target as HTMLElement).closest(CONTROLS) || window.getSelection()?.toString()) return;
  e.currentTarget.querySelector<HTMLElement>("[data-title] a, [data-title] button, [data-view]")?.click();
}

/** `item` is the id of the record in this row: a notification about it can lead here, and it is marked while it waits for the person. */
export function Line({ title, hint, right, item }: { title: ReactNode; hint?: ReactNode; right?: ReactNode; item?: string }) {
  return (
    <div data-row data-item={item} onClick={openRow} className="flex flex-wrap items-center justify-between gap-2.5 border-b border-line py-2.5 last:border-b-0">
      <div className="min-w-0 flex-1 basis-40">
        <strong data-title className="block text-[13px] font-semibold break-words"><TodoTag id={item} />{title}</strong>
        {hint ? <span className="muted">{hint}</span> : null}
      </div>
      {right ? <div className="max-w-full shrink-0 text-right">{right}</div> : null}
    </div>
  );
}

export function Progress({ value, label }: { value: number | string; label: string }) {
  const n = Math.max(0, Math.min(100, Number(value) || 0));
  return (
    <div className="track" role="progressbar" aria-label={label} aria-valuenow={n} aria-valuemin={0} aria-valuemax={100}>
      <b style={{ width: `${n}%` }} />
    </div>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <p className="rounded-lg bg-[#f6f6f1] px-3 py-4 text-center text-xs text-muted">{children}</p>;
}

/** Under a list: which rows these are, and the way to the others. Nothing when they all fit on one page. */
export function Pager({ page, onChange }: { page?: Pick<Page<unknown>, "total" | "limit" | "offset">; onChange: (offset: number) => void }) {
  const { t } = useI18n();
  if (!page || (page.total <= page.limit && page.offset === 0)) return null;
  const { total, limit, offset } = page;
  return (
    <nav aria-label={t("common.pages")} className="no-print mt-3 flex flex-wrap items-center gap-2">
      <Button variant="secondary" disabled={offset === 0} onClick={() => onChange(Math.max(0, offset - limit))}>{t("common.previous")}</Button>
      <span className="muted" role="status">{t("common.showing", { from: Math.min(offset + 1, total), to: Math.min(offset + limit, total), total })}</span>
      <Button variant="secondary" disabled={offset + limit >= total} onClick={() => onChange(offset + limit)}>{t("common.next")}</Button>
    </nav>
  );
}

export function Loading() {
  const { t } = useI18n();
  return <p className="muted py-4" role="status">{t("common.loading")}</p>;
}

export function ErrorNote({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  const { t } = useI18n();
  const status = (error as { status?: number } | null)?.status ?? -1;
  return (
    <div className="rounded-lg bg-[#fae8e3] px-3 py-2.5 text-xs text-[#a24a39]" role="alert">
      {errorText(t, error)}{" "}
      {/* Asking again does not help when it is not there or not allowed. */}
      {[401, 403, 404].includes(status) ? null
        : <button type="button" className="font-semibold underline" onClick={onRetry ?? (() => window.location.reload())}>{t("common.retry")}</button>}
    </div>
  );
}

const STATUS_TONE: Record<string, string> = {
  verified: "ok", approved: "ok", accepted: "ok", paid: "ok", done: "ok", published: "ok", closed: "ok", active: "ok",
  issued: "info", submitted: "info", review: "info", awaiting_client: "info", in_progress: "info", ordered: "info",
  received: "ok", completed: "ok", finalized: "ok", handed_over: "ok", converted: "ok", applied: "ok", pass: "ok",
  won: "ok", quotation_draft: "info", quotation_sent: "warn", quoting: "info", site_visit_completed: "ok", site_visit_in_progress: "info", site_visit_review: "warn", site_visit_scheduled: "info", contacted: "info", new: "warn",
  client_approved: "ok", valid: "ok", clean: "ok",
  pending: "warn", draft: "gray", assigned: "warn", partially_paid: "warn", partially_received: "warn", returned: "warn",
  correction_requested: "warn", new_requested: "warn", changes_requested: "warn", blocked: "bad", rework: "warn",
  exception: "warn", open: "warn", requested: "warn", validated: "info", project_verified: "info", accounts_reviewed: "info",
  reversal_pending: "warn", owner_approved: "info", impact_estimated: "info", corrected: "info", scheduled: "info",
  resolved: "info", reopened: "warn", locked: "bad", on_hold: "warn", quality_inspection: "info", handover_ready: "info",
  rejected: "bad", cancelled: "gray", revoked: "gray", expired: "gray", withdrawn: "gray", superseded: "gray",
  reversed: "gray", lost: "gray", fail: "bad", failed: "bad", overdue: "bad", client_declined: "gray", declined: "bad", archived: "gray",
};

export function StatusTag({ status, label }: { status: string; label?: string }) {
  const { t } = useI18n();
  const tone = STATUS_TONE[status] ?? "gray";
  return <span className={`tag-${tone}`}>{label ?? t(`status.${status}`)}</span>;
}

// ---------------------------------------------------------------- form controls
type FieldProps = { label: ReactNode; error?: string; hint?: string; className?: string };

export function TextField({ label, error, hint, className = "", ...rest }: FieldProps & InputHTMLAttributes<HTMLInputElement>) {
  const id = useId();
  return (
    <div className={className}>
      <label htmlFor={id} className="field-label">{label}{rest.required ? " *" : ""}</label>
      <input id={id} className="input" aria-invalid={error ? true : undefined} aria-describedby={error || hint ? `${id}-d` : undefined} {...rest} />
      {error || hint ? <p id={`${id}-d`} className={`mt-1 text-[11px] ${error ? "text-bad" : "text-muted"}`}>{error ?? hint}</p> : null}
    </div>
  );
}

export function TextArea({ label, error, hint, className = "", ...rest }: FieldProps & TextareaHTMLAttributes<HTMLTextAreaElement>) {
  const id = useId();
  return (
    <div className={className}>
      <label htmlFor={id} className="field-label">{label}{rest.required ? " *" : ""}</label>
      <textarea id={id} rows={3} className="input" aria-invalid={error ? true : undefined} {...rest} />
      {error || hint ? <p className={`mt-1 text-[11px] ${error ? "text-bad" : "text-muted"}`}>{error ?? hint}</p> : null}
    </div>
  );
}

export function SelectField({ label, error, className = "", options, placeholder, ...rest }:
  FieldProps & SelectHTMLAttributes<HTMLSelectElement> & { options: { value: string; label: string }[]; placeholder?: string }) {
  const id = useId();
  return (
    <div className={className}>
      <label htmlFor={id} className="field-label">{label}{rest.required ? " *" : ""}</label>
      <select id={id} className="input" aria-invalid={error ? true : undefined} {...rest}>
        {placeholder !== undefined ? <option value="">{placeholder}</option> : null}
        {options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
      </select>
      {error ? <p className="mt-1 text-[11px] text-bad">{error}</p> : null}
    </div>
  );
}

export function Check({ label, ...rest }: { label: ReactNode } & InputHTMLAttributes<HTMLInputElement>) {
  return (
    <label className="flex items-center gap-2 py-1.5 text-[13px] text-[#32372d]">
      <input type="checkbox" className="h-4 w-4 accent-brand-deep" {...rest} />
      <span>{label}</span>
    </label>
  );
}

export function Button({ busy, variant = "primary", children, className = "", disabled, ...rest }:
  ButtonHTMLAttributes<HTMLButtonElement> & { busy?: boolean; variant?: "primary" | "secondary" | "danger" | "ghost" | "dark" }) {
  return (
    <button type="button" {...rest} className={`btn-${variant} ${className}`} disabled={busy || disabled} aria-busy={busy || undefined}>
      {children}
    </button>
  );
}

// ---------------------------------------------------------------- dialogs and tabs
export function Modal({ open, onClose, title, children, wide }: { open: boolean; onClose: () => void; title: string; children: ReactNode; wide?: boolean }) {
  const ref = useRef<HTMLDialogElement>(null);
  const { t } = useI18n();
  useModalDialog(ref, open);
  return (
    <dialog ref={ref} onClose={onClose} aria-label={title}
      className={`m-auto w-[calc(100vw-24px)] ${wide ? "max-w-3xl" : "max-w-lg"} rounded-xl border border-line bg-white p-0 text-left text-ink shadow-2xl backdrop:bg-black/40`}>
      {open ? (
        <div className="max-h-[85vh] overflow-auto p-5">
          <div className="mb-4 flex items-start justify-between gap-3">
            <h2 className="text-lg font-bold">{title}</h2>
            <button type="button" className="btn-ghost min-h-9 min-w-9 px-2 text-lg leading-none" aria-label={t("common.close")} onClick={onClose}>×</button>
          </div>
          {children}
        </div>
      ) : null}
    </dialog>
  );
}

/** A button for a step that is hard to undo: it says what will happen and asks first. */
export function ConfirmButton({ label, text, onConfirm, busy, variant = "secondary", className, disabled }: {
  label: string; text: string; onConfirm: () => void | Promise<void>; busy?: boolean; variant?: "primary" | "secondary" | "danger" | "ghost"; className?: string; disabled?: boolean;
}) {
  const { t } = useI18n();
  const [open, setOpen] = useState(false);
  return (
    <>
      <Button variant={variant} className={className} busy={busy} disabled={disabled} onClick={() => setOpen(true)}>{label}</Button>
      <Modal open={open} onClose={() => setOpen(false)} title={t("common.please_confirm")}>
        <p className="text-[13.5px]">{text}</p>
        <div className="mt-4 flex flex-wrap justify-end gap-2">
          <Button variant="secondary" onClick={() => setOpen(false)}>{t("common.go_back")}</Button>
          <Button variant={variant === "primary" ? "primary" : "dark"} busy={busy} onClick={async () => { await onConfirm(); setOpen(false); }}>{label}</Button>
        </div>
      </Modal>
    </>
  );
}

/** How many things wait for the person here. Nothing is shown at zero. */
export function Count({ n, className = "" }: { n?: number; className?: string }) {
  const { t } = useI18n();
  if (!n) return null;
  return (
    <span data-testid="count" className={`relative inline-grid min-w-5 place-items-center rounded-full bg-bad px-1.5 text-[10px] leading-5 font-bold text-white ${className}`}>
      <span aria-hidden>{n > 99 ? "99+" : n}</span><span className="sr-only">{t("nav.pending_n", { n })}</span>
    </span>
  );
}

/** Side by side where they fit. On phones and tablets a long row of tabs is one list to choose from, so nothing hides past the edge. */
export function Tabs({ tabs, active, onChange }: { tabs: { id: string; label: string; count?: number }[]; active: string; onChange: (id: string) => void }) {
  const { t } = useI18n();
  const long = tabs.length > 4;
  const elsewhere = tabs.reduce((sum, tab) => sum + (tab.id === active ? 0 : tab.count ?? 0), 0);
  return (
    <>
      {long ? (
        <div className="no-print flex items-center gap-2 py-1.5 lg:hidden">
          <select aria-label={t("nav.section")} value={active} onChange={(e) => onChange(e.target.value)}
            className="min-h-11 w-full min-w-0 rounded-lg border border-line bg-white px-3 text-[14px] font-semibold text-ink focus-visible:outline-2 focus-visible:outline-brand-deep">
            {tabs.map((tab) => <option key={tab.id} value={tab.id}>{tab.count ? `${tab.label} (${tab.count})` : tab.label}</option>)}
          </select>
          <Count n={elsewhere} />
        </div>
      ) : null}
      <div role="tablist" className={`no-print flex-wrap gap-0.5 border-b border-line ${long ? "hidden lg:flex" : "flex"}`}>
        {tabs.map((tab) => (
          <button key={tab.id} role="tab" type="button" aria-selected={active === tab.id} onClick={() => onChange(tab.id)}
            className={`border-b-2 px-3 py-2.5 text-[12.5px] whitespace-nowrap ${active === tab.id ? "border-brand font-semibold text-ink" : "border-transparent text-muted hover:text-ink"}`}>
            {tab.label}<Count n={tab.count} className="ml-1.5" />
          </button>
        ))}
      </div>
    </>
  );
}

// ---------------------------------------------------------------- data hooks
export function useLoad<T>(loader: (signal: AbortSignal) => Promise<T>, deps: unknown[]) {
  const [data, setData] = useState<T | undefined>(undefined);
  const [error, setError] = useState<unknown>(null);
  const [loading, setLoading] = useState(true);
  const [tick, setTick] = useState(0);
  const reload = useCallback(() => setTick((n) => n + 1), []);
  useEffect(() => {
    const ctl = new AbortController();
    // eslint-disable-next-line react-hooks/set-state-in-effect -- data loader: shows the loading state when the request starts
    setLoading(true);
    loader(ctl.signal)
      .then((d) => { setData(d); setError(null); })
      .catch((e) => { if ((e as Error).name !== "AbortError") setError(e); })
      .finally(() => { if (!ctl.signal.aborted) setLoading(false); });
    return () => ctl.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, tick]);
  return { data, error, loading, reload, setData };
}

/** Says how many files arrived. Why one did not is said when it fails. */
export function useUploaded() {
  const toast = useToast();
  const { t } = useI18n();
  return useCallback((done: number, total: number) => {
    if (done && done === total) toast.success(t("media.uploaded_n", { n: done }));
    else if (done) toast.warning(t("media.upload_partly", { n: done, total }));
  }, [t, toast]);
}

/** Runs a mutation with busy state and toasts. Returns the result, or undefined on failure. */
export function useAction() {
  const toast = useToast();
  const { t } = useI18n();
  const [busy, setBusy] = useState(false);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const run = useCallback(async <T,>(fn: () => Promise<T>, success?: string): Promise<T | undefined> => {
    setBusy(true);
    setFieldErrors({});
    try {
      const out = await fn();
      if (success) toast.success(success);
      return out;
    } catch (e) {
      if (e instanceof ApiError) setFieldErrors(fieldTexts(t, e.fields));
      toast.error(e);
      return undefined;
    } finally {
      setBusy(false);
    }
  }, [toast, t]);
  return { run, busy, fieldErrors };
}
