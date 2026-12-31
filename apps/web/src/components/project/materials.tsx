"use client";

import Link from "next/link";
import { useState } from "react";

import { ActionButton, ACTIONS_ROW, DataTable, clean, type TabProps } from "@/components/project/common";
import { PRIORITIES } from "@/components/project/planning";
import { ViewButton } from "@/components/review-sheet";
import {
  Button, Empty, ErrorNote, Line, Loading, Modal, Panel, SelectField, StatusTag, TextArea, TextField, TodoTag, useAction, useLoad,
} from "@/components/ui";
import { Chain, Row, Table } from "@/components/ui/table";
import { useMyProjects } from "@/components/project/my-projects";
import { api } from "@/lib/api";
import { fmtDate, fmtDateTime, inr, qty, todayISO } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import { resolveLink } from "@/lib/links";
import { useSession } from "@/lib/session";

export type Material = { id: string; name: string; unit: string; category: string | null; active: boolean };
export type Vendor = { id: string; name: string; phone: string | null; active: boolean };
export type MR = {
  id: string; number: string; status: string; urgency: string; need_by: string | null; reason: string | null; estimated_value: string;
  decision_note: string | null; requested_by: string; requester_name: string; created_at: string; can_approve: boolean;
  project_id: string; project_code: string; project_title: string;
  lines: { id: string; material_id: string | null; description: string; quantity: string; unit: string; approved_quantity: string | null }[];
};
type POLine = { id: string; material_id: string; description: string | null; quantity: string; unit: string; rate: string; received_quantity: string;
  damaged_quantity: string; returned_quantity: string };
type PO = { id: string; number: string; status: string; vendor_id: string; vendor_name: string; total: string; expected_delivery: string | null;
  request_id: string | null; notes: string | null; lines: POLine[] };
type Stock = { material_id: string; name: string; unit: string; balance: string; by_kind: Record<string, string> };
type LedgerRow = { id: string; kind: string; quantity: string; reason: string | null; created_at: string };

type DraftLine = { material_id: string; description: string; quantity: string; unit: string; rate: string };
const blankLine = (): DraftLine => ({ material_id: "", description: "", quantity: "", unit: "nos", rate: "" });

function LinesInput({ lines, setLines, materials, withRate }: {
  lines: DraftLine[]; setLines: (l: DraftLine[]) => void; materials: Material[]; withRate?: boolean;
}) {
  const { t } = useI18n();
  const set = (i: number, k: keyof DraftLine, v: string) => setLines(lines.map((l, j) => {
    if (j !== i) return l;
    const next = { ...l, [k]: v };
    if (k === "material_id") {
      const m = materials.find((x) => x.id === v);
      if (m) Object.assign(next, { unit: m.unit, description: l.description || m.name });
    }
    return next;
  }));
  return (
    <fieldset className="rounded-lg border border-line p-3">
      <legend className="field-label px-1">{t("materials.items")}</legend>
      {lines.map((l, i) => (
        <div key={i} className={`mb-2 grid grid-cols-2 gap-2 sm:items-end ${withRate ? "sm:grid-cols-[1fr_1fr_90px_70px_100px_auto]" : "sm:grid-cols-[1fr_1fr_90px_70px_auto]"}`}>
          <SelectField label={t("materials.material")} value={l.material_id} required={withRate} onChange={(e) => set(i, "material_id", e.target.value)} placeholder={withRate ? t("common.choose") : t("materials.free_text")}
            options={materials.filter((m) => m.active).map((m) => ({ value: m.id, label: m.name }))} />
          <TextField label={t("common.description")} required={!withRate} value={l.description} onChange={(e) => set(i, "description", e.target.value)} />
          <TextField label={t("common.quantity")} type="number" min="0.0001" step="any" required value={l.quantity} onChange={(e) => set(i, "quantity", e.target.value)} />
          <TextField label={t("common.unit")} required value={l.unit} onChange={(e) => set(i, "unit", e.target.value)} />
          {withRate ? <TextField label={t("common.rate")} type="number" min="0" step="0.01" required value={l.rate} onChange={(e) => set(i, "rate", e.target.value)} /> : null}
          <Button variant="ghost" className="min-h-8 px-2 text-xs" disabled={lines.length === 1} onClick={() => setLines(lines.filter((_, j) => j !== i))}>{t("common.remove")}</Button>
        </div>
      ))}
      <Button variant="secondary" className="min-h-8 px-2.5 text-xs" onClick={() => setLines([...lines, blankLine()])}>{t("common.add_line")}</Button>
    </fieldset>
  );
}

