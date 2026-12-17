"use client";

import { TokenPasswordForm } from "@/components/token-password";
import { useI18n } from "@/lib/i18n";

export default function ResetPassword() {
  const { t } = useI18n();
  return <TokenPasswordForm endpoint="/auth/reset-password" title={t("auth.reset_password")} />;
}
