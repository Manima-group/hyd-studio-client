"use client";

import { TokenPasswordForm } from "@/components/token-password";
import { useI18n } from "@/lib/i18n";

export default function AcceptInvite() {
  const { t } = useI18n();
  return <TokenPasswordForm endpoint="/auth/accept-invite" title={t("auth.accept_invite")} />;
}
