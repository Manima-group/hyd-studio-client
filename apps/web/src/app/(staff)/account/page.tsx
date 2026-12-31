"use client";

import { useState } from "react";

import { ActionButton } from "@/components/project/common";
import { Button, ErrorNote, Line, Loading, Modal, PageHead, Panel, SelectField, TextField, useAction, useLoad } from "@/components/ui";
import { api } from "@/lib/api";
import { fmtDateTime } from "@/lib/format";
import { LOCALES, useI18n, type Locale } from "@/lib/i18n";
import { useSession } from "@/lib/session";

type S = { id: string; created_at: string; last_seen_at: string | null; user_agent: string | null; current: boolean };

function MfaOn() {
  const { t } = useI18n();
  const { me, refresh } = useSession();
  const { run, busy, fieldErrors } = useAction();
  const [open, setOpen] = useState(false);
  const [f, setF] = useState({ current_password: "", code: "" });
  const close = () => { setOpen(false); setF({ current_password: "", code: "" }); };
  return (
    <div className="grid justify-items-start gap-2">
      <p className="tag-ok">{t("account.mfa_on")}</p>
      {me?.mfa_required ? <p className="muted">{t("account.mfa_must_stay_on")}</p>
        : <Button variant="secondary" onClick={() => setOpen(true)}>{t("account.mfa_turn_off")}</Button>}
      <Modal open={open} onClose={close} title={t("account.mfa_turn_off")}>
        <form className="grid gap-3" onSubmit={async (e) => {
          e.preventDefault();
          if (await run(() => api.post("/auth/mfa/disable", f), t("account.mfa_disabled"))) { close(); await refresh(); }
        }}>
          <p className="muted">{t("account.mfa_off_hint")}</p>
          <TextField label={t("account.current_password")} type="password" autoComplete="current-password" required value={f.current_password}
            onChange={(e) => setF({ ...f, current_password: e.target.value })} error={fieldErrors.current_password} />
          <TextField label={t("auth.mfa_code")} inputMode="numeric" autoComplete="one-time-code" required minLength={6} maxLength={6} value={f.code}
            onChange={(e) => setF({ ...f, code: e.target.value.replace(/\D/g, "") })} error={fieldErrors.code} />
          <Button type="submit" variant="danger" busy={busy}>{t("account.mfa_turn_off")}</Button>
        </form>
      </Modal>
    </div>
  );
}

function Mfa() {
  const { t } = useI18n();
  const { me, refresh } = useSession();
  const { run, busy } = useAction();
  const [setup, setSetup] = useState<{ secret: string; otpauth_uri: string } | null>(null);
  const [code, setCode] = useState("");
  if (me?.mfa_enabled) return <MfaOn />;
  return (
    <div className="grid gap-2">
      <p className="muted">{t("account.mfa_hint")}</p>
      {!setup ? <Button busy={busy} onClick={async () => { const r = await run(() => api.post<{ secret: string; otpauth_uri: string }>("/auth/mfa/setup")); if (r) setSetup(r); }}>{t("account.mfa_setup")}</Button> : (
        <form className="grid gap-2" onSubmit={async (e) => {
          e.preventDefault();
          if (await run(() => api.post("/auth/mfa/enable", { code }), t("account.mfa_enabled"))) { setSetup(null); await refresh(); }
        }}>
          <p className="text-[13px]">{t("account.mfa_secret")}: <code className="font-mono break-all">{setup.secret}</code></p>
          <a className="text-xs underline" href={setup.otpauth_uri}>{t("account.mfa_open_app")}</a>
          <TextField label={t("auth.mfa_code")} inputMode="numeric" autoComplete="one-time-code" required value={code} onChange={(e) => setCode(e.target.value)} />
          <Button type="submit" busy={busy}>{t("account.mfa_confirm")}</Button>
        </form>
      )}
    </div>
  );
}

export default function Account() {
  const { t, locale, setLocale } = useI18n();
  const { me, refresh, signOut } = useSession();
  const { run, busy } = useAction();
  const sessions = useLoad((s) => api.get<S[]>("/me/sessions", s), []);
  const [name, setName] = useState(me?.display_name ?? "");
  const [phone, setPhone] = useState("");
  const [lang, setLang] = useState<Locale>(me?.locale ?? locale);
  const [pw, setPw] = useState({ current_password: "", new_password: "", confirm: "" });
  if (!me) return <Loading />;
  return (
    <>
      <PageHead title={t("account.title")} subtitle={me.email} />
      <div className="grid gap-4 lg:grid-cols-2">
        <Panel title={t("account.profile")}>
          <form className="grid gap-3" onSubmit={async (e) => {
            e.preventDefault();
            if (await run(() => api.patch("/me", { display_name: name, phone: phone || null, locale: lang }), t("saved.profile"))) { setLocale(lang); await refresh(); }
          }}>
            <TextField label={t("account.name")} required value={name} onChange={(e) => setName(e.target.value)} />
            <TextField label={t("common.phone")} type="tel" value={phone} onChange={(e) => setPhone(e.target.value)} />
            <SelectField label={t("common.language")} value={lang} onChange={(e) => setLang(e.target.value as Locale)} options={LOCALES.map((l) => ({ value: l.code, label: l.label }))} />
            <p className="muted">{t("account.roles")}: {me.roles.map((r) => t(`role.${r}`)).join(", ")}</p>
            <Button type="submit" busy={busy}>{t("common.save")}</Button>
          </form>
        </Panel>
        <Panel title={t("account.password")}>
          <form className="grid gap-3" onSubmit={async (e) => {
            e.preventDefault();
            if (pw.new_password !== pw.confirm) return;
            if (await run(() => api.post("/auth/password", { current_password: pw.current_password, new_password: pw.new_password }), t("auth.password_set"))) {
              setPw({ current_password: "", new_password: "", confirm: "" }); await refresh();
            }
          }}>
            <TextField label={t("account.current_password")} type="password" autoComplete="current-password" required value={pw.current_password} onChange={(e) => setPw({ ...pw, current_password: e.target.value })} />
            <TextField label={t("auth.new_password")} type="password" autoComplete="new-password" required minLength={12} value={pw.new_password} onChange={(e) => setPw({ ...pw, new_password: e.target.value })} hint={t("auth.password_rules")} />
            <TextField label={t("auth.confirm_password")} type="password" autoComplete="new-password" required value={pw.confirm} onChange={(e) => setPw({ ...pw, confirm: e.target.value })}
              error={pw.confirm && pw.confirm !== pw.new_password ? t("auth.passwords_differ") : undefined} />
            <Button type="submit" busy={busy}>{t("account.change_password")}</Button>
          </form>
        </Panel>
        <Panel title={t("account.mfa")}><Mfa /></Panel>
        <Panel title={t("account.sessions")} actions={<ActionButton path="/auth/logout-all" label={t("account.sign_out_everywhere")} variant="danger" onDone={() => void signOut()} />}>
          {sessions.error ? <ErrorNote error={sessions.error} /> : !sessions.data ? <Loading /> : sessions.data.map((s) => (
            <Line key={s.id} title={s.user_agent ?? t("account.unknown_device")} hint={`${t("account.since")} ${fmtDateTime(s.created_at, locale)} · ${t("account.last_seen")} ${fmtDateTime(s.last_seen_at, locale)}`}
              right={s.current ? <span className="tag-ok">{t("account.this_device")}</span> : <ActionButton path={`/me/sessions/${s.id}/revoke`} label={t("account.revoke")} variant="ghost" onDone={sessions.reload} />} />
          ))}
        </Panel>
      </div>
    </>
  );
}
