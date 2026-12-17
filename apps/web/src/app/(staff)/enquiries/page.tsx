"use client";

import { Phone } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";

import {
  Button, Empty, ErrorNote, Line, Loading, Modal, PageHead, Panel, SelectField, StatusTag, TextArea, TextField, useAction, useLoad,
} from "@/components/ui";
import { api, items, qs, type Page } from "@/lib/api";
import { fmtDateTime, inr } from "@/lib/format";
import { useUsers } from "@/lib/hooks";
import { useI18n } from "@/lib/i18n";

type Enquiry = {
  id: string; client_id: string; client_name: string; client_phone: string | null; status: string; source: string | null;
  requirements: string | null; budget_min: string | null; budget_max: string | null; next_followup_at: string | null;
  converted_project_id: string | null; created_at: string; row_version: number;
};
type Client = { id: string; name: string; phone: string | null };
type Comm = { id: string; channel: string; summary: string; outcome: string | null; created_at: string };

const STATUSES = ["new", "contacted", "site_visit_scheduled", "requirements_captured", "estimate_requested", "converted", "lost", "cancelled"];
const NEXT: Record<string, string[]> = {
  new: ["contacted", "lost", "cancelled"], contacted: ["requirements_captured", "lost", "cancelled"],
  site_visit_scheduled: ["requirements_captured", "contacted", "lost", "cancelled"],
  requirements_captured: ["estimate_requested", "lost", "cancelled"], estimate_requested: ["lost", "cancelled"], lost: ["contacted"],
};

function NewEnquiry({ onDone }: { onDone: () => void }) {
  const { t } = useI18n();
  const { run, busy, fieldErrors } = useAction();
  const [mode, setMode] = useState<"new" | "existing">("new");
  const [clientId, setClientId] = useState("");
  const [q, setQ] = useState("");
  const clients = useLoad((s) => api.get<Page<Client>>(`/clients${qs({ q, limit: 20 })}`, s).then(items), [q]);
  const [f, setF] = useState({ name: "", phone: "", email: "", preferred_language: "en", source: "", requirements: "",
    budget_min: "", budget_max: "", next_followup_at: "" });
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value });

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    await run(async () => {
      let cid = clientId;
      if (mode === "new") {
        const c = await api.post<Client>("/clients", { name: f.name, phone: f.phone || null, email: f.email || null,
          preferred_language: f.preferred_language });
        cid = c.id;
      }
      await api.post("/enquiries", { client_id: cid, source: f.source || null, requirements: f.requirements || null,
        budget_min: f.budget_min || null, budget_max: f.budget_max || null,
        next_followup_at: f.next_followup_at ? new Date(f.next_followup_at).toISOString() : null });
      onDone();
    }, t("enquiries.created"));
  };

  return (
    <form onSubmit={submit} className="grid gap-3">
      <div className="flex gap-2" role="radiogroup">
        {(["new", "existing"] as const).map((m) => (
          <label key={m} className={`btn-secondary ${mode === m ? "border-brand bg-[#fff9e6]" : ""}`}>
            <input type="radio" className="sr-only" checked={mode === m} onChange={() => setMode(m)} />{t(`enquiries.client_${m}`)}
          </label>
        ))}
      </div>
      {mode === "new" ? (
        <div className="grid gap-3 sm:grid-cols-2">
          <TextField label={t("clients.name")} required value={f.name} onChange={set("name")} error={fieldErrors.name} />
          <TextField label={t("clients.phone")} type="tel" value={f.phone} onChange={set("phone")} />
          <TextField label={t("clients.email")} type="email" value={f.email} onChange={set("email")} error={fieldErrors.email} />
          <SelectField label={t("clients.language")} value={f.preferred_language} onChange={set("preferred_language")}
            options={[{ value: "en", label: "English" }, { value: "te", label: "తెలుగు" }, { value: "hi", label: "हिन्दी" }]} />
        </div>
      ) : (
        <div className="grid gap-2">
          <TextField label={t("common.search")} value={q} onChange={(e) => setQ(e.target.value)} />
          <SelectField label={t("clients.client")} required value={clientId} onChange={(e) => setClientId(e.target.value)}
            placeholder={t("common.choose")} options={(clients.data ?? []).map((c) => ({ value: c.id, label: `${c.name}${c.phone ? ` · ${c.phone}` : ""}` }))} />
        </div>
      )}
      <div className="grid gap-3 sm:grid-cols-2">
        <TextField label={t("enquiries.source")} value={f.source} onChange={set("source")} placeholder={t("enquiries.source_hint")} />
        <TextField label={t("enquiries.next_followup")} type="datetime-local" value={f.next_followup_at} onChange={set("next_followup_at")} />
        <TextField label={t("enquiries.budget_min")} type="number" min={0} value={f.budget_min} onChange={set("budget_min")} />
        <TextField label={t("enquiries.budget_max")} type="number" min={0} value={f.budget_max} onChange={set("budget_max")} />
      </div>
      <TextArea label={t("enquiries.requirements")} value={f.requirements} onChange={set("requirements")} />
      <Button type="submit" busy={busy}>{t("common.save")}</Button>
    </form>
  );
}

