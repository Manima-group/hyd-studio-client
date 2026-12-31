"use client";

import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";

import { en, type MessageKey } from "./en";

export type Locale = "en" | "te" | "hi";
export const LOCALES: { code: Locale; label: string }[] = [
  { code: "en", label: "English" },
  { code: "te", label: "తెలుగు" },
  { code: "hi", label: "हिन्दी" },
];
type Dict = Record<MessageKey, string>;
/** English comes with the app and is the fallback; the others are fetched when somebody chooses them. */
const DICTS: Partial<Record<Locale, Dict>> = { en };
const FETCH: Record<Exclude<Locale, "en">, () => Promise<Dict>> = {
  te: () => import("./te").then((m) => m.te),
  hi: () => import("./hi").then((m) => m.hi),
};
const known = (l: string | null): l is Locale => LOCALES.some((x) => x.code === l);

export async function loadLocale(l: Locale): Promise<void> {
  if (l !== "en") DICTS[l] ??= await FETCH[l]();
}

const STORAGE_KEY = "hyd.locale";

export type TFunc = (key: MessageKey | string, vars?: Record<string, string | number | null | undefined>) => string;

export function translate(locale: Locale, key: string, vars?: Record<string, string | number | null | undefined>): string {
  const dict = (DICTS[locale] ?? en) as Record<string, string>;
  let s = dict[key] ?? (en as Record<string, string>)[key];
  if (s === undefined) {
    // Status and enum values fall back to a readable form of the identifier.
    const last = key.split(".").pop() ?? key;
    s = last.replace(/_/g, " ");
  }
  if (vars) for (const [k, v] of Object.entries(vars)) s = s.replaceAll(`{${k}}`, v === null || v === undefined ? "" : String(v));
  return s;
}

type Ctx = { locale: Locale; setLocale: (l: Locale) => void; t: TFunc };
const I18nContext = createContext<Ctx | null>(null);

export function I18nProvider({ children }: { children: ReactNode }) {
  const [locale, setLocaleState] = useState<Locale>("en");
  const wanted = useRef<Locale>("en");
  const show = useCallback((l: Locale) => {
    wanted.current = l;
    // Without a connection the words stay in the language that is already here.
    loadLocale(l).then(() => { if (wanted.current === l) setLocaleState(l); }).catch(() => undefined);
  }, []);

  useEffect(() => {
    // Read after hydration, because the server cannot know it.
    const saved = window.localStorage.getItem(STORAGE_KEY);
    if (known(saved)) show(saved);
  }, [show]);

  useEffect(() => {
    document.documentElement.lang = locale;
  }, [locale]);

  const setLocale = useCallback((l: Locale) => {
    show(l);
    try {
      window.localStorage.setItem(STORAGE_KEY, l);
    } catch {
      /* storage unavailable (private mode) */
    }
  }, [show]);

  const t = useCallback<TFunc>((key, vars) => translate(locale, key, vars), [locale]);
  const value = useMemo(() => ({ locale, setLocale, t }), [locale, setLocale, t]);
  return <I18nContext.Provider value={value}>{children}</I18nContext.Provider>;
}

export function useI18n(): Ctx {
  const ctx = useContext(I18nContext);
  if (!ctx) throw new Error("useI18n outside I18nProvider");
  return ctx;
}

/** Whether there are words for a key, for identifiers from the server that may or may not have some of their own. */
export const hasWords = (key: string): boolean => key in en;

/** Translates a key, or returns the server-provided text when the key has no translation (e.g. custom labels). */
export function tOr(t: TFunc, key: string, fallback: string): string {
  const s = t(key);
  return s === (key.split(".").pop() ?? key).replace(/_/g, " ") ? fallback : s;
}

/** Translates an API error into the user's language (falls back to the server's English message). */
export function errorText(t: TFunc, err: unknown): string {
  const e = err as { messageKey?: string; message?: string; code?: string; status?: number; correlationId?: string };
  // The number leads a developer to the cause at /errors, so it is shown only when the fault is ours.
  const ref = (e?.status ?? 0) >= 500 && e.correlationId ? ` ${t("errors.reference", { ref: e.correlationId.slice(0, 8) })}` : "";
  if (e?.messageKey) {
    const msg = t(e.messageKey);
    if (hasWords(e.messageKey)) return msg + ref;
  }
  // The rest is English for developers: a server message without words here, or a mistake in the app itself.
  return t(e?.status !== undefined && e.status < 500 ? "errors.http_error" : "errors.internal_error") + ref;
}
