"use client";

import { useSearchParams } from "next/navigation";
import { Suspense, useState, type FormEvent } from "react";

import { AuthCard } from "@/components/auth-card";
import { inTheirMenu } from "@/components/shell";
import { Button, TextField, useAction } from "@/components/ui";
import { api, setCsrf } from "@/lib/api";
import { useI18n } from "@/lib/i18n";

function LoginForm() {
  const { t } = useI18n();
  const params = useSearchParams();
  const [step, setStep] = useState<"password" | "mfa">(params.get("mfa") ? "mfa" : "password");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const { run, busy } = useAction();
  const next = params.get("next");
  const target = next && next.startsWith("/") && !next.startsWith("//") ? next : "/";

  /** The page they came for, or their own dashboard when somebody else used this device before and the page is not theirs. */
  const enter = async () => {
    const me = target === "/" ? null : await api.get<{ modules: string[] }>("/me").catch(() => null);
    const page = me && inTheirMenu(me.modules, target) ? target : "/";
    window.location.assign(page);
  };

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (step === "password") {
      const r = await run(() => api.post<{ mfa_required: boolean; csrf_token: string; must_change_password: boolean }>(
        "/auth/login", { email, password }));
      if (!r) return;
      setCsrf(r.csrf_token);
      if (r.mfa_required) setStep("mfa");
      // eslint-disable-next-line @next/next/no-location-assign-relative-destination -- a full load, so nothing of the person before stays
      else if (r.must_change_password) window.location.assign("/account?change=1");
      else await enter();
    } else {
      const me = await run(() => api.get<{ csrf_token: string }>("/me"));
      if (me) setCsrf(me.csrf_token);
      const ok = await run(() => api.post("/auth/mfa/verify", { code }));
      if (ok) await enter();
    }
  };

  return (
    <AuthCard title={t("auth.sign_in")} subtitle={t("auth.sign_in_hint")}>
      {params.get("ended") ? <p role="status" className="notice mb-3">{t("auth.ended")}</p> : null}
      <form onSubmit={submit} className="grid gap-3">
        {step === "password" ? (
          <>
            <TextField label={t("auth.email")} type="email" autoComplete="username" required value={email}
              onChange={(e) => setEmail(e.target.value)} />
            <TextField label={t("auth.password")} type="password" autoComplete="current-password" required value={password}
              onChange={(e) => setPassword(e.target.value)} />
          </>
        ) : (
          <TextField label={t("auth.mfa_code")} inputMode="numeric" autoComplete="one-time-code" required value={code}
            onChange={(e) => setCode(e.target.value.replace(/\D/g, ""))} hint={t("auth.mfa_hint")} />
        )}
        <Button type="submit" busy={busy}>{step === "password" ? t("auth.sign_in") : t("auth.verify")}</Button>
        <p className="muted">{t("auth.forgot_hint")}</p>
      </form>
    </AuthCard>
  );
}

export default function LoginPage() {
  return <Suspense><LoginForm /></Suspense>;
}
