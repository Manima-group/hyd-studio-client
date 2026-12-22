"use client";

import { useState } from "react";

import { ActionButton, ACTIONS_ROW, MediaThumbs, type Media, type TabProps } from "@/components/project/common";
import { useToast } from "@/components/toast";
import {
  Button, Check, Empty, ErrorNote, Line, Loading, Modal, Panel, StatusTag, TextField, useAction, useLoad,
} from "@/components/ui";
import { api } from "@/lib/api";
import { fmtDateTime } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import { useSession } from "@/lib/session";

type Grant = {
  id: string; label: string; status: string; effective_status: string; expires_at: string; last_used_at: string | null; failed_attempts: number;
  locked_until: string | null; rotated_at: string | null; revoked_reason: string | null; session_minutes: number; created_at: string;
};
type Secret = Grant & { access_url?: string; code: string };
type Feedback = { id: string; message: string; media_ids: string[]; status: string; response: string | null; created_at: string };
type Decision = { id: string; kind: string; title: string; status: string; due_date: string | null; response_note: string | null; responded_at: string | null };

/** Shown once after creating or rotating access. Sharing opens WhatsApp with the text; nothing is sent by the app. */
function SecretCard({ secret, phone, onClose }: { secret: Secret; phone: string | null; onClose: () => void }) {
  const { t } = useI18n();
  const toast = useToast();
  const { run } = useAction();
  const [to, setTo] = useState(phone ?? "");
  const linkText = secret.access_url ? t("access.share_link_text", { url: secret.access_url }) : null;
  const codeText = t("access.share_code_text", { code: secret.code });
  const share = async (text: string, purpose: string, channel: "whatsapp_manual" | "copy_text") => {
    if (channel === "copy_text") {
      await navigator.clipboard.writeText(text);
      toast.success(t("access.copied"));
    }
    const r = await run(() => api.post<{ url: string }>("/share", { purpose, text, phone: to || null, channel }));
    if (r && channel === "whatsapp_manual") window.open(r.url, "_blank", "noopener");
  };
  return (
    <div className="grid gap-3">
      <p className="notice">{t("access.show_once")}</p>
      {secret.access_url ? <TextField label={t("access.link")} readOnly value={secret.access_url} onFocus={(e) => e.target.select()} /> : <p className="muted">{t("access.link_unchanged")}</p>}
      <TextField label={t("access.code")} readOnly value={secret.code} className="font-mono" onFocus={(e) => e.target.select()} />
      <TextField label={t("access.client_phone")} type="tel" value={to} onChange={(e) => setTo(e.target.value)} hint={t("access.separate_messages")} />
      <div className={ACTIONS_ROW}>
        {linkText ? <>
          <Button onClick={() => void share(linkText, "client_access_link", "whatsapp_manual")}>{t("access.whatsapp_link")}</Button>
          <Button variant="secondary" onClick={() => void share(linkText, "client_access_link", "copy_text")}>{t("access.copy_link")}</Button>
        </> : null}
        <Button onClick={() => void share(codeText, "client_access_code", "whatsapp_manual")}>{t("access.whatsapp_code")}</Button>
        <Button variant="secondary" onClick={() => void share(codeText, "client_access_code", "copy_text")}>{t("access.copy_code")}</Button>
      </div>
      <p className="muted">{t("access.delivery_not_tracked")}</p>
      <Button variant="ghost" onClick={onClose}>{t("access.done")}</Button>
    </div>
  );
}

function ClientInbox({ project }: TabProps) {
  const { t, locale } = useI18n();
  const feedback = useLoad((s) => api.get<Feedback[]>(`/projects/${project.id}/client-feedback`, s), [project.id]);
  const uploads = useLoad((s) => api.get<Media[]>(`/projects/${project.id}/client-uploads`, s), [project.id]);
  const decisions = useLoad((s) => api.get<Decision[]>(`/projects/${project.id}/decision-requests`, s), [project.id]);
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <Panel title={t("access.feedback")}>
        {feedback.error ? <ErrorNote error={feedback.error} /> : !feedback.data ? <Loading /> : feedback.data.length === 0 ? <Empty>{t("access.no_feedback")}</Empty> :
          feedback.data.map((f) => (
            <Line key={f.id} item={f.id} title={fmtDateTime(f.created_at, locale)}
              hint={<>{f.message}<MediaThumbs ids={f.media_ids} />{f.response ? <span className="block italic">{t("access.our_reply")}: {f.response}</span> : null}</>}
              right={<div className={ACTIONS_ROW}><StatusTag status={f.status} />
                {f.status !== "closed" ? <>
                  <ActionButton path={`/client-feedback/${f.id}/respond`} reasonKey="response" reason={t("access.reply")} label={t("access.reply")} onDone={feedback.reload} />
                  <ActionButton path={`/client-feedback/${f.id}/respond`} body={{ close: true }} reasonKey="response" reason={t("access.reply")} label={t("access.reply_close")} variant="ghost" onDone={feedback.reload} />
                </> : null}</div>} />
          ))}
      </Panel>
      <div className="grid content-start gap-4">
        <Panel title={t("access.decisions")}>
          {decisions.error ? <ErrorNote error={decisions.error} /> : !decisions.data ? <Loading /> : decisions.data.length === 0 ? <Empty>{t("access.no_decisions")}</Empty> :
            decisions.data.map((d) => <Line key={d.id} item={d.id} title={d.title} hint={[t(`decision_kind.${d.kind}`), d.response_note].filter(Boolean).join(" · ")} right={<StatusTag status={d.status} />} />)}
        </Panel>
        <Panel title={t("access.client_uploads")}>
          {uploads.error ? <ErrorNote error={uploads.error} /> : !uploads.data ? <Loading /> : uploads.data.length === 0 ? <Empty>{t("access.no_uploads")}</Empty> :
            uploads.data.map((m) => <Line key={m.id} item={m.id} title={<a className="underline" href={m.url} target="_blank" rel="noreferrer">{m.original_name ?? m.id}</a>}
              hint={[m.caption, fmtDateTime(m.created_at, locale)].filter(Boolean).join(" · ")} />)}
        </Panel>
      </div>
    </div>
  );
}

