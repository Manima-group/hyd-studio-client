"use client";

import { useEffect } from "react";

import { Button } from "@/components/ui";
import { useI18n } from "@/lib/i18n";
import { isOldPage, reloadOldPage, reportError } from "@/lib/report-error";

/** Shown in place of a page that failed. The menu around it keeps working. */
export function Problem({ error, retry }: { error: Error; retry: () => void }) {
  const { t } = useI18n();
  useEffect(() => {
    if (!isOldPage(error) || !reloadOldPage()) reportError(error);
  }, [error]);
  return (
    <div role="alert" className="panel mx-auto my-8 grid max-w-md justify-items-center gap-3 text-center">
      <h1 className="text-lg font-bold">{t("errors.page_title")}</h1>
      <p className="muted">{t("errors.page_text")}</p>
      <Button onClick={retry}>{t("common.retry")}</Button>
    </div>
  );
}
