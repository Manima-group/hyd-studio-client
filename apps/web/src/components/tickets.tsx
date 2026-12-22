"use client";

import Link from "next/link";
import { useState } from "react";

import { ACTIONS_ROW, clean, useForm } from "@/components/project/common";
import { Button, Check, Line, Modal, SelectField, StatusTag, TextArea, TextField, useAction } from "@/components/ui";
import { api } from "@/lib/api";
import { fmtDateTime, inr } from "@/lib/format";
import { useUsers } from "@/lib/hooks";
import { useI18n } from "@/lib/i18n";
import { useSession } from "@/lib/session";

export type Ticket = {
  id: string; number: string; project_id: string; title: string; description: string | null; status: string; assignee_id: string | null;
  scheduled_for: string | null; resolution: string | null; chargeable: boolean; charge_amount: string | null; raised_by_grant: string | null;
  created_at: string; warranty_item_id: string | null; project_code?: string;
};

const NEXT: Record<string, string[]> = {
  open: ["assigned"], assigned: ["scheduled", "in_progress"], scheduled: ["in_progress"], in_progress: ["resolved"],
  resolved: ["verified", "reopened"], verified: ["closed", "reopened"], closed: ["reopened"], reopened: ["assigned"],
};

function TicketAction({ ticket, to, onDone }: { ticket: Ticket; to: string; onDone: () => void }) {
  const { t } = useI18n();
  const users = useUsers();
  const { run, busy, fieldErrors } = useAction();
  const [f, set] = useForm({ assignee_id: ticket.assignee_id ?? "", scheduled_for: "", resolution: "", chargeable: ticket.chargeable, charge_amount: ticket.charge_amount ?? "", note: "" });
  return (
    <form className="grid gap-3" onSubmit={async (e) => {
      e.preventDefault();
      const body = { to, ...clean(f), chargeable: to === "verified" ? Boolean(f.chargeable) : null,
        scheduled_for: f.scheduled_for ? new Date(f.scheduled_for as string).toISOString() : null };
      if (await run(() => api.post(`/service-tickets/${ticket.id}/transition`, body), t("common.saved"))) onDone();
    }}>
      {to === "assigned" ? <SelectField label={t("tasks.assignee")} required value={f.assignee_id as string} onChange={set("assignee_id")} placeholder={t("common.choose")}
        options={users.map((u) => ({ value: u.id, label: u.display_name }))} error={fieldErrors.assignee_id} /> : null}
      {to === "scheduled" ? <TextField label={t("service.visit_time")} type="datetime-local" required value={f.scheduled_for as string} onChange={set("scheduled_for")} /> : null}
      {to === "resolved" ? <TextArea label={t("service.resolution")} required value={f.resolution as string} onChange={set("resolution")} /> : null}
      {to === "verified" ? <>
        <Check label={t("service.chargeable")} checked={Boolean(f.chargeable)} onChange={set("chargeable")} />
        {f.chargeable ? <TextField label={t("service.charge")} type="number" min="0" step="0.01" required value={f.charge_amount as string} onChange={set("charge_amount")} error={fieldErrors.charge_amount} /> : null}
      </> : null}
      <TextArea label={to === "reopened" ? t("common.reason") : t("common.note")} required={to === "reopened"} value={f.note as string} onChange={set("note")} />
      <Button type="submit" busy={busy}>{t(`ticket_action.${to}`)}</Button>
    </form>
  );
}

export function TicketLine({ ticket, onChange }: { ticket: Ticket; onChange: () => void }) {
  const { t, locale } = useI18n();
  const { can, me } = useSession();
  const [to, setTo] = useState<string | null>(null);
  const manager = can("warranty.manage", ticket.project_id);
  const allowed = (NEXT[ticket.status] ?? []).filter((s) => manager || (["in_progress", "resolved"].includes(s) && ticket.assignee_id === me?.id));
  return (
    <>
      <Line item={ticket.id} title={<>{ticket.project_code ? <Link className="hover:underline" href={`/projects/${ticket.project_id}?tab=quality&item=${ticket.id}`}>{ticket.number} · {ticket.title}</Link> : <>{ticket.number} · {ticket.title}</>}{ticket.project_code ? <span className="muted"> · {ticket.project_code}</span> : null}</>}
        hint={<>{fmtDateTime(ticket.created_at, locale)}{ticket.raised_by_grant ? ` · ${t("service.raised_by_client")}` : ""}
          {ticket.scheduled_for ? ` · ${t("service.visit")}: ${fmtDateTime(ticket.scheduled_for, locale)}` : ""}
          {ticket.description ? <span className="block">{ticket.description}</span> : null}
          {ticket.resolution ? <span className="block italic">{ticket.resolution}</span> : null}
          {ticket.chargeable ? <span className="block">{t("service.charge")}: {inr(ticket.charge_amount)}</span> : null}</>}
        right={<div className={ACTIONS_ROW}><StatusTag status={ticket.status} />
          {allowed.map((s) => <Button key={s} variant={s === "reopened" ? "ghost" : "secondary"} className="min-h-8 px-2.5 text-xs" onClick={() => setTo(s)}>{t(`ticket_action.${s}`)}</Button>)}
        </div>} />
      <Modal open={to !== null} onClose={() => setTo(null)} title={to ? t(`ticket_action.${to}`) : ""}>
        {to ? <TicketAction ticket={ticket} to={to} onDone={() => { setTo(null); onChange(); }} /> : null}
      </Modal>
    </>
  );
}
