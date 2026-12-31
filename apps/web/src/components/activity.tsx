"use client";

import { useI18n, type TFunc } from "@/lib/i18n";

/** An entry of the audit trail in words: `payment.verified` becomes "Payment verified". */
export function activityText(t: TFunc, action: string): string {
  const cut = action.indexOf(".");
  const verb = action.slice(cut + 1);
  const said = t(`audit_did.${verb}`);
  const did = said === `audit_did.${verb}` ? t(`status.${verb}`) : said; // some steps are named after the status they lead to
  return t("audit.sentence", { what: t(`audit_what.${action.slice(0, cut)}`), did });
}

export function ActivityText({ action }: { action: string }) {
  const { t } = useI18n();
  return <>{activityText(t, action)}</>;
}
