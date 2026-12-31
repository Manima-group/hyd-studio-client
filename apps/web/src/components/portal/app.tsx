"use client";

import { Phone } from "lucide-react";
import { useCallback, useEffect, useState, type ReactNode } from "react";

import { PriceSummary, type Totals } from "@/components/price-summary";
import { Brand, LanguageSelect } from "@/components/shell";
import { useToast } from "@/components/toast";
import {
  Button, Check, Empty, ErrorNote, Line, Loading, Metric, Modal, Panel, Progress, StatusTag, Tabs, TextArea, TextField, useAction, useLoad, useUploaded,
} from "@/components/ui";
import { Num, Row, Table } from "@/components/ui/table";
import { ApiError, api, newIdempotencyKey, setCsrf, uploadWithProgress } from "@/lib/api";
import { fmtDate, fmtDateTime, inr, qty } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import { lighterPhoto } from "@/lib/photo";

type MediaRef = { id: string; url: string; thumb_url: string; original_url: string } | null;
type Dashboard = {
  project: { code: string; title: string; status: string; site_address: string | null; start_date: string | null; target_handover: string | null;
    revised_handover: string | null; progress: string; progress_updated_at: string | null };
  manager: { name: string | null; phone: string | null };
  organization: { display_name?: string; phone?: string | null; email?: string | null; logo_url?: string | null };
  stages: { id: string; name: string; planned_start: string | null; planned_end: string | null; milestone_status: string; completion: number }[];
  pending: { decisions: number; quotations: number };
  deadlines: { kind: string; title: string; due: string | null; ref: string; amount?: string }[];
  payments: { contract_value: string; invoiced: string; verified_paid: string; outstanding: string };
  access: { label: string; session_expires_at: string };
};
type QLine = { id: string; group_name: string; description: string; specification: string | null; brand: string | null; dimensions: string | null;
  unit_label?: string; unit: string; quantity: string; rate: string; computed: Record<string, string> };
type Quote = {
  id: string; revision: number; status: string; valid_until: string | null; issued_at: string | null; row_version: number; has_pdf: boolean;
  allowed_actions: ("APPROVE" | "REQUEST_CORRECTION" | "REQUEST_NEW_QUOTATION")[];
  response: { action: string; note: string | null; requested_discount_percent: string | null; created_at: string; staff_reply: string | null } | null;
  snapshot: { number: string; title: string; lines: QLine[]; totals: Totals;
    milestones: { label: string; percent: string | null; amount: string | null; due_note: string | null }[]; terms: string | null;
    schedule?: { label: string; percent: string; amount: string; due_note: string | null }[]; terms_list?: { title: string; body: string }[]; tax_note?: string; intro?: string | null;
    exclusions: string | null; warranty_text: string | null; timeline_text: string | null; notes: string | null; site_label: string | null };
};

async function portalGet<T>(path: string, signal?: AbortSignal) {
  return api.get<T>(`/portal${path}`, signal);
}

// ---------------------------------------------------------------- overview
const DEADLINE_TAB: Record<string, string> = { decision: "decisions", quotation: "quotes", invoice: "payments" };

function Overview({ d, go }: { d: Dashboard; go: (tab: string) => void }) {
  const { t, locale } = useI18n();
  const due = d.project.revised_handover ?? d.project.target_handover;
  const phone = d.manager.phone ?? d.organization.phone;
  return (
    <div className="grid gap-[18px]">
      {(["quotations", "decisions"] as const).map((k) => (d.pending[k] ? (
        <div key={k} className="notice flex flex-wrap items-center gap-2.5">
          <span className="flex-1">{t(k === "quotations" ? "portal.quote_waiting" : "portal.decisions_waiting", { n: d.pending[k] })}</span>
          <Button className="min-h-8 px-2.5 text-xs" onClick={() => go(k === "quotations" ? "quotes" : "decisions")}>{t("portal.open")}</Button>
        </div>) : null))}
      <div className="grid gap-3 sm:grid-cols-3">
        <Metric strong label={t("portal.progress")} value={`${Number(d.project.progress).toFixed(0)}%`}
          hint={d.project.progress_updated_at ? t("portal.updated", { time: fmtDateTime(d.project.progress_updated_at, locale) }) : undefined} />
        <Metric label={t("portal.contract_value")} value={Number(d.payments.contract_value) ? inr(d.payments.contract_value) : "—"} />
        <Metric label={t("portal.expected_handover")} value={fmtDate(due, locale)} />
      </div>
      <Panel title={t("portal.stages")}>
        {d.stages.length === 0 ? <Empty>{t("portal.no_stages")}</Empty> : (
          <ul className="grid gap-2.5">{d.stages.map((s) => (
            <li key={s.id} className="grid grid-cols-[1fr_auto] items-center gap-x-2.5 text-[13px] sm:grid-cols-[minmax(120px,190px)_1fr_46px]">
              <span className="min-w-0 break-words">{s.name}</span>
              <div className="order-last col-span-2 sm:order-none sm:col-span-1"><Progress value={s.completion} label={s.name} /></div>
              <b className="text-right tabular-nums">{s.completion}%</b>
            </li>))}</ul>
        )}
      </Panel>
      <Panel title={t("portal.upcoming")}>
        {d.deadlines.length === 0 ? <Empty>{t("portal.nothing_due")}</Empty> : d.deadlines.map((x) => (
          <Line key={x.kind + x.ref} title={<button type="button" className="text-left hover:underline" onClick={() => go(DEADLINE_TAB[x.kind] ?? "overview")}>{`${t(`portal.kind_${x.kind}`)} · ${x.title}`}</button>} hint={x.due ? fmtDate(x.due, locale) : undefined}
            right={x.amount ? inr(x.amount) : null} />
        ))}
      </Panel>
      <Panel title={t("portal.project_manager")}>
        <div className="flex flex-wrap items-center gap-2.5 text-[13px]">
          <span aria-hidden className="grid size-8 place-items-center rounded-full bg-brand text-[11px] font-bold">{(d.manager.name ?? d.organization.display_name ?? "?").split(" ").slice(0, 2).map((w) => w[0]).join("").toUpperCase()}</span>
          <span className="min-w-0 flex-1">{d.manager.name ?? d.organization.display_name ?? "—"}</span>
          {phone ? <a className="btn-secondary min-h-8 px-2.5 text-xs" href={`tel:${phone.replace(/\s/g, "")}`}><Phone size={14} aria-hidden /> {t("portal.call")}</a> : null}
          <Button variant="secondary" className="min-h-8 px-2.5 text-xs" onClick={() => go("messages")}>{t("portal.message_team")}</Button>
        </div>
      </Panel>
    </div>
  );
}

