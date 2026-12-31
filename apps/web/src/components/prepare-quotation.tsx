"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { BillingFields, useBilling } from "@/components/billing";
import { Button, Modal, useAction } from "@/components/ui";
import { api } from "@/lib/api";
import { useI18n } from "@/lib/i18n";

function PrepareForm({ enquiryId }: { enquiryId: string }) {
  const { t } = useI18n();
  const router = useRouter();
  const { run, busy } = useAction();
  const billing = useBilling();
  return (
    <form className="grid gap-4" onSubmit={async (e) => {
      e.preventDefault();
      const v = await run(() => api.post<{ id: string; project_id: string }>(`/enquiries/${enquiryId}/quotation`, { billing: billing.body }), t("quotations.prepared"));
      if (v) router.push(`/projects/${v.project_id}?tab=quotations`);
    }}>
      <p className="muted">{t("billing.intro")}</p>
      <BillingFields state={billing} />
      <Button type="submit" busy={busy} disabled={!billing.ok}>{t("billing.create")}</Button>
    </form>
  );
}

/** Starts the quotation of a visited lead: asks for GST and the payments, fills in its measured rooms, and opens it. */
export function PrepareQuotation({ enquiryId, name, small }: { enquiryId: string; name?: string; small?: boolean }) {
  const { t } = useI18n();
  const [open, setOpen] = useState(false);
  return (
    <>
      <Button className={small ? "min-h-8 px-2.5 text-xs" : ""} aria-label={name ? `${t("quotations.prepare")}: ${name}` : undefined} onClick={() => setOpen(true)}>{t("quotations.prepare")}</Button>
      <Modal open={open} onClose={() => setOpen(false)} wide title={name ? `${t("quotations.prepare")}: ${name}` : t("quotations.prepare")}><PrepareForm enquiryId={enquiryId} /></Modal>
    </>
  );
}
