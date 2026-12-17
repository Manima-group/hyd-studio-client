"use client";

import { useEffect, useState, type FormEvent } from "react";

import { AuthCard } from "@/components/auth-card";
import { Button, TextField, useAction } from "@/components/ui";
import { api } from "@/lib/api";
import { useI18n } from "@/lib/i18n";

/** Shared by invitation acceptance and password reset. The one-time token is removed from the address bar. */
export function TokenPasswordForm({ endpoint, title }: { endpoint: string; title: string }) {
  const { t } = useI18n();
  const [token, setToken] = useState("");
  const [pw, setPw] = useState("");
  const [pw2, setPw2] = useState("");
  const [done, setDone] = useState(false);
  const { run, busy, fieldErrors } = useAction();

  useEffect(() => {
    const url = new URL(window.location.href);
    const tok = url.searchParams.get("token");
    if (tok) {
      // eslint-disable-next-line react-hooks/set-state-in-effect -- reads the one-time token from the URL after hydration, then strips it
      setToken(tok);
      url.searchParams.delete("token");
      window.history.replaceState(null, "", url.pathname);
    }
  }, []);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (pw !== pw2) return;
    const ok = await run(() => api.post(endpoint, { token, new_password: pw }), t("auth.password_set"));
    if (ok) setDone(true);
  };

  return (
    <AuthCard title={title} subtitle={t("auth.password_rules")}>
      {done ? (
        <a className="btn-primary w-full" href="/login">{t("auth.sign_in")}</a>
      ) : !token ? (
        <p className="notice">{t("auth.link_invalid")}</p>
      ) : (
        <form onSubmit={submit} className="grid gap-3">
          <TextField label={t("auth.new_password")} type="password" autoComplete="new-password" required minLength={12}
            value={pw} onChange={(e) => setPw(e.target.value)} error={fieldErrors.new_password} />
          <TextField label={t("auth.repeat_password")} type="password" autoComplete="new-password" required value={pw2}
            onChange={(e) => setPw2(e.target.value)} error={pw2 && pw !== pw2 ? t("auth.passwords_differ") : undefined} />
          <Button type="submit" busy={busy} disabled={!pw || pw !== pw2}>{t("common.save")}</Button>
        </form>
      )}
    </AuthCard>
  );
}
