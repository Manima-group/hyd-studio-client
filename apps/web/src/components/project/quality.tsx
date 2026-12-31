"use client";

import { useState } from "react";

import { ActionButton, ACTIONS_ROW, MediaThumbs, MediaUploader, clean, useForm, type Media, type Room, type TabProps } from "@/components/project/common";
import { TicketLine, type Ticket } from "@/components/tickets";
import { ReviewSheet, ViewButton } from "@/components/review-sheet";
import {
  Button, Check, Empty, ErrorNote, Line, Loading, Modal, Panel, SelectField, StatusTag, TextArea, TextField, useAction, useLoad,
} from "@/components/ui";
import { api } from "@/lib/api";
import { fmtDate, fmtDateTime } from "@/lib/format";
import { useUsers } from "@/lib/hooks";
import { tOr, useI18n } from "@/lib/i18n";
import { useSession } from "@/lib/session";

type Inspection = { id: string; title: string; kind: string; status: string; inspected_on: string | null; notes: string | null;
  items: { id: string; label: string; result: string; note: string | null }[] };
type Snag = { id: string; defect_type: string; description: string; room_id: string | null; trade: string | null; priority: string; mandatory: boolean;
  status: string; assignee_id: string | null; due_date: string | null; overdue: boolean; age_days: number; evidence_media_ids: string[]; correction_note: string | null };
type Handover = {
  id: string; status: string; finalized_at: string | null; package_media_id: string | null; ready_blockers: string[]; finalize_blockers: string[];
  acceptance: { recorded_by: string | null; created_at: string; note: string | null } | null;
  items: { id: string; key: string; label: string; mandatory: boolean; done: boolean; note: string | null; waived: boolean; waiver_reason: string | null }[];
};
type Warranty = { id: string; title: string; coverage: string | null; start_date: string; end_date: string; care_instructions: string | null; active: boolean };

function Inspections({ project }: TabProps) {
  const { t, locale } = useI18n();
  const { can } = useSession();
  const { run, busy } = useAction();
  const list = useLoad((s) => api.get<Inspection[]>(`/projects/${project.id}/inspections`, s), [project.id]);
  const [f, set, setF] = useForm({ title: "", kind: "quality", inspected_on: "", items: "" });
  const manage = can("quality.manage", project.id);
  return (
    <Panel title={t("quality.inspections")}>
      {list.error ? <ErrorNote error={list.error} /> : !list.data ? <Loading /> : list.data.length === 0 ? <Empty>{t("quality.no_inspections")}</Empty> :
        list.data.map((i) => (
          <details key={i.id} className="border-b border-line py-2 last:border-b-0">
            <summary className="flex cursor-pointer flex-wrap items-center justify-between gap-2">
              <span><b>{i.title}</b> <span className="muted">· {t(`inspection_kind.${i.kind}`)} · {fmtDate(i.inspected_on, locale)}</span></span>
              <span className={ACTIONS_ROW}><StatusTag status={i.status} />
                {i.status !== "completed" && manage ? <ActionButton path={`/inspections/${i.id}/complete`} label={t("quality.complete")} onDone={list.reload} /> : null}</span>
            </summary>
            {i.items.map((it) => (
              <div key={it.id} className="grid items-center gap-2 py-1 sm:grid-cols-[1fr_auto]">
                <span className="text-[13px]">{it.label}{it.note ? <span className="muted block">{it.note}</span> : null}</span>
                <span className={ACTIONS_ROW}>
                  {manage && i.status !== "completed" ? ["pass", "fail", "na"].map((r) => (
                    <ActionButton key={r} path={`/inspection-items/${it.id}/result`} body={{ result: r, create_snag: r === "fail" }}
                      label={t(`result.${r}`)} variant={it.result === r ? "primary" : "ghost"} onDone={list.reload} />
                  )) : <StatusTag status={it.result} />}
                </span>
              </div>
            ))}
            {manage && i.status !== "completed" ? <p className="muted">{t("quality.fail_creates_snag")}</p> : null}
          </details>
        ))}
      {manage ? (
        <form className="mt-3 grid gap-2 border-t border-line pt-3 sm:grid-cols-3" onSubmit={async (e) => {
          e.preventDefault();
          const body = { ...clean({ title: f.title, kind: f.kind, inspected_on: f.inspected_on }), items: (f.items as string).split("\n").map((x) => x.trim()).filter(Boolean) };
          if (await run(() => api.post(`/projects/${project.id}/inspections`, body), t("saved.inspection"))) { setF({ title: "", kind: "quality", inspected_on: "", items: "" }); list.reload(); }
        }}>
          <TextField label={t("quality.inspection_title")} required value={f.title as string} onChange={set("title")} />
          <SelectField label={t("quality.kind")} value={f.kind as string} onChange={set("kind")} options={["quality", "stage", "walkthrough", "final"].map((k) => ({ value: k, label: t(`inspection_kind.${k}`) }))} />
          <TextField label={t("common.date")} type="date" value={f.inspected_on as string} onChange={set("inspected_on")} />
          <TextArea className="sm:col-span-3" label={t("quality.checklist_items")} hint={t("quality.one_per_line")} value={f.items as string} onChange={set("items")} />
          <Button type="submit" busy={busy} className="sm:col-span-3">{t("quality.new_inspection")}</Button>
        </form>
      ) : null}
    </Panel>
  );
}