// ---------------------------------------------------------------- quotation review: exactly three client actions
function QuoteDocument({ q }: { q: Quote }) {
  const { t } = useI18n();
  const s = q.snapshot;
  const groups = Array.from(new Set(s.lines.map((l) => l.group_name)));
  return (
    <div className="grid gap-3 [&>*]:min-w-0">
      {groups.map((g) => (
        <div key={g}>
          <h3 className="mb-1 text-xs font-bold tracking-wide text-muted uppercase">{g}</h3>
          <Table label={g} head={[t("common.description"), t("quote.dimensions"), { label: t("common.quantity"), num: true }, { label: t("common.rate"), num: true }, { label: t("common.amount"), num: true }]}>
            {s.lines.filter((l) => l.group_name === g).map((l) => (
              <Row key={l.id} title={l.description} hint={[l.specification, l.brand].filter(Boolean).join(" · ") || undefined}>
                <td>{l.dimensions ?? "—"}</td><Num>{qty(l.quantity)} {l.unit_label ?? l.unit}</Num><Num>{inr(l.rate)}</Num><Num>{inr(l.computed?.gross)}</Num>
              </Row>
            ))}
          </Table>
        </div>
      ))}
      <PriceSummary totals={s.totals} />
      {s.tax_note ? <p className="muted">{s.tax_note}</p> : null}
      {s.milestones.length ? <div><h3 className="field-label">{t("quote.milestones")}</h3>
        {s.schedule?.length ? s.schedule.map((m, i) => <Line key={i} title={m.label} hint={m.due_note ?? undefined} right={<><b className="tabular-nums">{inr(m.amount)}</b> <span className="muted">{Number(m.percent)}%</span></>} />)
          : s.milestones.map((m, i) => <Line key={i} title={m.label} hint={m.due_note ?? undefined} right={m.percent ? `${Number(m.percent)}%` : inr(m.amount)} />)}</div> : null}
      {s.timeline_text ? <p className="text-[13px]"><b>{t("quote.timeline")}:</b> {s.timeline_text}</p> : null}
      {s.terms_list?.length ? <details><summary className="cursor-pointer text-[13px] font-semibold">{t("quote.terms")}</summary>
        <ul className="mt-1 list-disc pl-5 text-xs">{s.terms_list.map((x, i) => <li key={i} className="whitespace-pre-wrap"><b>{x.title}:</b> {x.body}</li>)}</ul></details> : null}
      {s.terms ? <details><summary className="cursor-pointer text-[13px] font-semibold">{t(s.terms_list?.length ? "quote.terms_more" : "quote.terms")}</summary><p className="mt-1 text-xs whitespace-pre-wrap">{s.terms}</p></details> : null}
      {s.exclusions ? <details><summary className="cursor-pointer text-[13px] font-semibold">{t("quote.exclusions")}</summary><p className="mt-1 text-xs whitespace-pre-wrap">{s.exclusions}</p></details> : null}
      {s.warranty_text ? <details><summary className="cursor-pointer text-[13px] font-semibold">{t("quote.warranty")}</summary><p className="mt-1 text-xs whitespace-pre-wrap">{s.warranty_text}</p></details> : null}
    </div>
  );
}

