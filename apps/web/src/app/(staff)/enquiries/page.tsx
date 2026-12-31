"use client";

import { Eye, Phone, Plus, Users } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState, type FormEvent, type ReactNode } from "react";

import { ActionButton, ACTIONS_ROW } from "@/components/project/common";
import { Directions, LocationField, SiteLocation, type Site } from "@/components/site-location";
import {
  Button, Empty, ErrorNote, Line, Loading, Modal, openRow, PageHead, Pager, Panel, SelectField, StatusTag, TextArea, TextField, TodoTag, useAction, useLoad,
} from "@/components/ui";
import { Chain } from "@/components/ui/table";
import { PrepareQuotation } from "@/components/prepare-quotation";
import { ScheduleVisit, Steps, VisitLine, VisitReport, type Visit, type VisitDetail } from "@/components/visits";
import { api, items, qs, type Page } from "@/lib/api";
import { fmtDateTime, inr } from "@/lib/format";
import { useUsers } from "@/lib/hooks";
import { useDebounced } from "@/lib/hooks";
import { usePaged } from "@/lib/paged";
import { useI18n } from "@/lib/i18n";
import { useSession } from "@/lib/session";

type Enquiry = {
  id: string; client_id: string; client_name: string; client_phone: string | null; status: string; source: string | null;
  requirements: string | null; budget_min: string | null; budget_max: string | null; next_followup_at: string | null;
  converted_project_id: string | null; quoting_project_id: string | null; created_at: string; row_version: number;
} & Site;
type EnquiryFull = Enquiry & { site_visits: VisitDetail[] };
type Client = { id: string; name: string; phone: string | null };
type Comm = { id: string; channel: string; summary: string; outcome: string | null; created_at: string };

const STATUSES = ["new", "contacted", "site_visit_scheduled", "site_visit_in_progress", "site_visit_review", "site_visit_completed", "requirements_captured",
  "estimate_requested", "quotation_draft", "quotation_sent", "won", "converted", "lost", "cancelled"];
/** The main path shown to the team. Capturing requirements and requesting an estimate are optional, so they sit under "visited". */
const PATH = ["new", "contacted", "site_visit_scheduled", "site_visit_in_progress", "site_visit_review", "site_visit_completed", "quotation_draft", "quotation_sent", "won", "converted"];
const OPTIONAL: Record<string, string> = { site_visit_completed: "requirements_captured", requirements_captured: "estimate_requested" };
const CAN_QUOTE = ["site_visit_completed", "requirements_captured", "estimate_requested"];
const CAN_SCHEDULE = ["new", "contacted", "site_visit_completed"];
const CLOSED = ["converted", "lost", "cancelled"];

function NewEnquiry({ onDone }: { onDone: (id: string) => void }) {
  const { t } = useI18n();
  const { run, busy, fieldErrors } = useAction();
  const [mode, setMode] = useState<"new" | "existing">("new");
  const [clientId, setClientId] = useState("");
  const [added, setAdded] = useState(""); // the client saved by an earlier attempt, so that a retry does not add them twice
  const [q, setQ] = useState("");
  const search = useDebounced(q);
  const clients = useLoad((s) => api.get<Page<Client>>(`/clients${qs({ q: search, limit: 20 })}`, s).then(items), [search]);
  const blank = { name: "", phone: "", email: "", preferred_language: "en", source: "", requirements: "",
    budget_min: "", budget_max: "", next_followup_at: "", site_address: "", site_location: "" };
  const [f, setF] = useState(blank);
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value });

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    await run(async () => {
      let cid = mode === "new" ? added : clientId;
      if (!cid) {
        const c = await api.post<Client>("/clients", { name: f.name, phone: f.phone || null, email: f.email || null,
          preferred_language: f.preferred_language });
        cid = c.id;
        setAdded(cid);
      }
      const created = await api.post<Enquiry>("/enquiries", { client_id: cid, source: f.source || null, requirements: f.requirements || null,
        budget_min: f.budget_min || null, budget_max: f.budget_max || null,
        site_address: f.site_address.trim() || null, site_location: f.site_location.trim() || null,
        next_followup_at: f.next_followup_at ? new Date(f.next_followup_at).toISOString() : null });
      setF(blank);
      setAdded("");
      setClientId("");
      onDone(created.id);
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
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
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
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <TextField label={t("enquiries.source")} value={f.source} onChange={set("source")} placeholder={t("enquiries.source_hint")} />
        <TextField label={t("enquiries.next_followup")} type="datetime-local" value={f.next_followup_at} onChange={set("next_followup_at")} />
        <TextField label={t("enquiries.budget_min")} type="number" min={0} value={f.budget_min} onChange={set("budget_min")} />
        <TextField label={t("enquiries.budget_max")} type="number" min={0} value={f.budget_max} onChange={set("budget_max")} />
      </div>
      <div className="grid items-start gap-3 sm:grid-cols-2">
        <TextField label={t("projects.site_address")} value={f.site_address} onChange={set("site_address")} />
        <LocationField value={f.site_location} onChange={(site_location) => setF({ ...f, site_location })} error={fieldErrors.location} />
      </div>
      <TextArea label={t("enquiries.requirements")} value={f.requirements} onChange={set("requirements")} />
      <div><Button type="submit" busy={busy}>{t("common.add")}</Button></div>
    </form>
  );
}