function Snags({ project }: TabProps) {
  const { t, locale } = useI18n();
  const { can, me } = useSession();
  const users = useUsers();
  const { run, busy } = useAction();
  const list = useLoad((s) => api.get<Snag[]>(`/projects/${project.id}/snags`, s), [project.id]);
  const rooms = useLoad((s) => api.get<Room[]>(`/projects/${project.id}/rooms`, s).catch(() => []), [project.id]);
  const [dialog, setDialog] = useState<{ kind: "new" | "assign" | "correct" | "verify"; snag?: Snag } | null>(null);
  const [f, set, setF] = useForm({ defect_type: "", description: "", room_id: "", trade: "", priority: "normal", mandatory: true, assignee_id: "", due_date: "", note: "", accepted: true });
  const [evidence, setEvidence] = useState<Media[]>([]);
  const userName = (id: string | null) => users.find((u) => u.id === id)?.display_name ?? "—";
  const open = (kind: "new" | "assign" | "correct" | "verify", snag?: Snag) => {
    setEvidence([]);
    setF({ defect_type: "", description: "", room_id: "", trade: "", priority: "normal", mandatory: true, assignee_id: snag?.assignee_id ?? "", due_date: snag?.due_date ?? "", note: "", accepted: true });
    setDialog({ kind, snag });
  };
  const submit = async () => {
    if (!dialog) return;
    const s = dialog.snag;
    const calls = {
      new: () => api.post(`/projects/${project.id}/snags`, { ...clean({ defect_type: f.defect_type, description: f.description, room_id: f.room_id, trade: f.trade,
        priority: f.priority, assignee_id: f.assignee_id, due_date: f.due_date }), mandatory: Boolean(f.mandatory), evidence_media_ids: evidence.map((m) => m.id) }),
      assign: () => api.post(`/snags/${s!.id}/assign`, { assignee_id: f.assignee_id, due_date: f.due_date || null }),
      correct: () => api.post(`/snags/${s!.id}/correct`, { note: f.note, evidence_media_ids: evidence.map((m) => m.id) }),
      verify: () => api.post(`/snags/${s!.id}/verify`, { accepted: Boolean(f.accepted), note: f.note || null }),
    };
    if (await run(calls[dialog.kind], t("saved.snag"))) { setDialog(null); list.reload(); }
  };
  return (
    <Panel title={t("quality.snags")} actions={can("quality.manage", project.id) ? <Button onClick={() => open("new")}>{t("quality.new_snag")}</Button> : null}>
      {list.error ? <ErrorNote error={list.error} /> : !list.data ? <Loading /> : list.data.length === 0 ? <Empty>{t("quality.no_snags")}</Empty> :
        list.data.map((s) => (
          <Line key={s.id} item={s.id} title={<>{s.defect_type} · {t(`priority.${s.priority}`)}{s.mandatory ? <span className="tag-warn ml-1">{t("quality.mandatory")}</span> : null}</>}
            hint={<>{s.description}<span className="block">{t("tasks.assignee")}: {userName(s.assignee_id)}{s.due_date ? ` · ${t("tasks.due")} ${fmtDate(s.due_date, locale)}` : ""} · {t("quality.age", { n: s.age_days })}
              {s.overdue ? <span className="tag-bad ml-1">{t("tasks.overdue")}</span> : null}</span>
              {s.correction_note ? <span className="block italic">{s.correction_note}</span> : null}<MediaThumbs ids={s.evidence_media_ids} /></>}
            right={<div className={ACTIONS_ROW}><StatusTag status={s.status} />
              <ViewButton of={{ kind: "snag", id: s.id }} />
              {["open", "assigned"].includes(s.status) && can("quality.manage", project.id) ? <Button variant="ghost" className="min-h-8 px-2 text-xs" onClick={() => open("assign", s)}>{t("quality.assign")}</Button> : null}
              {s.status === "assigned" && (s.assignee_id === me?.id || can("quality.manage", project.id)) ? <Button variant="secondary" className="min-h-8 px-2.5 text-xs" onClick={() => open("correct", s)}>{t("quality.mark_corrected")}</Button> : null}
              {s.status === "corrected" && can("quality.verify", project.id) ? <Button className="min-h-8 px-2.5 text-xs" onClick={() => open("verify", s)}>{t("common.verify")}</Button> : null}
            </div>} />
        ))}
      <Modal open={dialog !== null} onClose={() => setDialog(null)} title={dialog ? t(`quality.snag_${dialog.kind}`) : ""} wide={dialog?.kind === "verify"}>
        {dialog?.kind === "verify" && dialog.snag ? <div className="mb-4 border-b border-line pb-4"><ReviewSheet of={{ kind: "snag", id: dialog.snag.id }} /></div> : null}
        {dialog ? <form className="grid gap-3" onSubmit={(e) => { e.preventDefault(); void submit(); }}>
          {dialog.kind === "new" ? <>
            <TextField label={t("quality.defect_type")} required value={f.defect_type as string} onChange={set("defect_type")} />
            <TextArea label={t("common.description")} required value={f.description as string} onChange={set("description")} />
            <SelectField label={t("tasks.room")} value={f.room_id as string} onChange={set("room_id")} placeholder={t("common.none")} options={(rooms.data ?? []).map((r) => ({ value: r.id, label: r.name }))} />
            <TextField label={t("tasks.trade")} value={f.trade as string} onChange={set("trade")} />
            <SelectField label={t("tasks.priority")} value={f.priority as string} onChange={set("priority")} options={["low", "normal", "high", "critical"].map((p) => ({ value: p, label: t(`priority.${p}`) }))} />
            <Check label={t("quality.mandatory_for_handover")} checked={Boolean(f.mandatory)} onChange={set("mandatory")} />
          </> : null}
          {["new", "assign"].includes(dialog.kind) ? <>
            <SelectField label={t("tasks.assignee")} required={dialog.kind === "assign"} value={f.assignee_id as string} onChange={set("assignee_id")} placeholder={t("common.unassigned")}
              options={users.map((u) => ({ value: u.id, label: u.display_name }))} />
            <TextField label={t("common.due_date")} type="date" value={f.due_date as string} onChange={set("due_date")} />
          </> : null}
          {["new", "correct"].includes(dialog.kind) ? <div>
            <MediaUploader projectId={project.id} kind="evidence" accept="image/*" capture label={t("quality.add_evidence")} onUploaded={(m) => setEvidence([...evidence, ...m])} />
            {evidence.length ? <p className="muted mt-1">{t("tasks.photos_attached", { n: evidence.length })}</p> : null}
          </div> : null}
          {dialog.kind === "verify" ? <SelectField label={t("common.decision")} value={String(f.accepted)} onChange={(e) => set("accepted")({ target: { value: e.target.value, type: "checkbox", checked: e.target.value === "true" } })}
            options={[{ value: "true", label: t("quality.accept_fix") }, { value: "false", label: t("quality.reject_fix") }]} /> : null}
          {["correct", "verify"].includes(dialog.kind) ? <TextArea label={t("common.note")} required={dialog.kind === "correct"} value={f.note as string} onChange={set("note")} /> : null}
          <Button type="submit" busy={busy} disabled={dialog.kind === "correct" && !evidence.length}>{t("common.save")}</Button>
        </form> : null}
      </Modal>
    </Panel>
  );
}