/** Details and the decision on one request. An administrator confirms that the client's project needs it, then approves. */
export function RequestActions({ m, onDone }: { m: MR; onDone: () => void }) {
  const { t } = useI18n();
  const { can } = useSession();
  const path = `/material-requests/${m.id}/decision`;
  const waiting = ["requested", "validated"].includes(m.status);
  return (
    <>
      <ViewButton of={{ kind: "material_request", id: m.id }} name={m.number} />
      {m.can_approve ? <ActionButton path={path} body={{ decision: "approve" }} check={{ kind: "material_request", id: m.id }} label={t("materials.check_approve")}
        tick={{ key: "need_verified", label: t("materials.need_verified") }} variant="primary" onDone={onDone} /> : null}
      {waiting && (m.can_approve || can("materials.validate", m.project_id)) ?
        <ActionButton path={path} body={{ decision: "reject" }} reasonKey="note" reason={t("common.reason")} label={t("common.reject")} variant="ghost" onDone={onDone} /> : null}
    </>
  );
}

const MR_STEPS = ["requested", "approved", "ordered", "received"];
const MR_AT: Record<string, string> = { validated: "requested", partially_received: "ordered", closed: "received" };
/** Whose turn it is on a request that the signed-in person cannot move on. */
const MR_NEXT: Record<string, string> = { requested: "owner", validated: "owner", approved: "procurement", ordered: "supervisor", partially_received: "supervisor" };

/** Requests with their progress and the next step. `order` opens the purchase order form; without it the row leads to the project. */
export function RequestsTable({ requests, onDone, order, showProject }: { requests: MR[]; onDone: () => void; order?: (m: MR) => void; showProject?: boolean }) {
  const { t, locale } = useI18n();
  const { can } = useSession();
  return (
    <Table label={t("materials.requests")} head={[t("materials.item"), ...(showProject ? [t("reports.project")] : []), t("projects.progress"), ""]}>
      {requests.map((m) => {
        const what = m.lines.map((l) => `${l.description} ${qty(l.approved_quantity ?? l.quantity)} ${l.unit}`).join(", ");
        const place = m.status === "approved" && can("procurement.manage", m.project_id);
        const receive = ["ordered", "partially_received"].includes(m.status) && can("materials.request", m.project_id);
        const there = resolveLink(`/materials/${m.id}`, m.project_id);
        return (
          <Row key={m.id} item={m.id} title={showProject ? <Link className="hover:underline" href={there}>{what}</Link> : what}
            hint={<>{m.number} · {t("materials.requested_by", { name: m.requester_name, date: fmtDate(m.created_at, locale) })}
              {m.urgency !== "normal" ? <span className="tag-warn ml-1">{t(`priority.${m.urgency}`)}</span> : null}
              {m.need_by ? ` · ${t("materials.need_by")} ${fmtDate(m.need_by, locale)}` : ""}{Number(m.estimated_value) ? ` · ${inr(m.estimated_value)}` : ""}
              {m.reason ? <span className="block">{m.reason}</span> : null}{m.decision_note ? <span className="block italic">{m.decision_note}</span> : null}</>}>
            {showProject ? <td>{m.project_title}</td> : null}
            <td>{["rejected", "cancelled"].includes(m.status) ? <StatusTag status={m.status} /> : <Chain steps={MR_STEPS} at={MR_AT[m.status] ?? m.status} />}</td>
            <td><div className={ACTIONS_ROW}>
              <RequestActions m={m} onDone={onDone} />
              {place ? (order ? <Button className="min-h-8 px-2.5 text-xs" onClick={() => order(m)}>{t("materials.create_po")}</Button>
                : <Link className="btn-primary min-h-8 px-2.5 text-xs" href={there}>{t("materials.place_order")}</Link>) : null}
              {receive && showProject ? <Link className="btn-primary min-h-8 px-2.5 text-xs" href={`/projects/${m.project_id}?tab=materials`}>{t("materials.receive")}</Link> : null}
              {MR_NEXT[m.status] && !m.can_approve && !place && !receive ? <span className="muted">{t("common.next_role", { role: t(`role.${MR_NEXT[m.status]}`) })}</span> : null}
            </div></td>
          </Row>
        );
      })}
    </Table>
  );
}