function RespondDialog({ q, action, onDone }: { q: Quote; action: Quote["allowed_actions"][number]; onDone: () => void }) {
  const { t } = useI18n();
  const { run, busy, fieldErrors } = useAction();
  const [key] = useState(newIdempotencyKey);
  const [note, setNote] = useState("");
  const [confirm, setConfirm] = useState(false);
  const [lines, setLines] = useState<string[]>([]);
  const [proposed, setProposed] = useState("");
  return (
    <form className="grid gap-3" onSubmit={async (e) => {
      e.preventDefault();
      const body = { action, row_version: q.row_version, note: note || null, confirm, referenced_line_ids: lines, proposed_total: proposed || null };
      if (await run(() => api.post(`/portal/quotations/${q.id}/respond`, body, key), t(`portal.done_${action}`))) onDone();
    }}>
      {action === "APPROVE" ? <>
        <p className="text-[13px]">{t("portal.approve_explainer", { number: q.snapshot.number, revision: q.revision, total: inr(q.snapshot.totals.total) })}</p>
        <TextArea label={t("portal.optional_note")} value={note} onChange={(e) => setNote(e.target.value)} />
        <Check label={t("portal.approve_confirm")} checked={confirm} onChange={(e) => setConfirm(e.target.checked)} />
      </> : <>
        <p className="text-[13px]">{t(`portal.explain_${action}`)}</p>
        <TextArea label={t("portal.what_to_change")} required value={note} onChange={(e) => setNote(e.target.value)} error={fieldErrors.note} />
        {action === "REQUEST_CORRECTION" ? <>
          <fieldset>
            <legend className="field-label">{t("portal.which_items")}</legend>
            <div className="grid max-h-48 gap-0.5 overflow-auto rounded-lg border border-line p-2">
              {q.snapshot.lines.map((l) => <Check key={l.id} label={`${l.description} (${inr(l.computed?.total)})`} checked={lines.includes(l.id)}
                onChange={(e) => setLines(e.target.checked ? [...lines, l.id] : lines.filter((x) => x !== l.id))} />)}
            </div>
          </fieldset>
          <TextField label={t("portal.expected_total")} type="number" min="0" step="1" value={proposed} onChange={(e) => setProposed(e.target.value)} hint={t("portal.optional")} />
        </> : null}
      </>}
      <Button type="submit" busy={busy} disabled={action === "APPROVE" && !confirm}>{t(`portal.action_${action}`)}</Button>
    </form>
  );
}

const DISCOUNTS = ["5", "10", "15"];

/** Asking for a discount is a correction request that names a percentage. */
function DiscountDialog({ q, onDone }: { q: Quote; onDone: () => void }) {
  const { t } = useI18n();
  const { run, busy, fieldErrors } = useAction();
  const [key] = useState(newIdempotencyKey);
  const [percent, setPercent] = useState("");
  const [note, setNote] = useState("");
  return (
    <form className="grid gap-3" onSubmit={async (e) => {
      e.preventDefault();
      const body = { action: "REQUEST_CORRECTION", row_version: q.row_version, note: note.trim() || null, requested_discount_percent: percent };
      if (await run(() => api.post(`/portal/quotations/${q.id}/respond`, body, key), t("portal.discount_sent"))) onDone();
    }}>
      <p className="text-[13px]">{t("portal.discount_explain", { total: inr(q.snapshot.totals.total) })}</p>
      <div className="flex gap-2">
        {DISCOUNTS.map((n) => <button key={n} type="button" aria-pressed={percent === n} onClick={() => setPercent(n)}
          className={`min-h-10 flex-1 rounded-lg border text-sm ${percent === n ? "border-ink bg-ink text-white" : "border-line"}`}>{n}%</button>)}
      </div>
      <TextField label={t("portal.discount_percent")} type="number" inputMode="decimal" min="0.5" max="99" step="0.5" required value={percent}
        onChange={(e) => setPercent(e.target.value)} error={fieldErrors.requested_discount_percent} />
      <TextArea label={t("portal.discount_note")} value={note} onChange={(e) => setNote(e.target.value)} />
      <Button type="submit" busy={busy}>{t("portal.discount_send")}</Button>
    </form>
  );
}

function Quotations({ onChange }: { onChange: () => void }) {
  const { t, locale } = useI18n();
  const res = useLoad((s) => portalGet<Quote[]>("/quotations", s), []);
  const [sel, setSel] = useState<string | null>(null);
  const [action, setAction] = useState<Quote["allowed_actions"][number] | null>(null);
  const [discount, setDiscount] = useState(false);
  if (res.error) return <ErrorNote error={res.error} onRetry={res.reload} />;
  if (!res.data) return <Loading />;
  if (res.data.length === 0) return <Panel><Empty>{t("portal.no_quotes")}</Empty></Panel>;
  const q = res.data.find((x) => x.id === sel) ?? res.data[0];
  return (
    <div className="grid gap-[18px]">
      <Panel title={<>{q.snapshot.number} · {t("quote.revision", { n: q.revision })}</>} actions={<>
        <StatusTag status={q.status} />
        {q.has_pdf ? <a className="btn-secondary min-h-8 px-2.5 text-xs" href={`/api/v1/portal/quotations/${q.id}/pdf`} target="_blank" rel="noreferrer">{t("common.pdf")}</a> : null}
      </>}>
        <p className="muted mb-3">{q.snapshot.title}{q.valid_until ? ` · ${t("quote.valid_until")}: ${fmtDate(q.valid_until, locale)}` : ""}</p>
        <QuoteDocument q={q} />
        {q.allowed_actions.includes("REQUEST_CORRECTION") ?
          <Button variant="secondary" className="mt-3 w-full sm:w-auto" onClick={() => setDiscount(true)}>{t("portal.ask_discount")}</Button> : null}
        {q.allowed_actions.length ? (
          <div className="sticky bottom-0 mt-4 grid gap-2 border-t border-line bg-white pt-3 sm:grid-cols-3">
            {q.allowed_actions.map((a) => (
              <Button key={a} variant={a === "APPROVE" ? "primary" : "secondary"} onClick={() => setAction(a)}>{t(`portal.action_${a}`)}</Button>
            ))}
          </div>
        ) : q.response ? (
          <p className="notice mt-4">{t("portal.you_responded", { action: t(`quote_action.${q.response.action}`), time: fmtDateTime(q.response.created_at, locale) })}
            {q.response.requested_discount_percent ? ` · ${t("portal.asked_discount", { n: qty(q.response.requested_discount_percent) })}` : ""}{q.response.note ? ` · ${q.response.note}` : ""}{q.response.staff_reply ? <span className="block">{t("portal.team_reply")}: {q.response.staff_reply}</span> : null}</p>
        ) : null}
      </Panel>
      {res.data.length > 1 ? <Panel title={t("portal.revision_history")}>
        <div className="grid gap-2 sm:grid-cols-3">{res.data.map((x) => (
          <button key={x.id} type="button" onClick={() => setSel(x.id)}
            className={`w-full rounded-lg border p-2 text-left text-xs ${x.id === q.id ? "border-ink" : "border-line"}`}>
            <b>{x.snapshot.number} R{x.revision}</b> · {inr(x.snapshot.totals.total)}<span className="block"><StatusTag status={x.status} /> {fmtDate(x.issued_at, locale)}</span>
          </button>
        ))}</div>
      </Panel> : null}
      <Modal open={action !== null} onClose={() => setAction(null)} title={action ? t(`portal.action_${action}`) : ""}>
        {action ? <RespondDialog q={q} action={action} onDone={() => { setAction(null); res.reload(); onChange(); }} /> : null}
      </Modal>
      <Modal open={discount} onClose={() => setDiscount(false)} title={t("portal.ask_discount")}>
        {discount ? <DiscountDialog q={q} onDone={() => { setDiscount(false); res.reload(); onChange(); }} /> : null}
      </Modal>
    </div>
  );
}

