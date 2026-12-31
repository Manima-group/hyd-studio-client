"use client";

import { useState } from "react";

import { ActionButton, ACTIONS_ROW, clean, useForm } from "@/components/project/common";
import {
  Button, Check, Empty, ErrorNote, Line, Loading, Modal, PageHead, Panel, SelectField, Tabs, TextArea, TextField, useAction, useLoad,
} from "@/components/ui";
import { api, items, qs, type Page } from "@/lib/api";
import { fmtDate, fmtDateTime } from "@/lib/format";
import { clearUsersCache, useDebounced } from "@/lib/hooks";
import { LOCALES, useI18n } from "@/lib/i18n";

type User = {
  id: string; email: string; display_name: string; phone: string | null; trade: string | null; locale: string; is_active: boolean; roles: string[];
  mfa_enabled: boolean; invite_pending: boolean; last_login_at: string | null; locked_until: string | null; row_version: number;
};
type Role = { id: string; key: string; label: string; description: string | null; permissions: string[] };
type Perm = { key: string; description: string };
type Override = { id: string; permission: string; effect: string; project_id: string | null; reason: string | null; revoked_at: string | null; created_at: string };
type Support = { id: string; user_id: string; reason: string; starts_on: string; ends_on: string; revoked_at: string | null };

/** One-time onboarding or reset link. The admin shares it themselves; the app does not send it. */
function OneTimeLink({ path, token }: { path: string; token: string }) {
  const { t } = useI18n();
  const url = `${typeof window !== "undefined" ? window.location.origin : ""}${path}?token=${encodeURIComponent(token)}`;
  return (
    <div className="grid gap-2">
      <p className="notice">{t("people.link_once")}</p>
      <TextField label={t("people.one_time_link")} readOnly value={url} onFocus={(e) => e.target.select()} />
      <Button variant="secondary" onClick={() => void navigator.clipboard.writeText(url)}>{t("access.copy_link")}</Button>
    </div>
  );
}

function UserForm({ user, roles, onDone }: { user?: User; roles: Role[]; onDone: (token?: string) => void }) {
  const { t } = useI18n();
  const { run, busy, fieldErrors } = useAction();
  const [f, set] = useForm({ email: user?.email ?? "", display_name: user?.display_name ?? "", phone: user?.phone ?? "", trade: user?.trade ?? "",
    locale: user?.locale ?? "en", is_active: user?.is_active ?? true });
  const [sel, setSel] = useState<string[]>(user?.roles ?? []);
  return (
    <form className="grid gap-3 sm:grid-cols-2" onSubmit={async (e) => {
      e.preventDefault();
      if (user) {
        const ok1 = await run(() => api.patch(`/users/${user.id}`, { display_name: f.display_name, phone: f.phone || null, trade: f.trade || null, locale: f.locale, is_active: Boolean(f.is_active) }));
        const ok2 = ok1 && await run(() => api.put(`/users/${user.id}/roles`, { role_keys: sel }), t("common.saved"));
        if (ok2) onDone();
      } else {
        const r = await run(() => api.post<{ invite_token: string }>("/users", { ...clean({ email: f.email, display_name: f.display_name, phone: f.phone, trade: f.trade }),
          locale: f.locale, role_keys: sel }), t("people.invited"));
        if (r) onDone(r.invite_token);
      }
    }}>
      <TextField label={t("common.email")} type="email" required disabled={Boolean(user)} value={f.email as string} onChange={set("email")} error={fieldErrors.email} />
      <TextField label={t("account.name")} required value={f.display_name as string} onChange={set("display_name")} />
      <TextField label={t("common.phone")} type="tel" value={f.phone as string} onChange={set("phone")} />
      <TextField label={t("tasks.trade")} value={f.trade as string} onChange={set("trade")} />
      <SelectField label={t("common.language")} value={f.locale as string} onChange={set("locale")} options={LOCALES.map((l) => ({ value: l.code, label: l.label }))} />
      {user ? <Check label={t("common.active")} checked={Boolean(f.is_active)} onChange={set("is_active")} /> : <span />}
      <fieldset className="sm:col-span-2">
        <legend className="field-label">{t("people.roles")}</legend>
        <div className="grid gap-0.5 sm:grid-cols-3">
          {roles.map((r) => <Check key={r.key} label={tRole(t, r)} checked={sel.includes(r.key)} onChange={(e) => setSel(e.target.checked ? [...sel, r.key] : sel.filter((x) => x !== r.key))} />)}
        </div>
        <p className="muted">{t("people.multi_role_hint")}</p>
      </fieldset>
      <Button type="submit" busy={busy} className="sm:col-span-2">{user ? t("common.save") : t("people.invite")}</Button>
    </form>
  );
}

