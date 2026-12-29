"use client";

import { useRouter } from "next/navigation";

import { Button, useAction } from "@/components/ui";
import { api } from "@/lib/api";
import { useI18n } from "@/lib/i18n";

/** Starts the quotation of a visited lead, with its measured rooms filled in, and opens it. */
export function PrepareQuotation({ enquiryId, name }: { enquiryId: string; name?: string }) {
  const { t } = useI18n();
  const router = useRouter();
  const { run, busy } = useAction();
  return (
    <Button busy={busy} aria-label={name ? `${t("quotations.prepare")}: ${name}` : undefined} onClick={async () => {
      const v = await run(() => api.post<{ id: string; project_id: string }>(`/enquiries/${enquiryId}/quotation`), t("quotations.prepared"));
      if (v) router.push(`/projects/${v.project_id}?tab=quotations`);
    }}>{t("quotations.prepare")}</Button>
  );
}
