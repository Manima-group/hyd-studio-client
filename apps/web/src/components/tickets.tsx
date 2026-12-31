"use client";

import Link from "next/link";
import { useState } from "react";

import { ACTIONS_ROW, clean, useForm } from "@/components/project/common";
import { Button, Check, Line, Modal, SelectField, StatusTag, TextArea, TextField, useAction } from "@/components/ui";
import { Row, Table } from "@/components/ui/table";
import { api } from "@/lib/api";
import { fmtDate, fmtDateTime, inr } from "@/lib/format";
import { useUsers } from "@/lib/hooks";
import { useI18n } from "@/lib/i18n";
import { useSession } from "@/lib/session";

export type Ticket = {
  id: string; number: string; project_id: string; title: string; description: string | null; status: string; assignee_id: string | null;
  scheduled_for: string | null; resolution: string | null; chargeable: boolean; charge_amount: string | null; raised_by_grant: string | null;
  created_at: string; warranty_item_id: string | null; project_code?: string; project_title?: string;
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
      if (await run(() => api.post(`/service-tickets/${ticket.id}/transition`, body), t("saved.request"))) onDone();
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

/** The steps a person may take on a request, and the form for the chosen one. */
function TicketActions({ ticket, onChange }: { ticket: Ticket; onChange: () => void }) {
  const { t } = useI18n();
  const { can, me } = useSession();
  const [to, setTo] = useState<string | null>(null);
  const manager = can("warranty.manage", ticket.project_id);
  const allowed = (NEXT[ticket.status] ?? []).filter((s) => manager || (["in_progress", "resolved"].includes(s) && ticket.assignee_id === me?.id));
  return (
    <>
      {allowed.map((s, i) => <Button key={s} variant={s === "reopened" ? "ghost" : i === 0 ? "primary" : "secondary"} className="min-h-8 px-2.5 text-xs" onClick={() => setTo(s)}>{t(`ticket_action.${s}`)}</Button>)}
      <Modal open={to !== null} onClose={() => setTo(null)} title={to ? t(`ticket_action.${to}`) : ""}>
        {to ? <TicketAction ticket={ticket} to={to} onDone={() => { setTo(null); onChange(); }} /> : null}
      </Modal>
    </>
  );
}

function TicketFacts({ ticket }: { ticket: Ticket }) {
  const { t } = useI18n();
  return <>
    {ticket.description ? <span className="block">{ticket.description}</span> : null}
    {ticket.resolution ? <span className="block italic">{ticket.resolution}</span> : null}
    {ticket.chargeable ? <span className="block">{t("service.charge")}: {inr(ticket.charge_amount)}</span> : null}</>;
}

export function TicketLine({ ticket, onChange }: { ticket: Ticket; onChange: () => void }) {
  const { t, locale } = useI18n();
  return (
    <Line item={ticket.id} title={<>{ticket.number} · {ticket.title}</>}
      hint={<>{fmtDateTime(ticket.created_at, locale)}{ticket.raised_by_grant ? ` · ${t("service.raised_by_client")}` : ""}
        {ticket.scheduled_for ? ` · ${t("service.visit")}: ${fmtDateTime(ticket.scheduled_for, locale)}` : ""}<TicketFacts ticket={ticket} /></>}
      right={<div className={ACTIONS_ROW}><StatusTag status={ticket.status} /><TicketActions ticket={ticket} onChange={onChange} /></div>} />
  );
}

/** The same requests as a table, for the screen that lists every project. */
export function TicketTable({ tickets, onChange }: { tickets: Ticket[]; onChange: () => void }) {
  const { t, locale } = useI18n();
  return (
    <Table label={t("nav.service")} head={[t("service.request"), t("reports.project"), t("service.raised"), t("service.visit"), t("common.status"), ""]}>
      {tickets.map((x) => (
        <Row key={x.id} item={x.id} title={<Link className="hover:underline" href={`/projects/${x.project_id}?tab=quality&item=${x.id}`}>{x.number}</Link>}
          hint={<>{x.title}<TicketFacts ticket={x} /></>}>
          <td>{x.project_title}</td>
          <td>{fmtDate(x.created_at, locale)}{x.raised_by_grant ? <span className="block text-[11.5px] text-muted">{t("service.raised_by_client")}</span> : null}</td>
          <td>{x.scheduled_for ? fmtDateTime(x.scheduled_for, locale) : "—"}</td>
          <td><StatusTag status={x.status} /></td>
          <td><div className={ACTIONS_ROW}><TicketActions ticket={x} onChange={onChange} /></div></td>
        </Row>
      ))}
    </Table>
  );
}