const tRole = (t: (k: string) => string, r: Role) => { const s = t(`role.${r.key}`); return s === r.key.replace(/_/g, " ") ? r.label : s; };

function Overrides({ user, perms }: { user: User; perms: Perm[] }) {
  const { t, locale } = useI18n();
  const { run, busy } = useAction();
  const list = useLoad((s) => api.get<Override[]>(`/users/${user.id}/overrides`, s), [user.id]);
  const eff = useLoad((s) => api.get<{ permissions: string[]; modules: string[] }>(`/users/${user.id}/effective-permissions`, s), [user.id]);
  const projects = useLoad((s) => api.get<Page<{ id: string; code: string; title: string }>>("/projects?limit=200", s).then(items), []);
  const [f, set, setF] = useForm({ permission: "", effect: "grant", project_id: "", reason: "" });
  return (
    <div className="grid gap-3">
      {!list.data ? <Loading /> : list.data.filter((o) => !o.revoked_at).length === 0 ? <Empty>{t("people.no_overrides")}</Empty> : list.data.filter((o) => !o.revoked_at).map((o) => (
        <Line key={o.id} title={<>{o.effect === "deny" ? <span className="tag-bad mr-1">{t("people.deny")}</span> : <span className="tag-ok mr-1">{t("people.grant")}</span>}{o.permission}</>}
          hint={`${o.project_id ? (projects.data ?? []).find((p) => p.id === o.project_id)?.code ?? o.project_id : t("people.all_projects")} · ${o.reason ?? ""} · ${fmtDateTime(o.created_at, locale)}`}
          right={<ActionButton path={`/users/${user.id}/overrides/${o.id}/revoke`} label={t("access.revoke")} variant="ghost" onDone={() => { list.reload(); eff.reload(); }} />} />
      ))}
      <form className="grid gap-2 sm:grid-cols-2" onSubmit={async (e) => {
        e.preventDefault();
        if (await run(() => api.post(`/users/${user.id}/overrides`, clean(f)), t("common.saved"))) { setF({ permission: "", effect: "grant", project_id: "", reason: "" }); list.reload(); eff.reload(); }
      }}>
        <SelectField label={t("people.permission")} required value={f.permission} onChange={set("permission")} placeholder={t("common.choose")}
          options={perms.map((p) => ({ value: p.key, label: `${p.key} · ${p.description}` }))} />
        <SelectField label={t("people.effect")} value={f.effect} onChange={set("effect")} options={[{ value: "grant", label: t("people.grant") }, { value: "deny", label: t("people.deny") }]} />
        <SelectField label={t("people.scope")} value={f.project_id} onChange={set("project_id")} placeholder={t("people.all_projects")}
          options={(projects.data ?? []).map((p) => ({ value: p.id, label: `${p.code} · ${p.title}` }))} />
        <TextField label={t("common.reason")} required value={f.reason} onChange={set("reason")} />
        <Button type="submit" busy={busy} className="sm:col-span-2">{t("people.add_override")}</Button>
      </form>
      {eff.data ? <details><summary className="muted cursor-pointer">{t("people.effective", { n: eff.data.permissions.length })}</summary>
        <p className="mt-1 text-xs break-words">{eff.data.permissions.join(", ")}</p></details> : null}
    </div>
  );
}

