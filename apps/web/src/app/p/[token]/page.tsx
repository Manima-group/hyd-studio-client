"use client";

import { useParams, useRouter } from "next/navigation";
import { useEffect, useState, type FormEvent } from "react";

import { AuthCard } from "@/components/auth-card";
import { Button, TextField } from "@/components/ui";
import { ApiError, api, setCsrf } from "@/lib/api";
import { errorText, useI18n } from "@/lib/i18n";

/**
 * Client entry. The link token alone reveals nothing: no project, client, amount or photo is requested until the
 * code is verified. After verification the token is removed from the address bar and history.
 */
export default function PortalEntry() {
  const { token } = useParams<{ token: string }>();
  const router = useRouter();
  const { t } = useI18n();
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [org, setOrg] = useState<{ display_name: string | null; has_logo: boolean } | null>(null);

  useEffect(() => {
    api.get<{ display_name: string | null; has_logo: boolean }>("/public/branding").then(setOrg).catch(() => setOrg(null));
  }, []);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const r = await api.post<{ csrf_token: string }>("/portal/verify", { token, code: code.trim().toUpperCase() });
      setCsrf(r.csrf_token, "portal");
      window.history.replaceState(null, "", "/p");
      router.replace("/p");
    } catch (err) {
      setError(err instanceof ApiError && err.status === 429 ? t("portal.too_many") : errorText(t, err));
      setBusy(false);
    }
  };

  return (
    <AuthCard title={t("portal.welcome")} subtitle={org?.display_name ? t("portal.from_org", { org: org.display_name }) : t("portal.enter_code_hint")}>
      {org?.has_logo ? /* eslint-disable-next-line @next/next/no-img-element */ <img src="/api/v1/public/logo" alt="" className="mx-auto mb-3 max-h-14" /> : null}
      <form onSubmit={submit} className="grid gap-3">
        <TextField label={t("portal.access_code")} required autoComplete="one-time-code" autoCapitalize="characters" spellCheck={false}
          value={code} onChange={(e) => setCode(e.target.value)} className="font-mono" error={error ?? undefined} hint={t("portal.code_hint")} />
        <Button type="submit" busy={busy}>{t("portal.open")}</Button>
      </form>
      <p className="muted mt-3">{t("portal.private_note")}</p>
    </AuthCard>
  );
}