function EnquiryDetail({ e, onChanged }: { e: EnquiryFull; onChanged: () => void }) {
  const { t, locale } = useI18n();
  const router = useRouter();
  const { run, busy } = useAction();
  const { can } = useSession();
  const users = useUsers();
  const comms = useLoad((s) => api.get<Comm[]>(`/communications?enquiry_id=${e.id}`, s), [e.id]);
  const [note, setNote] = useState({ channel: "call", summary: "", outcome: "", next: "" });
  const [reason, setReason] = useState("");
  const [again, setAgain] = useState(false);
  const [conv, setConv] = useState({ title: e.client_name ?? "", manager: "", handover: "" });

  const move = async (to: string, message = t("saved.enquiry")) => {
    if (await run(() => api.post(`/enquiries/${e.id}/transition`, { to, reason: reason.trim() || null }), message)) { setReason(""); onChanged(); }
  };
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
        {e.quoting_project_id ? <Link className="btn-secondary" href={`/projects/${e.quoting_project_id}`}>{t("quotations.open")}</Link> : null}
        {e.converted_project_id ? <Link className="btn-secondary" href={`/projects/${e.converted_project_id}`}>{t("enquiries.open_project")}</Link> : null}
      </div>
      {e.requirements ? <p className="text-sm whitespace-pre-wrap">{e.requirements}</p> : null}
      {e.budget_min || e.budget_max ? <p className="muted">{t("enquiries.budget")}: {inr(e.budget_min)} – {inr(e.budget_max)}</p> : null}

      {!["lost", "cancelled"].includes(e.status) ? (
        <Steps label={t("enquiries.stages")} steps={PATH.map((x) => t(`status.${x}`))}
          current={PATH.indexOf(e.status in OPTIONAL || e.status === "estimate_requested" ? "site_visit_completed" : e.status)}
          finished={e.status === "converted"} />
      ) : null}

      <Panel title={t("site.title")}>
        <SiteLocation site={e} path={`/enquiries/${e.id}`} canEdit={!CLOSED.includes(e.status)} onSaved={onChanged} />
      </Panel>

      {e.status === "new" ? (
        <div><Button variant="secondary" busy={busy} onClick={() => move("contacted")}>{t("enquiries.mark_contacted")}</Button></div>
      ) : null}

      {CAN_QUOTE.includes(e.status) ? (
        <Panel title={t("enquiries.next_step")}>
          <div className="flex flex-wrap gap-2">
            {can("quote.manage") ? <PrepareQuotation enquiryId={e.id} /> : null}
            {CAN_SCHEDULE.includes(e.status) ? <Button variant="secondary" onClick={() => setAgain(!again)}>{t("enquiries.visit_again")}</Button> : null}
          </div>
          <p className="muted mt-2">{t("enquiries.quotation_hint")}</p>
          {OPTIONAL[e.status] ? (
            <div className="mt-3 flex flex-wrap items-center gap-2">
              <span className="muted">{t("enquiries.optional_steps")}:</span>
              <Button variant="ghost" busy={busy} onClick={() => move(OPTIONAL[e.status])}>{t(`status.${OPTIONAL[e.status]}`)}</Button>
            </div>
          ) : null}
        </Panel>
      ) : null}

      {e.status === "won" && can("projects.manage") ? (
        <Panel title={t("enquiries.start_project")}>
          <div className="grid gap-2 sm:grid-cols-3">
            <TextField label={t("projects.title_field")} required value={conv.title} onChange={(ev) => setConv({ ...conv, title: ev.target.value })} />
            <SelectField label={t("projects.manager")} value={conv.manager} onChange={(ev) => setConv({ ...conv, manager: ev.target.value })}
              placeholder={t("common.choose")} options={users.map((u) => ({ value: u.id, label: u.display_name }))} />
            <TextField label={t("projects.target_handover")} type="date" value={conv.handover} onChange={(ev) => setConv({ ...conv, handover: ev.target.value })} />
          </div>
          <p className="muted mt-2">{t("enquiries.start_project_hint")}</p>
          <Button className="mt-2" busy={busy} disabled={!conv.title}
            onClick={async () => {
              const r = await run(() => api.post<{ project_id: string }>(`/enquiries/${e.id}/convert`, { title: conv.title,
                manager_user_id: conv.manager || null, target_handover: conv.handover || null }), t("enquiries.converted"));
              if (r) router.push(`/projects/${r.project_id}`);
            }}>{t("enquiries.start_project")}</Button>
        </Panel>
      ) : null}

      {CAN_SCHEDULE.includes(e.status) && (e.status !== "site_visit_completed" || again) ? (
        <Panel title={t("enquiries.schedule_visit")}>
          <ScheduleVisit enquiryId={e.id} address={e.site_address ?? e.site_visits.find((v) => v.address)?.address ?? ""} onDone={() => { setAgain(false); onChanged(); }} />
        </Panel>
      ) : null}

      {e.site_visits.length ? (
        <Panel title={t("enquiries.visits")}>
          {e.site_visits.map((v: VisitDetail) => (
            <div key={v.id} className="border-b border-line pb-3 last:border-b-0 last:pb-0">
              <VisitLine visit={v as Visit} showAssignee />
              {v.status === "scheduled" || v.status === "in_progress" ? <p className="muted">{t("enquiries.visit_open_hint")}</p> : <VisitReport visit={v} />}
            </div>
          ))}
        </Panel>
      ) : null}

      {!CLOSED.includes(e.status) ? (
        <Panel title={t("enquiries.close_lead")}>
          <TextField label={t("common.reason")} value={reason} onChange={(ev) => setReason(ev.target.value)} hint={t("enquiries.reason_hint")} />
          <div className="mt-2 flex flex-wrap gap-2">
            {["lost", "cancelled"].map((to) => (
              <Button key={to} variant="danger" busy={busy} disabled={!reason.trim()} onClick={() => move(to)}>{t(`status.${to}`)}</Button>
            ))}
          </div>
        </Panel>
      ) : null}
      {e.status === "lost" ? <div><Button variant="secondary" busy={busy} onClick={() => move("contacted")}>{t("enquiries.reopen")}</Button></div> : null}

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

const chainAt = (status: string) => (status in OPTIONAL || status === "estimate_requested" ? "site_visit_completed" : status);

/** One lead: who and what, where it stands, and the next step. Everything else is behind View. */
function LeadRow({ e, onOpen, onChanged }: { e: Enquiry; onOpen: () => void; onChanged: () => void }) {
  const { t } = useI18n();
  const { can } = useSession();
  const small = "min-h-8 px-2.5 text-xs";
  const link = (href: string, label: string) => <Link className={`btn-primary ${small}`} href={href}>{label}</Link>;
  const next: Record<string, ReactNode> = {
    new: <><ActionButton path={`/enquiries/${e.id}/transition`} body={{ to: "contacted" }} label={t("enquiries.mark_contacted")} onDone={onChanged} />
      <Button className={small} onClick={onOpen}>{t("enquiries.schedule_visit")}</Button></>,
    contacted: <Button className={small} onClick={onOpen}>{t("enquiries.schedule_visit")}</Button>,
    site_visit_review: can("visits.approve") ? <Button className={small} onClick={onOpen}>{t("materials.check_approve")}</Button> : null,
    won: can("projects.manage") ? <Button className={small} onClick={onOpen}>{t("enquiries.start_project")}</Button> : null,
    converted: e.converted_project_id ? link(`/projects/${e.converted_project_id}`, t("enquiries.open_project")) : null,
  };
  if (can("quote.manage")) for (const s of CAN_QUOTE) next[s] = <PrepareQuotation enquiryId={e.id} name={e.client_name} small />;
  if (e.quoting_project_id) for (const s of ["quotation_draft", "quotation_sent"]) next[s] = link(`/projects/${e.quoting_project_id}`, t("quotations.open"));
  const budget = [e.budget_min, e.budget_max].filter(Boolean).map((x) => inr(x)).join(" – ");
  return (
    <div data-row data-item={e.id} onClick={openRow} className="grid gap-2 border-b border-line py-3 last:border-b-0">
      <div className="flex flex-wrap items-center gap-2.5">
        <div className="min-w-0 flex-1 basis-56">
          <strong data-title className="block text-[13px] font-semibold break-words"><TodoTag id={e.id} />
            <button type="button" className="text-left hover:underline" onClick={onOpen}>{e.client_name}</button></strong>
          <span className="muted break-words">{[e.requirements, e.site_address, budget, e.source].filter(Boolean).join(" · ") || "—"}</span>
        </div>
        <StatusTag status={e.status} />
        <div className={ACTIONS_ROW}>
          <Directions href={e.directions_url} label={e.client_name} small />
          <Button variant="secondary" className={small} onClick={onOpen} aria-label={`${t("review.view")}: ${e.client_name}`}><Eye size={14} aria-hidden />{t("review.view")}</Button>
          {next[e.status]}
        </div>
      </div>
      {["lost", "cancelled"].includes(e.status) ? null : <Chain steps={PATH} at={chainAt(e.status)} label={`${t("enquiries.stages")}: ${e.client_name}`} />}
    </div>
  );
}

function EnquiriesPage() {
  const { t, locale } = useI18n();
  const [status, setStatus] = useState("");
  const [q, setQ] = useState("");
  const router = useRouter();
  const openId = useSearchParams().get("open"); // in the address, so a notification can lead straight to one enquiry
  const setOpen = (id: string | null) => router.replace(id ? `/enquiries?open=${id}` : "/enquiries", { scroll: false });
  const open = useLoad((s) => (openId ? api.get<EnquiryFull>(`/enquiries/${openId}`, s) : Promise.resolve(null)), [openId]);
  const current = open.data?.id === openId ? open.data : null;
  const list = usePaged<Enquiry>("/enquiries", { status, q });
  const due = useLoad((s) => api.get<Enquiry[]>("/followups/due", s).catch(() => []), []);
  const refresh = () => { list.reload(); due.reload(); };
  return (
    <>
      <PageHead title={t("enquiries.title")} />
      {(due.data ?? []).length ? (
        <Panel title={t("enquiries.due_followups")} icon={Phone}>
          {(due.data ?? []).map((e) => (
            <Line key={e.id} title={<button type="button" className="hover:underline" onClick={() => setOpen(e.id)}>{e.client_name}</button>}
              hint={fmtDateTime(e.next_followup_at, locale)} right={<StatusTag status={e.status} />} />
          ))}
        </Panel>
      ) : null}
      <Panel title={t("enquiries.title")} icon={Users} sub={t("enquiries.intro")} actions={<a className="btn-primary" href="#new-enquiry">{t("enquiries.new")}</a>}>
        <div className="mb-1 grid gap-2 sm:grid-cols-[1fr_220px]">
          <TextField label={t("common.search")} value={q} onChange={(e) => setQ(e.target.value)} />
          <SelectField label={t("common.status")} value={status} onChange={(e) => setStatus(e.target.value)} placeholder={t("common.all")}
            options={STATUSES.map((s) => ({ value: s, label: t(`status.${s}`) }))} />
        </div>
        {list.error ? <ErrorNote error={list.error} onRetry={list.reload} /> : !list.data ? <Loading /> :
          list.data.items.length === 0 ? <Empty>{t("enquiries.none")}</Empty> :
            list.data.items.map((e) => <LeadRow key={e.id} e={e} onOpen={() => setOpen(e.id)} onChanged={refresh} />)}
        <Pager page={list.data} onChange={list.setOffset} />
      </Panel>
      <div id="new-enquiry" className="scroll-mt-4">
        <Panel title={t("enquiries.add")} icon={Plus}>
          <NewEnquiry onDone={(id) => { refresh(); setOpen(id); }} />
        </Panel>
      </div>
      <Modal open={!!openId} onClose={() => setOpen(null)} title={current?.client_name ?? t("enquiries.title")} wide>
        {open.error ? <ErrorNote error={open.error} onRetry={open.reload} /> : current
          ? <EnquiryDetail key={current.id} e={current} onChanged={() => { refresh(); open.reload(); }} /> : <Loading />}
      </Modal>
    </>
  );
}

export default function Enquiries() {
  return <Suspense><EnquiriesPage /></Suspense>;
}