// ---------------------------------------------------------------- payments
function Payments() {
  const { t, locale } = useI18n();
  type Inv = { id: string; number: string; label: string; status: string; invoice_date: string; due_date: string; total: string; paid: string; balance: string;
    overdue: boolean; payment_instructions: string | null; credited: string; credit_notes: { id: string; number: string; note_date: string; total: string; reason: string }[] };
  type Pay = { id: string; amount: string; method: string; paid_on: string; receipt: { id: string; number: string } | null; allocations: { invoice: string; amount: string }[] };
  const res = useLoad((s) => portalGet<{ summary: Dashboard["payments"]; invoices: Inv[]; payments: Pay[] }>("/invoices", s), []);
  if (res.error) return <ErrorNote error={res.error} onRetry={res.reload} />;
  if (!res.data) return <Loading />;
  return (
    <div className="grid gap-4">
      <div className="grid gap-3 sm:grid-cols-3">
        <Metric label={t("portal.invoiced")} value={inr(res.data.summary.invoiced)} />
        <Metric strong label={t("portal.paid")} value={inr(res.data.summary.verified_paid)} />
        <Metric label={t("portal.outstanding")} value={inr(res.data.summary.outstanding)} />
      </div>
      <Panel title={t("finance.invoices")}>
        {res.data.invoices.length === 0 ? <Empty>{t("portal.no_invoices")}</Empty> : res.data.invoices.map((i) => (
          <Line key={i.id} title={`${i.number} · ${i.label}`}
            hint={<>{t("common.due_date")}: {fmtDate(i.due_date, locale)}{i.overdue ? <span className="tag-bad ml-1">{t("status.overdue")}</span> : null}
              {i.payment_instructions ? <span className="block whitespace-pre-wrap">{i.payment_instructions}</span> : null}
              {i.credit_notes.map((c) => <a key={c.id} className="block underline" href={`/api/v1/portal/credit-notes/${c.id}/pdf`} target="_blank" rel="noreferrer">{t("approval_kind.credit_note")} {c.number}: −{inr(c.total)}</a>)}</>}
            right={<div className="text-right">{i.status === "paid" ? <StatusTag status="paid" /> : <b>{inr(i.balance)}</b>}<span className="muted block">{t("common.total")} {inr(i.total)}</span>
              <a className="text-xs underline" href={`/api/v1/portal/invoices/${i.id}/pdf`} target="_blank" rel="noreferrer">{t("common.pdf")}</a></div>} />
        ))}
      </Panel>
      <Panel title={t("portal.payments_received")}>
        {res.data.payments.length === 0 ? <Empty>{t("portal.no_payments")}</Empty> : res.data.payments.map((p) => (
          <Line key={p.id} title={`${inr(p.amount)} · ${t(`method.${p.method}`)}`} hint={`${fmtDate(p.paid_on, locale)} · ${p.allocations.map((a) => `${a.invoice}: ${inr(a.amount)}`).join(", ")}`}
            right={p.receipt ? <a className="btn-secondary min-h-8 px-2.5 text-xs" href={`/api/v1/portal/receipts/${p.receipt.id}/pdf`} target="_blank" rel="noreferrer">{t("finance.receipt")} {p.receipt.number}</a> : null} />
        ))}
        <p className="muted mt-2">{t("portal.payments_note")}</p>
      </Panel>
    </div>
  );
}

