"use client";

import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, useSyncExternalStore, type ReactNode } from "react";
import { createPortal } from "react-dom";

import { useI18n } from "@/lib/i18n";
import { describeError } from "@/lib/messages";
import { getTopDialog, subscribeTopDialog } from "@/lib/top-dialog";

export type ToastKind = "success" | "error" | "warning" | "info";
type Toast = { id: number; kind: ToastKind; title: string; text?: string; details?: string[] };
type Api = {
  show: (kind: ToastKind, title: string, text?: string, details?: string[]) => void;
  success: (title: string, text?: string) => void;
  error: (err: unknown) => void;
  warning: (title: string, text?: string) => void;
  info: (title: string, text?: string) => void;
};

/** Problems stay longer than good news: there is more to read, and something to do. */
const DURATION_MS: Record<ToastKind, number> = { success: 5500, info: 5500, warning: 11000, error: 11000 };
const MAX_VISIBLE = 4;
const COLORS: Record<ToastKind, string> = { success: "#4b8b54", error: "#c34c48", warning: "#d1961b", info: "#48799e" };
const MARKS: Record<ToastKind, string> = { success: "✓", error: "!", warning: "!", info: "i" };

const ToastContext = createContext<Api | null>(null);

function ToastItem({ toast, onClose, closeLabel }: { toast: Toast; onClose: (id: number) => void; closeLabel: string }) {
  const remaining = useRef(DURATION_MS[toast.kind]);
  const started = useRef(0);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const start = useCallback(() => {
    started.current = Date.now();
    timer.current = setTimeout(() => onClose(toast.id), remaining.current);
  }, [onClose, toast.id]);
  const pause = useCallback(() => {
    if (timer.current) clearTimeout(timer.current);
    remaining.current -= Date.now() - started.current;
  }, []);

  useEffect(() => {
    start();
    return () => {
      if (timer.current) clearTimeout(timer.current);
    };
  }, [start]);

  const color = COLORS[toast.kind];
  return (
    <div
      role={toast.kind === "error" || toast.kind === "warning" ? "alert" : "status"}
      data-toast={toast.kind}
      className="toast pointer-events-auto relative grid grid-cols-[30px_1fr_32px] items-center gap-2.5 overflow-hidden rounded-[10px] border border-[#e4e5df] bg-white px-3 pt-3.5 pb-4 text-ink shadow-[0_9px_30px_#0002]"
      style={{ borderLeft: `4px solid ${color}`, ["--toast-ms" as string]: `${DURATION_MS[toast.kind]}ms` }}
      onMouseEnter={pause}
      onMouseLeave={start}
      onFocus={pause}
      onBlur={start}
    >
      <span aria-hidden className="grid h-7 w-7 place-items-center rounded-full text-base font-extrabold"
        style={{ color, background: `color-mix(in srgb, ${color} 14%, white)` }}>
        {MARKS[toast.kind]}
      </span>
      <div className="min-w-0">
        <div className="text-[13.5px] leading-snug font-bold break-words">{toast.title}</div>
        {toast.text ? <div className="mt-1 text-[12.5px] break-words text-[#454a41]">{toast.text}</div> : null}
        {toast.details?.length ? <ul className="mt-1 list-disc pl-4 text-[12.5px] break-words text-[#454a41]">{toast.details.map((d) => <li key={d}>{d}</li>)}</ul> : null}
      </div>
      <button type="button" aria-label={closeLabel} onClick={() => onClose(toast.id)}
        className="grid h-8 w-8 place-items-center self-start rounded text-lg leading-none text-[#777] hover:bg-[#f2f2ee]">
        ×
      </button>
      <div className="toast-progress absolute inset-x-0 bottom-0 h-1" style={{ background: `color-mix(in srgb, ${color} 15%, white)` }}>
        <b className="block h-full" style={{ background: color }} />
      </div>
    </div>
  );
}

export function ToastProvider({ children }: { children: ReactNode }) {
  const { t } = useI18n();
  const [toasts, setToasts] = useState<Toast[]>([]);
  const seq = useRef(0);

  const close = useCallback((id: number) => setToasts((all) => all.filter((x) => x.id !== id)), []);
  const show = useCallback((kind: ToastKind, title: string, text?: string, details?: string[]) => {
    seq.current += 1;
    const id = seq.current;
    // Newest on top; never more than four on screen.
    // The same message again replaces the one that is there, e.g. when several photos fail for one reason.
    setToasts((all) => [{ id, kind, title, text, details }, ...all.filter((x) => x.kind !== kind || x.title !== title || x.text !== text)].slice(0, MAX_VISIBLE));
  }, []);

  const value = useMemo<Api>(() => ({
    show,
    success: (title, text) => show("success", title, text),
    warning: (title, text) => show("warning", title, text),
    info: (title, text) => show("info", title, text),
    error: (err) => {
      const p = describeError(t, err);
      show(p.kind, p.title, p.text, p.details);
    },
  }), [show, t]);

  // An open dialog covers the page and makes everything outside it inert, so the messages move into it.
  const dialog = useSyncExternalStore(subscribeTopDialog, getTopDialog, () => null);
  const stack = (
    <div aria-live="polite" className="no-print pointer-events-none fixed inset-x-3 top-3 z-[10000] mx-auto grid max-w-[420px] gap-2.5 sm:inset-x-auto sm:top-5 sm:right-5 sm:w-[390px]">
      {toasts.map((x) => <ToastItem key={x.id} toast={x} onClose={close} closeLabel={t("toast.dismiss")} />)}
    </div>
  );
  return (
    <ToastContext.Provider value={value}>
      {children}
      {dialog ? createPortal(stack, dialog) : stack}
    </ToastContext.Provider>
  );
}

export function useToast(): Api {
  const ctx = useContext(ToastContext);
  if (!ctx) throw new Error("useToast outside ToastProvider");
  return ctx;
}