export function AccessTab({ project, reload }: TabProps) {
  const { t, locale } = useI18n();
  const { can } = useSession();
  const { run, busy } = useAction();
  const list = useLoad((s) => api.get<Grant[]>(`/projects/${project.id}/access-grants`, s), [project.id]);
  const client = useLoad((s) => api.get<{ phone: string | null }>(`/clients/${project.client_id}`, s).catch(() => ({ phone: null })), [project.client_id]);
  const [secret, setSecret] = useState<Secret | null>(null);
  const [creating, setCreating] = useState(false);
  const [label, setLabel] = useState(t("access.default_label"));
  const [days, setDays] = useState("90");
  const [rotate, setRotate] = useState<Grant | null>(null);
  const [rotateLink, setRotateLink] = useState(false);
  const manage = can("client_access.manage", project.id);
  return (
    <div className="grid gap-4">
      <Panel title={t("access.title")} actions={manage ? <Button onClick={() => setCreating(true)}>{t("access.new")}</Button> : null}>
        <p className="muted mb-2">{t("access.explainer")}</p>
        {list.error ? <ErrorNote error={list.error} /> : !list.data ? <Loading /> : list.data.length === 0 ? <Empty>{t("access.none")}</Empty> :
          list.data.map((g) => (
            <Line key={g.id} title={g.label}
              hint={<>{t("access.expires")}: {fmtDateTime(g.expires_at, locale)}{g.last_used_at ? ` · ${t("access.last_used")}: ${fmtDateTime(g.last_used_at, locale)}` : ""}
                {g.failed_attempts ? ` · ${t("access.failed", { n: g.failed_attempts })}` : ""}{g.revoked_reason ? <span className="block">{g.revoked_reason}</span> : null}</>}
              right={<div className={ACTIONS_ROW}>
                <StatusTag status={g.effective_status} />
                {manage && g.status === "active" ? <>
                  <Button variant="secondary" className="min-h-8 px-2.5 text-xs" onClick={() => { setRotate(g); setRotateLink(false); }}>{t("access.rotate")}</Button>
                  {g.effective_status === "locked" ? <ActionButton path={`/access-grants/${g.id}/unlock`} label={t("access.unlock")} onDone={list.reload} /> : null}
                  <ActionButton path={`/access-grants/${g.id}/extend`} body={{ valid_days: 30 }} label={t("access.extend_30")} variant="ghost" onDone={list.reload} />
                  <ActionButton path={`/access-grants/${g.id}/revoke`} label={t("access.revoke")} reason={t("common.reason")} variant="danger" onDone={list.reload} />
                </> : null}
              </div>} />
          ))}
      </Panel>
      <ClientInbox project={project} reload={reload} />

      <Modal open={creating} onClose={() => setCreating(false)} title={t("access.new")}>
        <form className="grid gap-3" onSubmit={async (e) => {
          e.preventDefault();
          const r = await run(() => api.post<Secret>(`/projects/${project.id}/access-grants`, { label, valid_days: Number(days) }));
          if (r) { setCreating(false); setSecret(r); list.reload(); }
        }}>
          <TextField label={t("access.label")} required value={label} onChange={(e) => setLabel(e.target.value)} hint={t("access.label_hint")} />
          <TextField label={t("access.valid_days")} type="number" min="1" max="730" required value={days} onChange={(e) => setDays(e.target.value)} />
          <Button type="submit" busy={busy}>{t("access.create")}</Button>
        </form>
      </Modal>
      <Modal open={rotate !== null} onClose={() => setRotate(null)} title={t("access.rotate")}>
        {rotate ? <form className="grid gap-3" onSubmit={async (e) => {
          e.preventDefault();
          const r = await run(() => api.post<Secret>(`/access-grants/${rotate.id}/rotate`, { rotate_link: rotateLink }));
          if (r) { setRotate(null); setSecret(r); list.reload(); }
        }}>
          <p className="muted">{t("access.rotate_hint")}</p>
          <Check label={t("access.rotate_link_too")} checked={rotateLink} onChange={(e) => setRotateLink(e.target.checked)} />
          <p className="notice">{t("access.rotate_effect")}</p>
          <Button type="submit" busy={busy}>{t("access.rotate")}</Button>
        </form> : null}
      </Modal>
      <Modal open={secret !== null} onClose={() => setSecret(null)} title={t("access.share_title")}>
        {secret ? <SecretCard secret={secret} phone={client.data?.phone ?? null} onClose={() => setSecret(null)} /> : null}
      </Modal>
    </div>
  );
}
