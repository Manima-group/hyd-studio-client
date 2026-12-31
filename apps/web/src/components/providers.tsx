"use client";

import { useEffect, type ReactNode } from "react";

import { ToastProvider } from "@/components/toast";
import { I18nProvider } from "@/lib/i18n";
import { isFromApp, isOldPage, reloadOldPage, reportError } from "@/lib/report-error";

export function Providers({ children }: { children: ReactNode }) {
  useEffect(() => {
    if ("serviceWorker" in navigator && process.env.NODE_ENV === "production") {
      navigator.serviceWorker.register("/sw.js").catch(() => undefined);
    }
  }, []);
  useEffect(() => {
    const failed = (e: unknown) => { if (isOldPage(e) ? !reloadOldPage() : isFromApp(e)) reportError(e); };
    const onError = (e: ErrorEvent) => { if (e.error) failed(e.error); };
    const onRejection = (e: PromiseRejectionEvent) => failed(e.reason);
    window.addEventListener("error", onError);
    window.addEventListener("unhandledrejection", onRejection);
    return () => { window.removeEventListener("error", onError); window.removeEventListener("unhandledrejection", onRejection); };
  }, []);
  return (
    <I18nProvider>
      <ToastProvider>{children}</ToastProvider>
    </I18nProvider>
  );
}
