"use client";

import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";

import { errorText, useI18n } from "@/lib/i18n";

export type ToastKind = "success" | "error" | "warning" | "info";
type Toast = { id: number; kind: ToastKind; title: string; text?: string };
type Api = {
  show: (kind: ToastKind, title: string, text?: string) => void;
  success: (title: string, text?: string) => void;
  error: (err: unknown, title?: string) => void;
  warning: (title: string, text?: string) => void;
  info: (title: string, text?: string) => void;
};

const DURATION_MS = 5500;
const MAX_VISIBLE = 4;
const COLORS: Record<ToastKind, string> = { success: "#4b8b54", error: "#c34c48", warning: "#d1961b", info: "#48799e" };
const MARKS: Record<ToastKind, string> = { success: "✓", error: "!", warning: "!", info: "i" };

const ToastContext = createContext<Api | null>(null);

function ToastItem({ toast, onClose, closeLabel }: { toast: Toast; onClose: (id: number) => void; closeLabel: string }) {
  const remaining = useRef(DURATION_MS);
  const started = useRef(Date.now());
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
      role={toast.kind === "error" ? "alert" : "status"}
      className="toast pointer-events-auto relative grid grid-cols-[30px_1fr_25px] items-start gap-2.5 overflow-hidden rounded-[10px] border border-[#e4e5df] bg-white px-3 pt-3.5 pb-4 text-ink shadow-[0_9px_30px_#0002]"
      style={{ borderLeft: `4px solid ${color}`, ["--toast-ms" as string]: `${DURATION_MS}ms` }}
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
        <div className="mb-1 text-[13px] font-bold">{toast.title}</div>
        {toast.text ? <div className="text-xs break-words text-[#555b51]">{toast.text}</div> : null}
      </div>
      <button type="button" aria-label={closeLabel} onClick={() => onClose(toast.id)}
        className="min-h-6 min-w-6 rounded p-0.5 text-lg leading-none text-[#777] hover:bg-[#f2f2ee]">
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
  const show = useCallback((kind: ToastKind, title: string, text?: string) => {
    seq.current += 1;
    const id = seq.current;
    // Newest on top; never more than four on screen.
    setToasts((all) => [{ id, kind, title, text }, ...all].slice(0, MAX_VISIBLE));
  }, []);

  const value = useMemo<Api>(() => ({
    show,
    success: (title, text) => show("success", title, text),
    warning: (title, text) => show("warning", title, text),
    info: (title, text) => show("info", title, text),
    error: (err, title) => {
      const e = err as { fields?: Record<string, string> };
      const fields = e?.fields && Object.keys(e.fields).length
        ? " " + Object.entries(e.fields).map(([k, v]) => `${k}: ${v}`).join("; ")
        : "";
      show("error", title ?? t("toast.error_title"), errorText(t, err) + fields);
    },
  }), [show, t]);

  return (
    <ToastContext.Provider value={value}>
      {children}
      <div aria-live="polite" className="no-print pointer-events-none fixed top-5 right-5 z-[10000] grid w-[min(390px,calc(100vw-28px))] gap-2.5">
        {toasts.map((x) => <ToastItem key={x.id} toast={x} onClose={close} closeLabel={t("common.close")} />)}
      </div>
    </ToastContext.Provider>
  );
}

export function useToast(): Api {
  const ctx = useContext(ToastContext);
  if (!ctx) throw new Error("useToast outside ToastProvider");
  return ctx;
}