/** Asks for materials or tools, for the given project or for one that is chosen first. */
export function RequestMaterials({ onDone }: { onDone: () => void }) {
  const { t } = useI18n();
  const projects = useMyProjects("materials.request");
  const materials = useLoad((s) => api.get<Material[]>("/materials", s).catch(() => []), []);
  const [pid, setPid] = useState("");
  const [round, setRound] = useState(0);
  if (!projects.length) return <Empty>{t("projects.none")}</Empty>;
  const project = projects.find((p) => p.id === pid) ?? projects[0];
  return (
    <div className="grid gap-3">
      <SelectField label={t("reports.project")} value={project.id} onChange={(e) => setPid(e.target.value)} options={projects.map((p) => ({ value: p.id, label: `${p.code} · ${p.title}` }))} />
      <NewMR key={round} project={project} materials={materials.data ?? []} onDone={() => { setRound(round + 1); onDone(); }} />
    </div>
  );
}

function NewMR({ project, materials, onDone }: { project: { id: string }; materials: Material[]; onDone: () => void }) {
  const { t } = useI18n();
  const { run, busy } = useAction();
  const [lines, setLines] = useState<DraftLine[]>([blankLine()]);
  const [urgency, setUrgency] = useState("normal");
  const [needBy, setNeedBy] = useState("");
  const [reason, setReason] = useState("");
  const [value, setValue] = useState("");
  return (
    <form className="grid gap-3" onSubmit={async (e) => {
      e.preventDefault();
      const body = { urgency, need_by: needBy || null, reason, estimated_value: value || "0",
        lines: lines.map((l) => ({ material_id: l.material_id || null, description: l.description, quantity: l.quantity, unit: l.unit })) };
      if (await run(() => api.post(`/projects/${project.id}/material-requests`, body), t("materials.request_sent"))) onDone();
    }}>
      <div className="grid gap-3 sm:grid-cols-3">
        <SelectField label={t("materials.urgency")} value={urgency} onChange={(e) => setUrgency(e.target.value)} options={PRIORITIES.map((p) => ({ value: p, label: t(`priority.${p}`) }))} />
        <TextField label={t("materials.need_by")} type="date" value={needBy} onChange={(e) => setNeedBy(e.target.value)} />
        <TextField label={t("materials.estimated_value")} type="number" min="0" step="0.01" value={value} onChange={(e) => setValue(e.target.value)} />
      </div>
      <LinesInput lines={lines} setLines={setLines} materials={materials} />
      <TextArea label={t("materials.request_reason")} required minLength={3} value={reason} onChange={(e) => setReason(e.target.value)} />
      <p className="muted">{t("materials.request_hint")}</p>
      <Button type="submit" busy={busy}>{t("materials.submit_request")}</Button>
    </form>
  );
}

function NewPO({ project, materials, vendors, request, onDone }: {
  project: TabProps["project"]; materials: Material[]; vendors: Vendor[]; request?: MR; onDone: () => void;
}) {
  const { t } = useI18n();
  const { run, busy } = useAction();
  const [vendor, setVendor] = useState("");
  const [expected, setExpected] = useState("");
  const [notes, setNotes] = useState("");
  const [lines, setLines] = useState<DraftLine[]>(request ? request.lines.map((l) => ({
    material_id: l.material_id ?? "", description: l.description, quantity: l.approved_quantity ?? l.quantity, unit: l.unit, rate: "" })) : [blankLine()]);
  return (
    <form className="grid gap-3" onSubmit={async (e) => {
      e.preventDefault();
      const body = { vendor_id: vendor, request_id: request?.id ?? null, expected_delivery: expected || null, notes: notes || null,
        lines: lines.map((l) => ({ material_id: l.material_id, description: l.description || null, quantity: l.quantity, unit: l.unit, rate: l.rate })) };
      if (await run(() => api.post(`/projects/${project.id}/purchase-orders`, body), t("materials.po_created"))) onDone();
    }}>
      <div className="grid gap-3 sm:grid-cols-2">
        <SelectField label={t("materials.vendor")} required value={vendor} onChange={(e) => setVendor(e.target.value)} placeholder={t("common.choose")}
          options={vendors.filter((v) => v.active).map((v) => ({ value: v.id, label: v.name }))} />
        <TextField label={t("materials.expected_delivery")} type="date" value={expected} onChange={(e) => setExpected(e.target.value)} />
      </div>
      {request ? <p className="muted">{t("materials.from_request", { number: request.number })}</p> : null}
      <LinesInput lines={lines} setLines={setLines} materials={materials} withRate />
      <TextArea label={t("common.notes")} value={notes} onChange={(e) => setNotes(e.target.value)} />
      <Button type="submit" busy={busy}>{t("materials.create_po")}</Button>
    </form>
  );
}