function Users({ roles, perms }: { roles: Role[]; perms: Perm[] }) {
  const { t, locale } = useI18n();
  const { run } = useAction();
  const [q, setQ] = useState("");
  const search = useDebounced(q);
  const list = useLoad((s) => api.get<Page<User>>(`/users${qs({ q: search, limit: 200 })}`, s), [search]);
  const [dialog, setDialog] = useState<{ kind: "new" | "edit" | "overrides" | "link"; user?: User; token?: string; path?: string } | null>(null);
  const done = (token?: string) => { clearUsersCache(); list.reload(); setDialog(token ? { kind: "link", token, path: "/accept-invite" } : null); };
  return (
    <Panel actions={<Button onClick={() => setDialog({ kind: "new" })}>{t("people.invite")}</Button>}>
      <TextField className="mb-3" label={t("common.search")} value={q} onChange={(e) => setQ(e.target.value)} />
      {list.error ? <ErrorNote error={list.error} /> : !list.data ? <Loading /> : list.data.items.length === 0 ? <Empty>{t("people.none")}</Empty> : list.data.items.map((u) => (
        <Line key={u.id} title={<>{u.display_name}{!u.is_active ? <span className="tag-gray ml-1">{t("common.inactive")}</span> : null}{u.invite_pending ? <span className="tag-warn ml-1">{t("people.invite_pending")}</span> : null}
          {u.locked_until ? <span className="tag-bad ml-1">{t("people.locked")}</span> : null}</>}
          hint={`${u.email} · ${u.roles.map((r) => tRole(t, roles.find((x) => x.key === r) ?? { key: r, label: r } as Role)).join(", ") || t("people.no_role")}${u.last_login_at ? ` · ${t("people.last_login")} ${fmtDateTime(u.last_login_at, locale)}` : ""}${u.mfa_enabled ? ` · MFA` : ""}`}
          right={<div className={ACTIONS_ROW}>
            <Button variant="ghost" className="min-h-8 px-2 text-xs" onClick={() => setDialog({ kind: "edit", user: u })}>{t("common.edit")}</Button>
            <Button variant="ghost" className="min-h-8 px-2 text-xs" onClick={() => setDialog({ kind: "overrides", user: u })}>{t("people.overrides")}</Button>
            <Button variant="ghost" className="min-h-8 px-2 text-xs" onClick={async () => {
              const r = await run(() => api.post<{ reset_token: string }>(`/users/${u.id}/reset-token`));
              if (r) setDialog({ kind: "link", token: r.reset_token, path: "/reset-password" });
            }}>{t("people.reset_link")}</Button>
            <ActionButton path={`/users/${u.id}/revoke-sessions`} label={t("people.sign_out")} variant="ghost" onDone={list.reload} />
          </div>} />
      ))}
      <Modal open={dialog !== null} onClose={() => setDialog(null)} wide title={dialog ? t(`people.dialog_${dialog.kind}`) : ""}>
        {dialog?.kind === "new" ? <UserForm roles={roles} onDone={done} /> : null}
        {dialog?.kind === "edit" && dialog.user ? <UserForm user={dialog.user} roles={roles} onDone={done} /> : null}
        {dialog?.kind === "overrides" && dialog.user ? <Overrides user={dialog.user} perms={perms} /> : null}
        {dialog?.kind === "link" && dialog.token && dialog.path ? <OneTimeLink path={dialog.path} token={dialog.token} /> : null}
      </Modal>
    </Panel>
  );
}

function Roles({ roles, perms, reload }: { roles: Role[]; perms: Perm[]; reload: () => void }) {
  const { t } = useI18n();
  const { run, busy } = useAction();
  const [editing, setEditing] = useState<Role | "new" | null>(null);
  const [f, setF] = useState({ key: "", label: "", description: "", permissions: [] as string[] });
  const open = (r: Role | "new") => {
    setF(r === "new" ? { key: "", label: "", description: "", permissions: [] } : { key: r.key, label: r.label, description: r.description ?? "", permissions: r.permissions });
    setEditing(r);
  };
  return (
    <Panel actions={<Button variant="secondary" onClick={() => open("new")}>{t("people.new_role")}</Button>}>
      {roles.map((r) => (
        <Line key={r.id} title={tRole(t, r)} hint={`${r.permissions.length} ${t("people.permissions")}${r.description ? ` · ${r.description}` : ""}`}
          right={r.key !== "owner" ? <Button variant="ghost" className="min-h-8 px-2 text-xs" onClick={() => open(r)}>{t("common.edit")}</Button> : <span className="tag-info">{t("people.all_permissions")}</span>} />
      ))}
      <Modal open={editing !== null} onClose={() => setEditing(null)} wide title={editing === "new" ? t("people.new_role") : t("people.edit_role")}>
        <form className="grid gap-3" onSubmit={async (e) => {
          e.preventDefault();
          const r = editing === "new" ? await run(() => api.post("/roles", { ...f, description: f.description || null }), t("common.saved"))
            : await run(() => api.patch(`/roles/${(editing as Role).id}`, { label: f.label, description: f.description || null, permissions: f.permissions }), t("common.saved"));
          if (r) { setEditing(null); reload(); }
        }}>
          <div className="grid gap-3 sm:grid-cols-2">
            <TextField label={t("people.role_key")} required disabled={editing !== "new"} pattern="[a-z][a-z0-9_]{1,38}" value={f.key} onChange={(e) => setF({ ...f, key: e.target.value })} />
            <TextField label={t("people.role_label")} required value={f.label} onChange={(e) => setF({ ...f, label: e.target.value })} />
          </div>
          <TextArea label={t("common.description")} rows={2} value={f.description} onChange={(e) => setF({ ...f, description: e.target.value })} />
          <div className="grid max-h-[45vh] gap-0.5 overflow-auto rounded-lg border border-line p-2 sm:grid-cols-2">
            {perms.map((p) => <Check key={p.key} label={<><b>{p.key}</b> <span className="muted">{p.description}</span></>} checked={f.permissions.includes(p.key)}
              onChange={(e) => setF({ ...f, permissions: e.target.checked ? [...f.permissions, p.key] : f.permissions.filter((x) => x !== p.key) })} />)}
          </div>
          <Button type="submit" busy={busy}>{t("common.save")}</Button>
        </form>
      </Modal>
    </Panel>
  );
}

