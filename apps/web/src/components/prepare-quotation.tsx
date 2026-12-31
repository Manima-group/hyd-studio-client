"use client";

import { useRouter } from "next/navigation";

import { Button, useAction } from "@/components/ui";
import { api } from "@/lib/api";
import { useI18n } from "@/lib/i18n";

/** Starts the quotation of a visited lead, with its measured rooms filled in, and opens it. */
export function PrepareQuotation({ enquiryId, name, small }: { enquiryId: string; name?: string; small?: boolean }) {
  const { t } = useI18n();
  const router = useRouter();
  const { run, busy } = useAction();
  return (
    <Button busy={busy} className={small ? "min-h-8 px-2.5 text-xs" : ""} aria-label={name ? `${t("quotations.prepare")}: ${name}` : undefined} onClick={async () => {
      const v = await run(() => api.post<{ id: string; project_id: string }>(`/enquiries/${enquiryId}/quotation`), t("quotations.prepared"));
      if (v) router.push(`/projects/${v.project_id}?tab=quotations`);
    }}>{t("quotations.prepare")}</Button>
  );
}