function Receive({ po, onDone }: { po: PO; onDone: () => void }) {
  const { t } = useI18n();
  const { run, busy } = useAction();
  const [date, setDate] = useState(todayISO());
  const [ref, setRef] = useState("");
  const [notes, setNotes] = useState("");
  const [rows, setRows] = useState<Record<string, { received: string; damaged: string; shortage_note: string }>>({});
  return (
    <form className="grid gap-3" onSubmit={async (e) => {
      e.preventDefault();
      const lines = Object.entries(rows).filter(([, r]) => Number(r.received) > 0 || Number(r.damaged) > 0)
        .map(([po_line_id, r]) => ({ po_line_id, received: r.received || "0", damaged: r.damaged || "0", shortage_note: r.shortage_note || null }));
      if (await run(() => api.post(`/purchase-orders/${po.id}/deliveries`, { received_on: date, vendor_invoice_ref: ref || null, notes: notes || null, lines }),
        t("materials.delivery_recorded"))) onDone();
    }}>
      <div className="grid gap-3 sm:grid-cols-2">
        <TextField label={t("materials.received_on")} type="date" required value={date} onChange={(e) => setDate(e.target.value)} />
        <TextField label={t("materials.vendor_invoice_ref")} value={ref} onChange={(e) => setRef(e.target.value)} />
      </div>
      {po.lines.map((l) => {
        const r = rows[l.id] ?? { received: "", damaged: "", shortage_note: "" };
        const pending = Number(l.quantity) - Number(l.received_quantity);
        return (
          <div key={l.id} className="grid grid-cols-2 gap-2 border-b border-line pb-2 sm:grid-cols-[1fr_100px_100px_1fr] sm:items-end">
            <span className="text-[13px]">{l.description}<span className="muted block">{t("materials.pending_qty", { n: qty(pending), unit: l.unit })}</span></span>
            <TextField label={t("materials.received")} type="number" min="0" step="any" value={r.received} onChange={(e) => setRows({ ...rows, [l.id]: { ...r, received: e.target.value } })} />
            <TextField label={t("materials.damaged")} type="number" min="0" step="any" value={r.damaged} onChange={(e) => setRows({ ...rows, [l.id]: { ...r, damaged: e.target.value } })} />
            <TextField label={t("materials.shortage_note")} value={r.shortage_note} onChange={(e) => setRows({ ...rows, [l.id]: { ...r, shortage_note: e.target.value } })} />
          </div>
        );
      })}
      <TextArea label={t("common.notes")} value={notes} onChange={(e) => setNotes(e.target.value)} />
      <Button type="submit" busy={busy}>{t("materials.record_delivery")}</Button>
    </form>
  );
}

function ReturnGoods({ po, onDone }: { po: PO; onDone: () => void }) {
  const { t } = useI18n();
  const { run, busy } = useAction();
  const [line, setLine] = useState(po.lines[0]?.id ?? "");
  const [quantity, setQuantity] = useState("");
  const [reason, setReason] = useState("");
  return (
    <form className="grid gap-3" onSubmit={async (e) => {
      e.preventDefault();
      if (await run(() => api.post(`/purchase-orders/${po.id}/returns`, { po_line_id: line, quantity, reason }), t("common.saved"))) onDone();
    }}>
      <SelectField label={t("materials.item")} value={line} onChange={(e) => setLine(e.target.value)} options={po.lines.map((l) => ({ value: l.id, label: l.description ?? l.id }))} />
      <TextField label={t("common.quantity")} type="number" min="0.0001" step="any" required value={quantity} onChange={(e) => setQuantity(e.target.value)} />
      <TextArea label={t("common.reason")} required value={reason} onChange={(e) => setReason(e.target.value)} />
      <Button type="submit" busy={busy}>{t("materials.return_to_vendor")}</Button>
    </form>
  );
}