function SupportAccess() {
  const { t, locale } = useI18n();
  const { run, busy } = useAction();
  const list = useLoad((s) => api.get<Support[]>("/support-access", s), []);
  const users = useLoad((s) => api.get<Page<User>>("/users?limit=200", s).then(items), []);
  const [f, set, setF] = useForm({ user_id: "", reason: "", starts_on: "", ends_on: "" });
  const name = (id: string) => (users.data ?? []).find((u) => u.id === id)?.display_name ?? id;
  return (
    <Panel>
      <p className="muted mb-2">{t("people.support_hint")}</p>
      {!list.data ? <Loading /> : list.data.length === 0 ? <Empty>{t("people.no_support")}</Empty> : list.data.map((s) => (
        <Line key={s.id} title={name(s.user_id)} hint={`${fmtDate(s.starts_on, locale)} – ${fmtDate(s.ends_on, locale)} · ${s.reason}`}
          right={s.revoked_at ? <span className="tag-gray">{t("status.revoked")}</span> : <ActionButton path={`/support-access/${s.id}/revoke`} label={t("access.revoke")} variant="danger" onDone={list.reload} />} />
      ))}
      <form className="mt-3 grid gap-2 sm:grid-cols-2" onSubmit={async (e) => {
        e.preventDefault();
        if (await run(() => api.post("/support-access", f), t("common.saved"))) { setF({ user_id: "", reason: "", starts_on: "", ends_on: "" }); list.reload(); }
      }}>
        <SelectField label={t("people.user")} required value={f.user_id} onChange={set("user_id")} placeholder={t("common.choose")} options={(users.data ?? []).map((u) => ({ value: u.id, label: u.display_name }))} />
        <TextField label={t("common.reason")} required minLength={5} value={f.reason} onChange={set("reason")} />
        <TextField label={t("quality.start")} type="date" required value={f.starts_on} onChange={set("starts_on")} />
        <TextField label={t("quality.end")} type="date" required value={f.ends_on} onChange={set("ends_on")} />
        <Button type="submit" busy={busy} className="sm:col-span-2">{t("people.grant_support")}</Button>
      </form>
    </Panel>
  );
}

export default function People() {
  const { t } = useI18n();
  const [tab, setTab] = useState("users");
  const roles = useLoad((s) => api.get<Role[]>("/roles", s), []);
  const perms = useLoad((s) => api.get<Perm[]>("/permissions", s), []);
  return (
    <>
      <PageHead title={t("nav.people")} subtitle={t("people.subtitle")} />
      <Tabs tabs={["users", "roles", "support"].map((x) => ({ id: x, label: t(`people.tab_${x}`) }))} active={tab} onChange={setTab} />
      {roles.error ? <ErrorNote error={roles.error} /> : !roles.data || !perms.data ? <Loading /> : <>
        {tab === "users" ? <Users roles={roles.data} perms={perms.data} /> : null}
        {tab === "roles" ? <Roles roles={roles.data} perms={perms.data} reload={roles.reload} /> : null}
        {tab === "support" ? <SupportAccess /> : null}
      </>}
    </>
  );
}