function HandoverPanel({ project, reload }: TabProps) {
  const { t, locale } = useI18n();
  const { can } = useSession();
  const { run, busy } = useAction();
  const res = useLoad((s) => api.get<Handover>(`/projects/${project.id}/handover`, s), [project.id]);
  const [accepting, setAccepting] = useState(false);
  const [evidence, setEvidence] = useState<Media | null>(null);
  const [note, setNote] = useState("");
  if (res.error) return <ErrorNote error={res.error} onRetry={res.reload} />;
  if (!res.data) return <Loading />;
  const h = res.data;
  const finalized = h.status === "finalized";
  return (
    <Panel title={<span data-item="handover">{t("quality.handover")}</span>} actions={<div className={ACTIONS_ROW}>
      <StatusTag status={h.status} />
      {h.package_media_id ? <a className="btn-secondary min-h-8 px-2.5 text-xs" href={`/api/v1/projects/${project.id}/handover/package`} target="_blank" rel="noreferrer">{t("quality.handover_pdf")}</a> : null}
    </div>}>
      {h.items.map((it) => (
        <Line key={it.id} title={<>{tOr(t, `handover_item.${it.key}`, it.label)}{it.mandatory ? <span className="tag-warn ml-1">{t("quality.mandatory")}</span> : null}</>}
          hint={<>{it.note}{it.waived ? <span className="block italic">{t("quality.waived")}: {it.waiver_reason}</span> : null}</>}
          right={<div className={ACTIONS_ROW}>
            <span className={it.done ? "tag-ok" : it.waived ? "tag-info" : "tag-gray"}>{it.done ? t("status.done") : it.waived ? t("quality.waived") : t("status.pending")}</span>
            {!finalized && it.key !== "client_acceptance" && can("quality.manage", project.id) ?
              <ActionButton path={`/handover-items/${it.id}/update`} body={{ done: !it.done }} label={it.done ? t("quality.undo") : t("quality.mark_done")} variant="ghost" onDone={res.reload} /> : null}
            {!finalized && !it.done && !it.waived && it.key !== "client_acceptance" && can("quality.verify", project.id) && can("handover.finalize", project.id) ?
              <ActionButton path={`/handover-items/${it.id}/waive`} label={t("quality.waive")} reason={t("quality.waiver_reason")} minReason={5} variant="ghost" onDone={res.reload} /> : null}
          </div>} />
      ))}
      <div className="mt-3 grid gap-2">
        {h.acceptance ? <p className="notice">{t("quality.accepted_on", { date: fmtDateTime(h.acceptance.created_at, locale) })}{h.acceptance.recorded_by ? ` (${t("quality.offline")})` : ""}</p>
          : <p className="muted">{t("quality.awaiting_acceptance")}</p>}
        {h.ready_blockers.length && !finalized ? <p className="muted">{t("quality.ready_blockers")}: {h.ready_blockers.map((b) => t(`blocker.${b}`)).join(", ")}</p> : null}
        {h.finalize_blockers.length && !finalized ? <p className="muted">{t("quality.finalize_blockers")}: {h.finalize_blockers.map((b) => t(`blocker.${b}`)).join(", ")}</p> : null}
        <div className={ACTIONS_ROW}>
          {!h.acceptance && !finalized && can("handover.finalize", project.id) ? <Button variant="secondary" onClick={() => setAccepting(true)}>{t("quality.record_offline_acceptance")}</Button> : null}
          {!finalized && can("handover.finalize", project.id) ? <ActionButton path={`/projects/${project.id}/handover/finalize`} label={t("quality.finalize")} variant="primary"
            confirm={t("quality.finalize_confirm")} onDone={() => { res.reload(); reload(); }} /> : null}
        </div>
      </div>
      <Modal open={accepting} onClose={() => setAccepting(false)} title={t("quality.record_offline_acceptance")}>
        <form className="grid gap-3" onSubmit={async (e) => {
          e.preventDefault();
          if (await run(() => api.post(`/projects/${project.id}/handover/record-acceptance`, { evidence_media_id: evidence?.id, note: note || null }), t("saved.acceptance"))) {
            setAccepting(false); res.reload();
          }
        }}>
          <p className="muted">{t("quality.offline_acceptance_hint")}</p>
          <MediaUploader projectId={project.id} kind="evidence" multiple={false} label={t("quality.signed_form")} onUploaded={(m) => setEvidence(m[0])} />
          {evidence ? <p className="muted">{evidence.original_name}</p> : null}
          <TextArea label={t("common.note")} value={note} onChange={(e) => setNote(e.target.value)} />
          <Button type="submit" busy={busy} disabled={!evidence}>{t("common.save")}</Button>
        </form>
      </Modal>
    </Panel>
  );
}