function EnquiryDetail({ e, onChanged }: { e: Enquiry; onChanged: () => void }) {
  const { t, locale } = useI18n();
  const router = useRouter();
  const { run, busy } = useAction();
  const users = useUsers();
  const comms = useLoad((s) => api.get<Comm[]>(`/communications?enquiry_id=${e.id}`, s), [e.id]);
  const [note, setNote] = useState({ channel: "call", summary: "", outcome: "", next: "" });
  const [reason, setReason] = useState("");
  const [visit, setVisit] = useState({ at: "", user: "" });
  const [conv, setConv] = useState({ title: "", manager: "", handover: "" });

  const log = async (ev: FormEvent) => {
    ev.preventDefault();
    const ok = await run(() => api.post("/communications", { enquiry_id: e.id, channel: note.channel, summary: note.summary,
      outcome: note.outcome || null, next_followup_at: note.next ? new Date(note.next).toISOString() : null }), t("enquiries.note_saved"));
    if (ok) { setNote({ channel: "call", summary: "", outcome: "", next: "" }); comms.reload(); onChanged(); }
  };
  const dial = async () => {
    if (!e.client_phone) return;
    const r = await run(() => api.post<{ url: string }>("/dial", { phone: e.client_phone, purpose: "follow_up" }));
    if (r) window.location.href = r.url;
  };

  return (
    <div className="grid gap-4">
      <div className="flex flex-wrap items-center gap-2">
        <StatusTag status={e.status} />
        {e.client_phone ? <Button variant="secondary" onClick={dial}><Phone size={14} aria-hidden />{t("enquiries.call")}</Button> : null}
        {e.converted_project_id ? <Link className="btn-secondary" href={`/projects/${e.converted_project_id}`}>{t("enquiries.open_project")}</Link> : null}
      </div>
      {e.requirements ? <p className="text-sm whitespace-pre-wrap">{e.requirements}</p> : null}
      {e.budget_min || e.budget_max ? <p className="muted">{t("enquiries.budget")}: {inr(e.budget_min)} – {inr(e.budget_max)}</p> : null}

      {NEXT[e.status]?.length ? (
        <Panel title={t("enquiries.update_status")}>
          <TextField label={t("common.reason")} value={reason} onChange={(ev) => setReason(ev.target.value)} hint={t("enquiries.reason_hint")} />
          <div className="mt-2 flex flex-wrap gap-2">
            {NEXT[e.status].map((to) => (
              <Button key={to} variant={to === "lost" || to === "cancelled" ? "danger" : "secondary"} busy={busy}
                onClick={async () => { if (await run(() => api.post(`/enquiries/${e.id}/transition`, { to, reason: reason || null }), t("common.saved"))) onChanged(); }}>
                {t(`status.${to}`)}
              </Button>
            ))}
          </div>
        </Panel>
      ) : null}

      {!["converted", "lost", "cancelled"].includes(e.status) ? (
        <>
          <Panel title={t("enquiries.schedule_visit")}>
            <div className="grid gap-2 sm:grid-cols-2">
              <TextField label={t("common.when")} type="datetime-local" value={visit.at} onChange={(ev) => setVisit({ ...visit, at: ev.target.value })} />
              <SelectField label={t("common.assignee")} value={visit.user} onChange={(ev) => setVisit({ ...visit, user: ev.target.value })}
                placeholder={t("common.choose")} options={users.map((u) => ({ value: u.id, label: u.display_name }))} />
            </div>
            <Button className="mt-2" variant="secondary" busy={busy} disabled={!visit.at}
              onClick={async () => { if (await run(() => api.post("/site-visits", { enquiry_id: e.id, scheduled_at: new Date(visit.at).toISOString(),
                assigned_user_id: visit.user || null }), t("enquiries.visit_scheduled"))) onChanged(); }}>
              {t("enquiries.schedule_visit")}
            </Button>
          </Panel>
          <Panel title={t("enquiries.convert")}>
            <div className="grid gap-2 sm:grid-cols-3">
              <TextField label={t("projects.title_field")} required value={conv.title} onChange={(ev) => setConv({ ...conv, title: ev.target.value })} />
              <SelectField label={t("projects.manager")} value={conv.manager} onChange={(ev) => setConv({ ...conv, manager: ev.target.value })}
                placeholder={t("common.choose")} options={users.map((u) => ({ value: u.id, label: u.display_name }))} />
              <TextField label={t("projects.target_handover")} type="date" value={conv.handover} onChange={(ev) => setConv({ ...conv, handover: ev.target.value })} />
            </div>
            <Button className="mt-2" busy={busy} disabled={!conv.title}
              onClick={async () => {
                const r = await run(() => api.post<{ project_id: string }>(`/enquiries/${e.id}/convert`, { title: conv.title,
                  manager_user_id: conv.manager || null, target_handover: conv.handover || null }), t("enquiries.converted"));
                if (r) router.push(`/projects/${r.project_id}`);
              }}>{t("enquiries.convert")}</Button>
          </Panel>
        </>
      ) : null}

      <Panel title={t("enquiries.communication")}>
        <form onSubmit={log} className="grid gap-2">
          <div className="grid gap-2 sm:grid-cols-3">
            <SelectField label={t("enquiries.channel")} value={note.channel} onChange={(ev) => setNote({ ...note, channel: ev.target.value })}
              options={["call", "meeting", "whatsapp_manual", "email", "note", "site_visit"].map((c) => ({ value: c, label: t(`channel.${c}`) }))} />
            <TextField label={t("enquiries.outcome")} value={note.outcome} onChange={(ev) => setNote({ ...note, outcome: ev.target.value })} />
            <TextField label={t("enquiries.next_followup")} type="datetime-local" value={note.next} onChange={(ev) => setNote({ ...note, next: ev.target.value })} />
          </div>
          <TextArea label={t("enquiries.summary")} required value={note.summary} onChange={(ev) => setNote({ ...note, summary: ev.target.value })} />
          <Button type="submit" variant="secondary" busy={busy}>{t("enquiries.log_note")}</Button>
        </form>
        <div className="mt-3">
          {(comms.data ?? []).map((c) => (
            <Line key={c.id} title={c.summary} hint={`${t(`channel.${c.channel}`)} · ${fmtDateTime(c.created_at, locale)}${c.outcome ? ` · ${c.outcome}` : ""}`} />
          ))}
        </div>
      </Panel>
    </div>
  );
}