// ---------------------------------------------------------------- updates, measurements, documents
function Updates() {
  const { t, locale } = useI18n();
  type U = { id: string; kind: string; title: string | null; body: string | null; published_at: string; media: MediaRef; caption: string | null; mime: string | null; taken_at: string | null };
  const res = useLoad((s) => portalGet<U[]>("/updates", s), []);
  const [view, setView] = useState<U | null>(null);
  if (res.error) return <ErrorNote error={res.error} onRetry={res.reload} />;
  if (!res.data) return <Loading />;
  const photos = res.data.filter((u) => u.media);
  const notes = res.data.filter((u) => !u.media);
  return (
    <div className="grid gap-4">
      <Panel title={t("portal.photos")}>
        {photos.length === 0 ? <Empty>{t("portal.no_photos")}</Empty> : (
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-5">
            {photos.map((u) => (
              <button key={u.id} type="button" className="overflow-hidden rounded-lg border border-line text-left" onClick={() => setView(u)}>
                { }
                <img src={u.media!.thumb_url} alt={u.caption ?? ""} loading="lazy" className="aspect-square w-full object-cover" />
                <span className="block p-1.5 text-[11px]">{u.title ?? u.caption}<span className="muted block">{fmtDate(u.taken_at ?? u.published_at, locale)}</span></span>
              </button>
            ))}
          </div>
        )}
      </Panel>
      {notes.length ? <Panel title={t("portal.updates")}>
        {notes.map((u) => (
          <Line key={u.id} title={u.kind === "progress" ? `${t("portal.progress")}: ${Number(u.body).toFixed(0)}%` : u.title ?? t("portal.update")} hint={<>{u.kind === "progress" ? null : <span className="whitespace-pre-wrap">{u.body}</span>}<span className="block">{fmtDateTime(u.published_at, locale)}</span></>} />
        ))}
      </Panel> : null}
      <Modal open={view !== null} onClose={() => setView(null)} wide title={view?.title ?? view?.caption ?? t("portal.photo")}>
        {view?.media ? <>
          { }
          <img src={view.media.url} alt={view.caption ?? ""} className="max-h-[70vh] w-full object-contain" />
          {view.body ? <p className="mt-2 text-[13px]">{view.body}</p> : null}
          <a className="mt-2 inline-block text-xs underline" href={`${view.media.original_url}?download=true`}>{t("portal.download")}</a>
        </> : null}
      </Modal>
    </div>
  );
}

function Measurements() {
  const { t, locale } = useI18n();
  type L = { room_name: string; floor: string | null; work_type: string; basis: string; measured_area_sqft: string | null; billable_quantity: string; selling_rate?: string; amount?: string; description: string | null };
  const res = useLoad((s) => portalGet<{ published_at: string; snapshot: { lines: L[]; summary?: { selling_total?: string } } } | null>("/measurements", s), []);
  if (res.error) return <ErrorNote error={res.error} onRetry={res.reload} />;
  if (res.loading) return <Loading />;
  if (!res.data) return <Panel><Empty>{t("portal.no_measurements")}</Empty></Panel>;
  const rooms = Array.from(new Set(res.data.snapshot.lines.map((l) => l.room_name)));
  return (
    <Panel title={t("portal.measurements")} actions={<span className="muted">{fmtDateTime(res.data.published_at, locale)}</span>}>
      {rooms.map((r) => (
        <div key={r} className="mb-3">
          <h3 className="mb-1 text-xs font-bold tracking-wide text-muted uppercase">{r}</h3>
          {res.data!.snapshot.lines.filter((l) => l.room_name === r).map((l, i) => (
            <Line key={i} title={t(`work_type.${l.work_type}`)} hint={[l.description, l.measured_area_sqft ? `${qty(l.measured_area_sqft)} ${t("unit.sq_ft")}` : null].filter(Boolean).join(" · ")}
              right={<>{qty(l.billable_quantity)} {t(`unit.${l.basis}`)}{l.amount ? <span className="block">{inr(l.amount)}</span> : null}</>} />
          ))}
        </div>
      ))}
      <p className="muted">{t("portal.measurement_note")}</p>
    </Panel>
  );
}

function Documents() {
  const { t, locale } = useI18n();
  type D = { id: string; title: string; category: string; version: number; created_at: string; mime: string; media: MediaRef };
  const res = useLoad((s) => portalGet<D[]>("/documents", s), []);
  if (res.error) return <ErrorNote error={res.error} onRetry={res.reload} />;
  if (!res.data) return <Loading />;
  return (
    <Panel title={t("portal.documents")}>
      {res.data.length === 0 ? <Empty>{t("portal.no_documents")}</Empty> : res.data.map((d) => (
        <Line key={d.id} title={d.title} hint={`${t(`doc_cat.${d.category}`)} · v${d.version} · ${fmtDate(d.created_at, locale)}`}
          right={d.media ? <a className="btn-secondary min-h-8 px-2.5 text-xs" href={d.media.original_url} target="_blank" rel="noreferrer">{t("portal.open_file")}</a> : null} />
      ))}
    </Panel>
  );
}