function WarrantyPanel({ project }: TabProps) {
  const { t, locale } = useI18n();
  const { can } = useSession();
  const { run, busy } = useAction();
  const list = useLoad((s) => api.get<Warranty[]>(`/projects/${project.id}/warranty`, s), [project.id]);
  const [editing, setEditing] = useState<Warranty | "new" | null>(null);
  const [f, set, setF] = useForm({ title: "", coverage: "", start_date: "", end_date: "", care_instructions: "" });
  const open = (w: Warranty | "new") => {
    setF(w === "new" ? { title: "", coverage: "", start_date: "", end_date: "", care_instructions: "" }
      : { title: w.title, coverage: w.coverage ?? "", start_date: w.start_date, end_date: w.end_date, care_instructions: w.care_instructions ?? "" });
    setEditing(w);
  };
  return (
    <Panel title={t("quality.warranty")} actions={can("warranty.manage", project.id) ? <Button variant="secondary" onClick={() => open("new")}>{t("quality.add_warranty")}</Button> : null}>
      {list.error ? <ErrorNote error={list.error} /> : !list.data ? <Loading /> : list.data.length === 0 ? <Empty>{t("quality.no_warranty")}</Empty> :
        list.data.map((w) => (
          <Line key={w.id} title={w.title} hint={<>{fmtDate(w.start_date, locale)} – {fmtDate(w.end_date, locale)}{w.coverage ? <span className="block">{w.coverage}</span> : null}</>}
            right={can("warranty.manage", project.id) ? <Button variant="ghost" className="min-h-8 px-2 text-xs" onClick={() => open(w)}>{t("common.edit")}</Button> : null} />
        ))}
      <Modal open={editing !== null} onClose={() => setEditing(null)} title={t("quality.warranty")}>
        <form className="grid gap-3 sm:grid-cols-2" onSubmit={async (e) => {
          e.preventDefault();
          const r = editing === "new" ? await run(() => api.post(`/projects/${project.id}/warranty`, clean(f)), t("saved.warranty"))
            : await run(() => api.put(`/warranty/${(editing as Warranty).id}`, clean(f)), t("saved.warranty"));
          if (r) { setEditing(null); list.reload(); }
        }}>
          <TextField className="sm:col-span-2" label={t("quality.warranty_title")} required value={f.title} onChange={set("title")} />
          <TextField label={t("quality.start")} type="date" required value={f.start_date} onChange={set("start_date")} />
          <TextField label={t("quality.end")} type="date" required value={f.end_date} onChange={set("end_date")} />
          <TextArea className="sm:col-span-2" label={t("quality.coverage")} value={f.coverage} onChange={set("coverage")} />
          <TextArea className="sm:col-span-2" label={t("quality.care")} value={f.care_instructions} onChange={set("care_instructions")} />
          <Button type="submit" busy={busy} className="sm:col-span-2">{t("common.save")}</Button>
        </form>
      </Modal>
    </Panel>
  );
}

