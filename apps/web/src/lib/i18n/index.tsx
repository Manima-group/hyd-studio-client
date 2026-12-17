"use client";

import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";

import { en, type MessageKey } from "./en";
import { hi } from "./hi";
import { te } from "./te";

export type Locale = "en" | "te" | "hi";
export const LOCALES: { code: Locale; label: string }[] = [
  { code: "en", label: "English" },
  { code: "te", label: "తెలుగు" },
  { code: "hi", label: "हिन्दी" },
];
const DICTS: Record<Locale, Record<MessageKey, string>> = { en, te, hi };
const STORAGE_KEY = "hyd.locale";

export type TFunc = (key: MessageKey | string, vars?: Record<string, string | number | null | undefined>) => string;

export function translate(locale: Locale, key: string, vars?: Record<string, string | number | null | undefined>): string {
  const dict = DICTS[locale] as Record<string, string>;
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

  useEffect(() => {
    const saved = (typeof window !== "undefined" && window.localStorage.getItem(STORAGE_KEY)) as Locale | null;
    // eslint-disable-next-line react-hooks/set-state-in-effect -- locale is read from localStorage after hydration to avoid a server/client mismatch
    if (saved && saved in DICTS) setLocaleState(saved);
  }, []);

  useEffect(() => {
    document.documentElement.lang = locale;
  }, [locale]);

  const setLocale = useCallback((l: Locale) => {
    setLocaleState(l);
    try {
      window.localStorage.setItem(STORAGE_KEY, l);
    } catch {
      /* storage unavailable (private mode) */
    }
  }, []);

  const t = useCallback<TFunc>((key, vars) => translate(locale, key, vars), [locale]);
  const value = useMemo(() => ({ locale, setLocale, t }), [locale, setLocale, t]);
  return <I18nContext.Provider value={value}>{children}</I18nContext.Provider>;
}

export function useI18n(): Ctx {
  const ctx = useContext(I18nContext);
  if (!ctx) throw new Error("useI18n outside I18nProvider");
  return ctx;
}

/** Translates a key, or returns the server-provided text when the key has no translation (e.g. custom labels). */
export function tOr(t: TFunc, key: string, fallback: string): string {
  const s = t(key);
  return s === (key.split(".").pop() ?? key).replace(/_/g, " ") ? fallback : s;
}

/** Translates an API error into the user's language (falls back to the server's English message). */
export function errorText(t: TFunc, err: unknown): string {
  const e = err as { messageKey?: string; message?: string; code?: string };
  if (e?.messageKey) {
    const msg = t(e.messageKey);
    const generic = e.messageKey.split(".").pop()?.replace(/_/g, " ");
    if (msg !== generic) return msg;
  }
  return e?.message || t("errors.internal_error");
}