function StockPanel({ project }: TabProps) {
  const { t, locale } = useI18n();
  const { can } = useSession();
  const { run, busy } = useAction();
  const stock = useLoad((s) => api.get<Stock[]>(`/projects/${project.id}/stock`, s), [project.id]);
  const projects = useLoad((s) => api.get<{ items: { id: string; code: string; title: string }[] }>("/projects?limit=200", s).then((r) => r.items), []);
  const [ledger, setLedger] = useState<{ m: Stock; rows: LedgerRow[] } | null>(null);
  const [move, setMove] = useState<Stock | null>(null);
  const [f, setF] = useState({ kind: "consumed", quantity: "", reason: "", target_project_id: "" });
  return (
    <Panel title={t("materials.stock")}>
      {stock.error ? <ErrorNote error={stock.error} /> : !stock.data ? <Loading /> : stock.data.length === 0 ? <Empty>{t("materials.no_stock")}</Empty> :
        stock.data.map((s) => (
          <Line key={s.material_id} title={s.name} hint={Object.entries(s.by_kind).map(([k, v]) => `${t(`movement.${k}`)}: ${qty(v)}`).join(" · ")}
            right={<div className={ACTIONS_ROW}>
              <b className={Number(s.balance) < 0 ? "text-bad" : ""}>{qty(s.balance)} {s.unit}</b>
              <Button variant="ghost" className="min-h-8 px-2 text-xs" onClick={async () => {
                const rows = await run(() => api.get<LedgerRow[]>(`/projects/${project.id}/stock/${s.material_id}/ledger`));
                if (rows) setLedger({ m: s, rows });
              }}>{t("materials.ledger")}</Button>
              {can("stock.adjust", project.id) || can("materials.request", project.id) ?
                <Button variant="secondary" className="min-h-8 px-2.5 text-xs" onClick={() => setMove(s)}>{t("materials.record_usage")}</Button> : null}
            </div>} />
        ))}
      <Modal open={ledger !== null} onClose={() => setLedger(null)} title={ledger ? `${t("materials.ledger")} · ${ledger.m.name}` : ""}>
        {ledger?.rows.map((r) => <Line key={r.id} title={`${t(`movement.${r.kind}`)} · ${qty(r.quantity)} ${ledger.m.unit}`} hint={r.reason} right={fmtDateTime(r.created_at, locale)} />)}
      </Modal>
      <Modal open={move !== null} onClose={() => setMove(null)} title={t("materials.record_usage")}>
        {move ? <form className="grid gap-3" onSubmit={async (e) => {
          e.preventDefault();
          const body = { material_id: move.material_id, ...clean(f), target_project_id: f.kind === "transferred_out" ? f.target_project_id : null };
          if (await run(() => api.post(`/projects/${project.id}/stock-movements`, body), t("common.saved"))) { setMove(null); stock.reload(); }
        }}>
          <SelectField label={t("materials.movement")} value={f.kind} onChange={(e) => setF({ ...f, kind: e.target.value })}
            options={["consumed", "transferred_out", "damaged", ...(can("stock.adjust", project.id) ? ["adjusted"] : [])].map((k) => ({ value: k, label: t(`movement.${k}`) }))} />
          <TextField label={t("common.quantity")} type="number" step="any" required value={f.quantity} onChange={(e) => setF({ ...f, quantity: e.target.value })}
            hint={f.kind === "adjusted" ? t("materials.adjust_hint") : undefined} />
          {f.kind === "transferred_out" ? <SelectField label={t("materials.target_project")} required value={f.target_project_id}
            onChange={(e) => setF({ ...f, target_project_id: e.target.value })} placeholder={t("common.choose")}
            options={(projects.data ?? []).filter((p) => p.id !== project.id).map((p) => ({ value: p.id, label: `${p.code} · ${p.title}` }))} /> : null}
          <TextArea label={t("common.reason")} required={f.kind !== "consumed"} value={f.reason} onChange={(e) => setF({ ...f, reason: e.target.value })} />
          <Button type="submit" busy={busy}>{t("common.save")}</Button>
        </form> : null}
      </Modal>
    </Panel>
  );
}