// ---------------------------------------------------------------- decisions (design and change orders)
function Decisions({ onChange }: { onChange: () => void }) {
  const { t, locale } = useI18n();
  type Dec = { id: string; kind: string; title: string; description: string | null; due_date: string | null; status: string; response_note: string | null;
    row_version: number; media: MediaRef[]; allowed_actions: string[]; design?: { version: number; notes: string | null };
    change_order: { number: string; kind: string; total_impact: string; net_impact: string; tax_impact: string; schedule_impact_days: number;
      lines: { description: string; unit: string; quantity: string; rate: string }[] } | null };
  const res = useLoad((s) => portalGet<Dec[]>("/decisions", s), []);
  const [open, setOpen] = useState<{ d: Dec; decision: string } | null>(null);
  const [note, setNote] = useState("");
  const [confirm, setConfirm] = useState(false);
  const [key, setKey] = useState(newIdempotencyKey);
  const { run, busy } = useAction();
  if (res.error) return <ErrorNote error={res.error} onRetry={res.reload} />;
  if (!res.data) return <Loading />;
  return (
    <div className="grid gap-4">
      {res.data.length === 0 ? <Panel><Empty>{t("portal.no_decisions")}</Empty></Panel> : res.data.map((d) => (
        <Panel key={d.id} title={d.title} actions={<StatusTag status={d.status} />}>
          {d.description ? <p className="text-[13px] whitespace-pre-wrap">{d.description}</p> : null}
          {d.design?.notes ? <p className="text-[13px] whitespace-pre-wrap">{d.design.notes}</p> : null}
          {d.due_date ? <p className="muted">{t("portal.decide_by", { date: fmtDate(d.due_date, locale) })}</p> : null}
          {d.change_order ? <div className="mt-2 rounded-lg bg-[#f6f6f1] p-3 text-[13px]">
            {d.change_order.lines.map((l, i) => <div key={i} className="flex justify-between gap-2"><span>{l.description} ({qty(l.quantity)} {l.unit})</span><span>{inr(Number(l.rate) * Number(l.quantity))}</span></div>)}
            <div className="mt-1 flex justify-between font-bold"><span>{t("portal.price_change")}</span><span>{d.change_order.kind === "reduction" ? "−" : "+"}{inr(d.change_order.total_impact)}</span></div>
            {d.change_order.schedule_impact_days ? <div>{t("co.schedule_impact", { n: d.change_order.schedule_impact_days })}</div> : null}
          </div> : null}
          {d.media.length ? <div className="mt-2 grid grid-cols-3 gap-2 sm:grid-cols-5">{d.media.filter(Boolean).map((m) => (
            <a key={m!.id} href={m!.original_url} target="_blank" rel="noreferrer">
              { }
              <img src={m!.thumb_url} alt="" className="aspect-square w-full rounded object-cover" onError={(e) => { (e.target as HTMLImageElement).style.display = "none"; }} />
              <span className="text-[11px] underline">{t("portal.open_file")}</span>
            </a>))}</div> : null}
          {d.response_note ? <p className="notice mt-2">{d.response_note}</p> : null}
          {d.allowed_actions.length ? <div className="mt-3 flex flex-wrap gap-2">
            {d.allowed_actions.map((a) => <Button key={a} variant={a === "approve" ? "primary" : "secondary"} onClick={() => { setOpen({ d, decision: a }); setNote(""); setConfirm(false); setKey(newIdempotencyKey()); }}>{t(`portal.decision_${a}`)}</Button>)}
          </div> : null}
        </Panel>
      ))}
      <Modal open={open !== null} onClose={() => setOpen(null)} title={open ? t(`portal.decision_${open.decision}`) : ""}>
        {open ? <form className="grid gap-3" onSubmit={async (e) => {
          e.preventDefault();
          if (await run(() => api.post(`/portal/decisions/${open.d.id}/respond`, { decision: open.decision, note: note || null, row_version: open.d.row_version, confirm }, key), t("portal.response_sent"))) {
            setOpen(null); res.reload(); onChange();
          }
        }}>
          <TextArea label={open.decision === "approve" ? t("portal.optional_note") : t("portal.what_to_change")} required={open.decision !== "approve"} value={note} onChange={(e) => setNote(e.target.value)} />
          {open.decision === "approve" ? <Check label={t("portal.decision_confirm")} checked={confirm} onChange={(e) => setConfirm(e.target.checked)} /> : null}
          <Button type="submit" busy={busy} disabled={open.decision === "approve" && !confirm}>{t("common.submit")}</Button>
        </form> : null}
      </Modal>
    </div>
  );
}

// ---------------------------------------------------------------- messages and reference uploads
function Messages() {
  const { t, locale } = useI18n();
  const toast = useToast();
  type F = { id: string; message: string; status: string; response: string | null; created_at: string; media: MediaRef[] };
  type Up = { id: string; caption: string | null; created_at: string; media: MediaRef };
  const fb = useLoad((s) => portalGet<F[]>("/feedback", s), []);
  const ups = useLoad((s) => portalGet<Up[]>("/uploads", s), []);
  const { run, busy } = useAction();
  const [message, setMessage] = useState("");
  const uploaded = useUploaded();
  const [attach, setAttach] = useState<string[]>([]);
  const [caption, setCaption] = useState("");
  const [pct, setPct] = useState<number | null>(null);
  const upload = async (files: FileList | null) => {
    let done = 0;
    for (const file of Array.from(files ?? [])) {
      const form = new FormData();
      form.set("file", await lighterPhoto(file));
      if (caption) form.set("caption", caption);
      try {
        const r = await uploadWithProgress<{ id: string }>("/portal/uploads", form, setPct);
        setAttach((a) => [...a, r.id]);
        done += 1;
      } catch (e) {
        toast.error(e);
      }
    }
    uploaded(done, files?.length ?? 0);
    setPct(null);
    setCaption("");
    ups.reload();
  };
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <Panel title={t("portal.message_team")}>
        {!fb.data ? <Loading /> : fb.data.length ? (
          <ol className="grid max-h-96 gap-2 overflow-y-auto">{[...fb.data].reverse().map((f) => (
            <li key={f.id} className="grid gap-2 text-[13px]">
              <div className="max-w-[80%] justify-self-end rounded-xl bg-[#fdf3d0] px-3 py-2 whitespace-pre-wrap">{f.message}<small className="muted block">{fmtDateTime(f.created_at, locale)}</small></div>
              {f.response ? <div className="max-w-[80%] justify-self-start rounded-xl bg-[#f0f1eb] px-3 py-2 whitespace-pre-wrap">{f.response}<small className="muted block">{t("portal.team_reply")}</small></div> : null}
            </li>))}</ol>
        ) : null}
        <form className="mt-3 grid gap-3" onSubmit={async (e) => {
          e.preventDefault();
          if (await run(() => api.post("/portal/feedback", { message, media_ids: attach }), t("portal.message_sent"))) { setMessage(""); setAttach([]); fb.reload(); }
        }}>
          <TextArea label={t("portal.your_message")} required value={message} onChange={(e) => setMessage(e.target.value)} />
          {attach.length ? <p className="muted">{t("tasks.photos_attached", { n: attach.length })}</p> : null}
          <Button type="submit" busy={busy} className="justify-self-start">{t("portal.send")}</Button>
        </form>
      </Panel>
      <Panel title={t("portal.reference_photos")}>
        <p className="muted mb-2">{t("portal.reference_hint")}</p>
        <div className="grid gap-2 sm:grid-cols-[1fr_auto] sm:items-end">
          <TextField label={t("media.caption")} value={caption} onChange={(e) => setCaption(e.target.value)} />
          <label className="btn-primary cursor-pointer">
            {pct !== null ? t("media.uploading", { pct }) : t("portal.add_photos")}
            <input type="file" accept="image/*" multiple className="sr-only" onChange={(e) => void upload(e.target.files)} />
          </label>
        </div>
        <div className="mt-3 grid grid-cols-3 gap-2">
          {(ups.data ?? []).map((u) => u.media ? (
            <a key={u.id} href={u.media.original_url} target="_blank" rel="noreferrer">
              { }
              <img src={u.media.thumb_url} alt={u.caption ?? ""} className="aspect-square w-full rounded object-cover" />
            </a>) : null)}
        </div>
      </Panel>
    </div>
  );
}