function Tickets({ project }: TabProps) {
  const { t } = useI18n();
  const { can } = useSession();
  const { run, busy } = useAction();
  const list = useLoad((s) => api.get<Ticket[]>(`/projects/${project.id}/service-tickets`, s), [project.id]);
  const [f, set, setF] = useForm({ title: "", description: "" });
  return (
    <Panel title={t("quality.service_requests")}>
      {list.error ? <ErrorNote error={list.error} /> : !list.data ? <Loading /> : list.data.length === 0 ? <Empty>{t("quality.no_tickets")}</Empty> :
        list.data.map((x) => <TicketLine key={x.id} ticket={x} onChange={list.reload} />)}
      {can("warranty.manage", project.id) ? (
        <form className="mt-3 grid gap-2 border-t border-line pt-3 sm:grid-cols-[1fr_2fr_auto] sm:items-end" onSubmit={async (e) => {
          e.preventDefault();
          if (await run(() => api.post(`/projects/${project.id}/service-tickets`, clean(f)), t("saved.request"))) { setF({ title: "", description: "" }); list.reload(); }
        }}>
          <TextField label={t("quality.ticket_title")} required value={f.title} onChange={set("title")} />
          <TextField label={t("common.description")} value={f.description} onChange={set("description")} />
          <Button type="submit" busy={busy}>{t("quality.log_request")}</Button>
        </form>
      ) : null}
    </Panel>
  );
}

export function QualityTab(props: TabProps) {
  const handedOver = ["handed_over", "archived"].includes(props.project.status);
  return (
    <div className="grid gap-4">
      {!handedOver ? <><Inspections {...props} /><Snags {...props} /></> : null}
      <HandoverPanel {...props} />
      <WarrantyPanel {...props} />
      {handedOver ? <Tickets {...props} /> : null}
    </div>
  );
}