export default function Enquiries() {
  const { t, locale } = useI18n();
  const [status, setStatus] = useState("");
  const [q, setQ] = useState("");
  const [creating, setCreating] = useState(false);
  const [open, setOpen] = useState<Enquiry | null>(null);
  const list = useLoad((s) => api.get<Page<Enquiry>>(`/enquiries${qs({ status, q, limit: 100 })}`, s), [status, q]);
  const due = useLoad((s) => api.get<Enquiry[]>("/followups/due", s).catch(() => []), []);

  const refresh = () => { list.reload(); due.reload(); };
  return (
    <>
      <PageHead title={t("enquiries.title")} subtitle={t("enquiries.subtitle")}
        actions={<Button onClick={() => setCreating(true)}>{t("enquiries.new")}</Button>} />
      {(due.data ?? []).length ? (
        <Panel title={t("enquiries.due_followups")}>
          {(due.data ?? []).map((e) => (
            <Line key={e.id} title={<button type="button" className="hover:underline" onClick={() => setOpen(e)}>{e.client_name}</button>}
              hint={fmtDateTime(e.next_followup_at, locale)} right={<StatusTag status={e.status} />} />
          ))}
        </Panel>
      ) : null}
      <Panel>
        <div className="mb-3 grid gap-2 sm:grid-cols-[1fr_220px]">
          <TextField label={t("common.search")} value={q} onChange={(e) => setQ(e.target.value)} />
          <SelectField label={t("common.status")} value={status} onChange={(e) => setStatus(e.target.value)} placeholder={t("common.all")}
            options={STATUSES.map((s) => ({ value: s, label: t(`status.${s}`) }))} />
        </div>
        {list.error ? <ErrorNote error={list.error} onRetry={list.reload} /> : list.loading && !list.data ? <Loading /> :
          items(list.data).length === 0 ? <Empty>{t("enquiries.none")}</Empty> : items(list.data).map((e) => (
            <Line key={e.id}
              title={<button type="button" className="text-left hover:underline" onClick={() => setOpen(e)}>{e.client_name}</button>}
              hint={`${e.source ?? "—"} · ${fmtDateTime(e.created_at, locale)}`} right={<StatusTag status={e.status} />} />
          ))}
      </Panel>
      <Modal open={creating} onClose={() => setCreating(false)} title={t("enquiries.new")} wide>
        <NewEnquiry onDone={() => { setCreating(false); refresh(); }} />
      </Modal>
      <Modal open={!!open} onClose={() => setOpen(null)} title={open?.client_name ?? ""} wide>
        {open ? <EnquiryDetail e={open} onChanged={() => { refresh(); api.get<Enquiry>(`/enquiries/${open.id}`).then(setOpen).catch(() => undefined); }} /> : null}
      </Modal>
    </>
  );
}