// ---------------------------------------------------------------- handover, warranty, service
function Handover({ onChange, part }: { onChange: () => void; part: "handover" | "service" }) {
  const { t, locale } = useI18n();
  type H = { project_status: string; checklist: { label: string; done: boolean; waived: boolean }[]; finalized: boolean; package: MediaRef; can_accept: boolean;
    accepted_at: string | null; warranty: { id: string; title: string; coverage: string | null; start_date: string; end_date: string; care_instructions: string | null }[] };
  type T = { id: string; number: string; title: string; description: string | null; status: string; scheduled_for: string | null; resolution: string | null; chargeable: boolean; charge_amount: string | null; created_at: string };
  const res = useLoad((s) => portalGet<H>("/handover", s), []);
  const tickets = useLoad((s) => portalGet<T[]>("/tickets", s), []);
  const { run, busy } = useAction();
  const [confirm, setConfirm] = useState(false);
  const [note, setNote] = useState("");
  const [ticket, setTicket] = useState({ title: "", description: "", warranty_item_id: "" });
  if (res.error) return <ErrorNote error={res.error} onRetry={res.reload} />;
  if (!res.data) return <Loading />;
  const h = res.data;
  const handedOver = ["handed_over", "archived"].includes(h.project_status);
  return (
    <div className="grid gap-[18px]">
      {part === "handover" ? <Panel title={t("portal.handover")}>
        {h.checklist.length === 0 ? <Empty>{t("portal.handover_later")}</Empty> : h.checklist.map((i, n) => (
          <Line key={n} title={i.label} right={<span className={i.done ? "tag-ok" : i.waived ? "tag-info" : "tag-gray"}>{i.done ? t("status.done") : i.waived ? t("quality.waived") : t("status.pending")}</span>} />
        ))}
        {h.accepted_at ? <p className="notice mt-2">{t("portal.you_accepted", { time: fmtDateTime(h.accepted_at, locale) })}</p> : null}
        {h.package ? <a className="btn-secondary mt-2" href={h.package.original_url} target="_blank" rel="noreferrer">{t("portal.handover_document")}</a> : null}
        {h.can_accept ? <form className="mt-3 grid gap-2 border-t border-line pt-3" onSubmit={async (e) => {
          e.preventDefault();
          if (await run(() => api.post("/portal/handover/accept", { confirm, note: note || null }), t("portal.handover_accepted"))) { res.reload(); onChange(); }
        }}>
          <TextArea label={t("portal.optional_note")} value={note} onChange={(e) => setNote(e.target.value)} />
          <Check label={t("portal.handover_confirm")} checked={confirm} onChange={(e) => setConfirm(e.target.checked)} />
          <Button type="submit" busy={busy} disabled={!confirm}>{t("portal.accept_handover")}</Button>
        </form> : null}
      </Panel> : null}
      {part === "service" ? <>
        <Panel title={t("quality.warranty")}>
          {h.warranty.length === 0 ? <Empty>{t("portal.no_warranty")}</Empty> : h.warranty.map((w) => (
            <Line key={w.id} title={w.title} hint={<>{fmtDate(w.start_date, locale)} – {fmtDate(w.end_date, locale)}{w.coverage ? <span className="block">{w.coverage}</span> : null}
              {w.care_instructions ? <details><summary className="cursor-pointer">{t("quality.care")}</summary><span className="whitespace-pre-wrap">{w.care_instructions}</span></details> : null}</>} />
          ))}
        </Panel>
        <Panel title={t("quality.service_requests")}>
          {(tickets.data ?? []).map((x) => (
            <Line key={x.id} title={`${x.number} · ${x.title}`} hint={<>{fmtDate(x.created_at, locale)}{x.scheduled_for ? ` · ${t("service.visit")}: ${fmtDateTime(x.scheduled_for, locale)}` : ""}
              {x.resolution ? <span className="block">{x.resolution}</span> : null}{x.chargeable ? <span className="block">{t("service.charge")}: {inr(x.charge_amount)}</span> : null}</>}
              right={<StatusTag status={x.status} />} />
          ))}
          {handedOver ? <form className="mt-3 grid gap-2 border-t border-line pt-3" onSubmit={async (e) => {
            e.preventDefault();
            if (await run(() => api.post("/portal/tickets", { title: ticket.title, description: ticket.description || null, warranty_item_id: ticket.warranty_item_id || null }), t("portal.request_sent"))) {
              setTicket({ title: "", description: "", warranty_item_id: "" }); tickets.reload();
            }
          }}>
            <TextField label={t("portal.issue_title")} required value={ticket.title} onChange={(e) => setTicket({ ...ticket, title: e.target.value })} />
            <TextArea label={t("common.description")} value={ticket.description} onChange={(e) => setTicket({ ...ticket, description: e.target.value })} />
            {h.warranty.length ? <label className="grid gap-1 text-[13px]"><span className="field-label">{t("portal.related_warranty")}</span>
              <select className="input" value={ticket.warranty_item_id} onChange={(e) => setTicket({ ...ticket, warranty_item_id: e.target.value })}>
                <option value="">{t("common.none")}</option>{h.warranty.map((w) => <option key={w.id} value={w.id}>{w.title}</option>)}
              </select></label> : null}
            <Button type="submit" busy={busy}>{t("portal.raise_request")}</Button>
          </form> : <p className="muted">{t("portal.service_after_handover")}</p>}
        </Panel>
      </> : null}
    </div>
  );
}