export function MaterialsTab({ project, reload }: TabProps) {
  const { t, locale } = useI18n();
  const { can } = useSession();
  const mrs = useLoad((s) => api.get<MR[]>(`/projects/${project.id}/material-requests`, s), [project.id]);
  const pos = useLoad((s) => api.get<PO[]>(`/projects/${project.id}/purchase-orders`, s).catch(() => []), [project.id]);
  const materials = useLoad((s) => api.get<Material[]>("/materials", s).catch(() => []), []);
  const vendors = useLoad((s) => api.get<Vendor[]>("/vendors", s).catch(() => []), []);
  const [dialog, setDialog] = useState<{ kind: "mr" | "po" | "receive" | "return"; mr?: MR; po?: PO } | null>(null);
  const done = () => { setDialog(null); mrs.reload(); pos.reload(); reload(); };
  const proc = can("procurement.manage", project.id);
  return (
    <div className="grid gap-4">
      <Panel title={t("materials.requests")} actions={can("materials.request", project.id) ? <Button onClick={() => setDialog({ kind: "mr" })}>{t("materials.new_request")}</Button> : null}>
        {mrs.error ? <ErrorNote error={mrs.error} /> : !mrs.data ? <Loading /> : mrs.data.length === 0 ? <Empty>{t("materials.no_requests")}</Empty> :
          <RequestsTable requests={mrs.data} onDone={done} order={(mr) => setDialog({ kind: "po", mr })} />}
      </Panel>

      {proc || can("finance.view", project.id) ? (
        <Panel title={t("materials.purchase_orders")} actions={proc ? <Button variant="secondary" onClick={() => setDialog({ kind: "po" })}>{t("materials.new_po")}</Button> : null}>
          {pos.error ? <ErrorNote error={pos.error} /> : !pos.data ? <Loading /> : pos.data.length === 0 ? <Empty>{t("materials.no_pos")}</Empty> : pos.data.map((po) => (
            <div key={po.id} data-todo-row className="border-b border-line py-3 last:border-b-0">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <strong><TodoTag id={po.id} />{po.number} · {po.vendor_name} · {inr(po.total)}</strong>
                <div className={ACTIONS_ROW}>
                  <StatusTag status={po.status} />
                  <ViewButton of={{ kind: "purchase_order", id: po.id }} />
                  {po.status === "draft" && can("materials.approve", project.id) ? <ActionButton path={`/purchase-orders/${po.id}/action`} body={{ action: "approve" }} check={{ kind: "purchase_order", id: po.id }} label={t("common.approve")} variant="primary" onDone={done} /> : null}
                  {po.status === "approved" && proc ? <ActionButton path={`/purchase-orders/${po.id}/action`} body={{ action: "order" }} label={t("materials.mark_ordered")} onDone={done} /> : null}
                  {["ordered", "partially_received"].includes(po.status) && (proc || can("materials.request", project.id)) ?
                    <Button className="min-h-8 px-2.5 text-xs" onClick={() => setDialog({ kind: "receive", po })}>{t("materials.receive")}</Button> : null}
                  {["partially_received", "received"].includes(po.status) && proc ? <>
                    <Button variant="ghost" className="min-h-8 px-2 text-xs" onClick={() => setDialog({ kind: "return", po })}>{t("materials.return")}</Button>
                    <ActionButton path={`/purchase-orders/${po.id}/action`} body={{ action: "close" }} label={t("materials.close")} variant="ghost" onDone={done} />
                  </> : null}
                  {["draft", "approved", "ordered"].includes(po.status) && proc ? <ActionButton path={`/purchase-orders/${po.id}/action`} body={{ action: "cancel" }} reasonKey="note" reason={t("common.reason")} label={t("common.cancel")} variant="ghost" onDone={done} /> : null}
                </div>
              </div>
              <DataTable head={[t("materials.item"), t("common.quantity"), t("common.rate"), t("materials.received"), t("materials.damaged"), t("materials.returned")]}
                rows={po.lines.map((l) => [l.description ?? "—", `${qty(l.quantity)} ${l.unit}`, inr(l.rate), qty(l.received_quantity), qty(l.damaged_quantity), qty(l.returned_quantity)])} />
            </div>
          ))}
        </Panel>
      ) : null}

      <StockPanel project={project} reload={reload} />

      <Modal open={dialog !== null} onClose={() => setDialog(null)} wide title={dialog ? t(`materials.dialog_${dialog.kind}`) : ""}>
        {dialog?.kind === "mr" ? <NewMR project={project} materials={materials.data ?? []} onDone={done} /> : null}
        {dialog?.kind === "po" ? <NewPO project={project} materials={materials.data ?? []} vendors={vendors.data ?? []} request={dialog.mr} onDone={done} /> : null}
        {dialog?.kind === "receive" && dialog.po ? <Receive po={dialog.po} onDone={done} /> : null}
        {dialog?.kind === "return" && dialog.po ? <ReturnGoods po={dialog.po} onDone={done} /> : null}
      </Modal>
    </div>
  );
}
