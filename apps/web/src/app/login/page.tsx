"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState, type FormEvent } from "react";

import { AuthCard } from "@/components/auth-card";
import { Button, TextField, useAction } from "@/components/ui";
import { api, setCsrf } from "@/lib/api";
import { useI18n } from "@/lib/i18n";

function LoginForm() {
  const { t } = useI18n();
  const router = useRouter();
  const params = useSearchParams();
  const [step, setStep] = useState<"password" | "mfa">(params.get("mfa") ? "mfa" : "password");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const { run, busy } = useAction();
  const next = params.get("next");
  const target = next && next.startsWith("/") && !next.startsWith("//") ? next : "/";

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (step === "password") {
      const r = await run(() => api.post<{ mfa_required: boolean; csrf_token: string; must_change_password: boolean }>(
        "/auth/login", { email, password }));
      if (!r) return;
      setCsrf(r.csrf_token);
      if (r.mfa_required) setStep("mfa");
      else window.location.assign(r.must_change_password ? "/account?change=1" : target);
    } else {
      const me = await run(() => api.get<{ csrf_token: string }>("/me"));
      if (me) setCsrf(me.csrf_token);
      const ok = await run(() => api.post("/auth/mfa/verify", { code }));
      if (ok) router.replace(target);
    }
  };

  return (
    <AuthCard title={t("auth.sign_in")} subtitle={t("auth.sign_in_hint")}>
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