// ---------------------------------------------------------------- shell
const TABS = ["overview", "quotes", "decisions", "measurements", "updates", "payments", "documents", "messages", "handover", "service"] as const;

export function PortalApp() {
  const { t } = useI18n();
  const [state, setState] = useState<"loading" | "ready" | "signed_out">("loading");
  const [tab, setTab] = useState<(typeof TABS)[number]>("overview");
  const [dash, setDash] = useState<Dashboard | null>(null);
  const [error, setError] = useState<unknown>(null);

  const load = useCallback(async () => {
    try {
      const s = await api.get<{ csrf_token: string }>("/portal/session");
      setCsrf(s.csrf_token, "portal");
      setDash(await portalGet<Dashboard>("/project"));
      setState("ready");
    } catch (e) {
      if (e instanceof ApiError && (e.status === 401 || e.status === 403)) setState("signed_out");
      else { setError(e); setState("ready"); }
    }
  }, []);
  // eslint-disable-next-line react-hooks/set-state-in-effect -- loads the portal data once on mount
  useEffect(() => { void load(); }, [load]);

  const signOut = async () => {
    try { await api.post("/portal/logout"); } finally { setState("signed_out"); setDash(null); }
  };

  let body: ReactNode;
  if (state === "loading") body = <Loading />;
  else if (state === "signed_out") body = <Panel><p className="text-[15px] font-semibold">{t("portal.signed_out")}</p><p className="muted mt-1">{t("portal.use_link")}</p></Panel>;
  else if (error || !dash) body = <ErrorNote error={error} onRetry={() => void load()} />;
  else body = (
    <>
      <Tabs tabs={TABS.map((x) => ({ id: x, label: t(`portal.tab_${x}`), count: x === "quotes" ? dash.pending.quotations : x === "decisions" ? dash.pending.decisions : 0 }))} active={tab} onChange={(x) => setTab(x as (typeof TABS)[number])} />
      {tab === "overview" ? <Overview d={dash} go={(x) => setTab(x as (typeof TABS)[number])} /> : null}
      {tab === "quotes" ? <Quotations onChange={() => void load()} /> : null}
      {tab === "payments" ? <Payments /> : null}
      {tab === "updates" ? <Updates /> : null}
      {tab === "decisions" ? <Decisions onChange={() => void load()} /> : null}
      {tab === "measurements" ? <Measurements /> : null}
      {tab === "documents" ? <Documents /> : null}
      {tab === "messages" ? <Messages /> : null}
      {tab === "handover" || tab === "service" ? <Handover key={tab} part={tab} onChange={() => void load()} /> : null}
    </>
  );

  return (
    <div className="min-h-dvh bg-canvas">
      <header className="no-print sticky top-0 z-10 flex flex-wrap items-center justify-between gap-x-3 gap-y-2 bg-sidebar sm:flex-nowrap px-4 py-3 text-white">
        <div className="flex items-center gap-3">
          {dash?.organization.logo_url ? <img src={dash.organization.logo_url} alt="" className="h-8 rounded bg-white p-0.5" /> : <Brand compact />}
          {dash?.organization.display_name ? <span className="hidden text-sm text-[#c8cbbf] sm:inline">{dash.organization.display_name}</span> : null}
        </div>
        {dash ? <div className="order-last w-full min-w-0 text-[13px] leading-tight sm:order-none sm:ml-auto sm:w-auto sm:text-right"><b className="block truncate">{dash.project.title}</b><span className="text-[11px] text-[#c8cbbf]">{dash.project.code}</span></div> : null}
        <div className="flex shrink-0 items-center gap-3">
          <LanguageSelect className="[&>span]:hidden sm:[&>span]:inline [&>span]:text-[#c0c3b8]" />
          {state === "ready" ? <button type="button" className="min-h-9 text-xs whitespace-nowrap underline" onClick={() => void signOut()}>{t("portal.sign_out")}</button> : null}
        </div>
      </header>
      <main className="mx-auto grid max-w-[920px] gap-4 p-4">{body}</main>
    </div>
  );
}
