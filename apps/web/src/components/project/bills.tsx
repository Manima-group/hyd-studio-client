"use client";

import { useEffect, useState } from "react";

import { ActionButton, ACTIONS_ROW, clean, useForm, type Room, type TabProps } from "@/components/project/common";
import { METHODS } from "@/components/project/finance";
import type { Vendor } from "@/components/project/materials";
import { ViewButton } from "@/components/review-sheet";
import {
  Button, Empty, ErrorNote, Line, Loading, Modal, Panel, SelectField, StatusTag, TextArea, TextField, useAction, useLoad,
} from "@/components/ui";
import { api, uploadWithProgress } from "@/lib/api";
import { fmtDate, inr, todayISO } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import { useSession } from "@/lib/session";

export const BILL_CATEGORIES = ["material", "labour", "transport", "equipment", "consumables", "services", "other"];
type Field = { value: string | null; confidence: string; source?: string };
type Extraction = { fields?: Record<string, Field>; checks?: string[] };
export type Bill = {
  id: string; project_id: string; vendor_id: string | null; vendor_name: string | null; bill_number: string | null; bill_date: string | null;
  subtotal: string | null; tax_amount: string | null; amount: string | null; paid_amount: string; category: string | null; room_id: string | null;
  po_id: string | null; notes: string | null; status: string; original_media_id: string | null; duplicate_flags: string[];
  return_reason: string | null; reversal_reason: string | null; submitted_by: string | null; extraction: Extraction | null; row_version: number;
};
type Job = { id: string; status: string; fields: Extraction; error: string | null };

function Original({ mediaId }: { mediaId: string }) {
  const { t } = useI18n();
  const [failed, setFailed] = useState(false);
  const url = `/api/v1/media/${mediaId}/file`;
  return (
    <div className="rounded-lg border border-line bg-[#f6f6f1] p-2">
      {!failed ? (
         
        <img src={`${url}?variant=web`} alt={t("bills.original")} className="max-h-[60vh] w-full object-contain" onError={() => setFailed(true)} />
      ) : <p className="muted p-4 text-center">{t("bills.preview_unavailable")}</p>}
      <a className="mt-2 inline-block text-xs underline" href={url} target="_blank" rel="noreferrer">{t("bills.open_original")}</a>
    </div>
  );
}

function Confidence({ f }: { f?: Field }) {
  const { t } = useI18n();
  if (!f) return null;
  const tone = f.confidence === "high" ? "tag-ok" : f.confidence === "medium" ? "tag-info" : f.confidence === "low" ? "tag-warn" : "tag-gray";
  return <span className={`${tone} ml-1`}>{t(`confidence.${f.confidence}`)}</span>;
}

/** Side-by-side review: the original on the left, the editable fields on the right. Extraction only suggests values. */
function BillEditor({ bill, vendors, rooms, onDone }: { bill: Bill; vendors: Vendor[]; rooms: Room[]; onDone: () => void }) {
  const { t } = useI18n();
  const { run, busy, fieldErrors } = useAction();
  const [ext, setExt] = useState<Extraction | null>(bill.extraction);
  const [job, setJob] = useState<Job | null>(null);
  const [f, set, setF] = useForm({
    vendor_id: bill.vendor_id ?? "", vendor_name: bill.vendor_name ?? "", bill_number: bill.bill_number ?? "", bill_date: bill.bill_date ?? "",
    subtotal: bill.subtotal ?? "", tax_amount: bill.tax_amount ?? "", amount: bill.amount ?? "", category: bill.category ?? "",
    room_id: bill.room_id ?? "", notes: bill.notes ?? "",
  });
  useEffect(() => {
    if (!job || ["done", "failed"].includes(job.status)) return;
    const h = setTimeout(async () => {
      const next = await api.get<Job>(`/extraction-jobs/${job.id}`);
      setJob(next);
      if (next.status === "done") setExt(next.fields);
    }, 1500);
    return () => clearTimeout(h);
  }, [job]);
  const applySuggestions = () => {
    const x = ext?.fields ?? {};
    setF({
      ...f, vendor_name: f.vendor_name || x.vendor?.value || "", bill_number: f.bill_number || x.bill_number?.value || "",
      bill_date: f.bill_date || x.bill_date?.value || "", subtotal: f.subtotal || x.subtotal?.value || "", tax_amount: f.tax_amount || x.tax?.value || "",
      amount: f.amount || x.total?.value || "",
    });
  };
  const upload = async (file: File | undefined) => {
    if (!file) return;
    const form = new FormData();
    form.set("file", file);
    if (await run(() => uploadWithProgress(`/bills/${bill.id}/original`, form), t("bills.original_uploaded"))) onDone();
  };
  const x = ext?.fields ?? {};
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <div className="grid content-start gap-2">
        {bill.original_media_id ? <Original mediaId={bill.original_media_id} /> : <Empty>{t("bills.no_original")}</Empty>}
        <label className="btn-secondary min-h-8 cursor-pointer px-2.5 text-xs">
          {bill.original_media_id ? t("bills.replace_original") : t("bills.upload_original")}
          <input type="file" className="sr-only" accept="image/*,application/pdf" capture="environment" onChange={(e) => void upload(e.target.files?.[0])} />
        </label>
        {bill.original_media_id ? <Button variant="secondary" busy={busy || (job !== null && !["done", "failed"].includes(job.status))} onClick={async () => {
          const j = await run(() => api.post<Job>(`/bills/${bill.id}/extract`));
          if (j) { setJob(j); if (j.status === "done") setExt(j.fields); }
        }}>{t("bills.read_bill")}</Button> : null}
        {job ? <p className="muted" role="status">{t(`job.${job.status}`)}{job.error ? ` · ${job.error}` : ""}</p> : null}
        {ext?.fields && Object.keys(ext.fields).length ? (
          <div className="rounded-lg border border-line p-2 text-xs">
            <p className="mb-1 font-semibold">{t("bills.suggestions")}</p>
            {Object.entries(ext.fields).map(([k, v]) => <div key={k}>{t(`bills.f_${k}`)}: {v.value ?? "—"} <Confidence f={v} /></div>)}
            {ext.checks?.length ? <ul className="mt-1 list-disc pl-4 text-warn">{ext.checks.map((c) => <li key={c}>{c}</li>)}</ul> : null}
            <Button variant="ghost" className="mt-1 min-h-8 px-2 text-xs" onClick={applySuggestions}>{t("bills.use_suggestions")}</Button>
            <p className="muted mt-1">{t("bills.suggestion_note")}</p>
          </div>
        ) : null}
      </div>
      <form className="grid content-start gap-3 sm:grid-cols-2" onSubmit={async (e) => {
        e.preventDefault();
        if (await run(() => api.patch(`/bills/${bill.id}`, clean(f)), t("common.saved"))) onDone();
      }}>
        <SelectField label={t("materials.vendor")} value={f.vendor_id} onChange={set("vendor_id")} placeholder={t("bills.vendor_not_listed")}
          options={vendors.map((v) => ({ value: v.id, label: v.name }))} />
        <TextField label={<>{t("bills.vendor_name")}<Confidence f={x.vendor} /></>} value={f.vendor_name} onChange={set("vendor_name")} />
        <TextField label={t("bills.f_bill_number")} value={f.bill_number} onChange={set("bill_number")} />
        <TextField label={t("bills.f_bill_date")} type="date" value={f.bill_date} onChange={set("bill_date")} error={fieldErrors.bill_date} />
        <TextField label={t("bills.f_subtotal")} type="number" min="0" step="0.01" value={f.subtotal} onChange={set("subtotal")} />
        <TextField label={t("bills.f_tax")} type="number" min="0" step="0.01" value={f.tax_amount} onChange={set("tax_amount")} />
        <TextField label={t("bills.f_total")} type="number" min="0.01" step="0.01" value={f.amount} onChange={set("amount")} error={fieldErrors.amount} />
        <SelectField label={t("bills.category")} value={f.category} onChange={set("category")} placeholder={t("common.choose")}
          options={BILL_CATEGORIES.map((c) => ({ value: c, label: t(`bill_cat.${c}`) }))} />
        <SelectField label={t("tasks.room")} value={f.room_id} onChange={set("room_id")} placeholder={t("common.none")} options={rooms.map((r) => ({ value: r.id, label: r.name }))} />
        <TextArea className="sm:col-span-2" label={t("common.notes")} value={f.notes} onChange={set("notes")} />
        <Button type="submit" busy={busy} className="sm:col-span-2">{t("common.save")}</Button>
      </form>
    </div>
  );
}

function PayBill({ bill, onDone }: { bill: Bill; onDone: () => void }) {
  const { t } = useI18n();
  const { run, busy } = useAction();
  const due = (Number(bill.amount ?? 0) - Number(bill.paid_amount)).toFixed(2);
  const [f, set] = useForm({ amount: due, method: "bank_transfer", reference: "", paid_on: todayISO() });
  return (
    <form className="grid gap-3 sm:grid-cols-2" onSubmit={async (e) => {
      e.preventDefault();
      if (await run(() => api.post(`/projects/${bill.project_id}/vendor-payments`, { ...clean(f), bill_id: bill.id, vendor_id: bill.vendor_id }), t("bills.paid"))) onDone();
    }}>
      <TextField label={t("common.amount")} type="number" min="0.01" max={due} step="0.01" required value={f.amount} onChange={set("amount")} />
      <SelectField label={t("finance.method")} value={f.method} onChange={set("method")} options={METHODS.map((m) => ({ value: m, label: t(`method.${m}`) }))} />
      <TextField label={t("finance.reference")} value={f.reference} onChange={set("reference")} />
      <TextField label={t("finance.paid_on")} type="date" required value={f.paid_on} onChange={set("paid_on")} />
      <Button type="submit" busy={busy} className="sm:col-span-2">{t("bills.record_payment")}</Button>
    </form>
  );
}

export function BillsTab({ project, reload }: TabProps) {
  const { t, locale } = useI18n();
  const { can, me } = useSession();
  const { run, busy } = useAction();
  const [status, setStatus] = useState("");
  const list = useLoad((s) => api.get<Bill[]>(`/projects/${project.id}/bills${status ? `?status=${status}` : ""}`, s), [project.id, status]);
  const vendors = useLoad((s) => api.get<Vendor[]>("/vendors", s).catch(() => []), []);
  const rooms = useLoad((s) => api.get<Room[]>(`/projects/${project.id}/rooms`, s).catch(() => []), [project.id]);
  const [editing, setEditing] = useState<Bill | null>(null);
  const [paying, setPaying] = useState<Bill | null>(null);
  const done = () => { list.reload(); reload(); };
  return (
    <div className="grid gap-4">
      <Panel title={t("bills.title")} actions={<>
        <SelectField className="w-44" label={t("common.status")} value={status} onChange={(e) => setStatus(e.target.value)} placeholder={t("common.all")}
          options={["draft", "submitted", "project_verified", "accounts_reviewed", "approved", "partially_paid", "paid", "returned", "rejected", "reversed"].map((s) => ({ value: s, label: t(`status.${s}`) }))} />
        {can("bills.submit", project.id) ? <Button className="self-end" busy={busy} onClick={async () => {
          const b = await run(() => api.post<Bill>(`/projects/${project.id}/bills`, {}));
          if (b) { setEditing(b); list.reload(); }
        }}>{t("bills.new")}</Button> : null}
      </>}>
        <p className="muted mb-2">{t("bills.flow_hint")}</p>
        {list.error ? <ErrorNote error={list.error} /> : !list.data ? <Loading /> : list.data.length === 0 ? <Empty>{t("bills.none")}</Empty> : list.data.map((b) => {
          const mine = b.submitted_by === me?.id;
          return (
            <Line key={b.id} item={b.id} title={<>{b.vendor_name ?? t("bills.unnamed_vendor")} · {b.bill_number ?? "—"} · {b.amount ? inr(b.amount) : "—"}</>}
              hint={<>
                {fmtDate(b.bill_date, locale)}{b.category ? ` · ${t(`bill_cat.${b.category}`)}` : ""}{Number(b.paid_amount) ? ` · ${t("finance.paid")} ${inr(b.paid_amount)}` : ""}
                {b.duplicate_flags?.length ? <span className="tag-warn ml-1">{t("bills.possible_duplicate")}</span> : null}
                {b.return_reason && b.status === "returned" ? <span className="block text-bad">{b.return_reason}</span> : null}
                {b.reversal_reason ? <span className="block">{b.reversal_reason}</span> : null}
              </>}
              right={<div className={ACTIONS_ROW}>
                <StatusTag status={b.status} />
                <ViewButton of={{ kind: "bill", id: b.id }} />
                {["draft", "returned"].includes(b.status) && (mine || can("bills.review", project.id)) ?
                  <Button variant="secondary" className="min-h-8 px-2.5 text-xs" onClick={() => setEditing(b)}>{t("common.edit")}</Button> : null}
                {["draft", "returned"].includes(b.status) && mine ? <ActionButton path={`/bills/${b.id}/submit`} check={{ kind: "bill", id: b.id }} label={t("common.submit")} variant="primary" onDone={done} /> : null}
                {b.status === "submitted" && can("bills.verify", project.id) && !mine ? <ActionButton path={`/bills/${b.id}/verify`} check={{ kind: "bill", id: b.id }} label={t("bills.verify_site")} variant="primary" onDone={done} /> : null}
                {b.status === "project_verified" && can("bills.review", project.id) && !mine ? <ActionButton path={`/bills/${b.id}/review`} check={{ kind: "bill", id: b.id }} label={t("bills.review_accounts")} variant="primary" onDone={done} /> : null}
                {b.status === "accounts_reviewed" && can("bills.approve", project.id) && !mine ? <>
                  <ActionButton path={`/bills/${b.id}/approve`} check={{ kind: "bill", id: b.id }} label={t("common.approve")} variant="primary" onDone={done} />
                  <ActionButton path={`/bills/${b.id}/reject`} label={t("common.reject")} reason={t("common.reason")} variant="ghost" onDone={done} />
                </> : null}
                {["submitted", "project_verified", "accounts_reviewed"].includes(b.status) && (can("bills.verify", project.id) || can("bills.review", project.id) || can("bills.approve", project.id)) && !mine ?
                  <ActionButton path={`/bills/${b.id}/return`} label={t("common.return")} reason={t("common.reason")} variant="ghost" onDone={done} /> : null}
                {["approved", "partially_paid"].includes(b.status) && can("vendorpayments.manage", project.id) ?
                  <Button className="min-h-8 px-2.5 text-xs" onClick={() => setPaying(b)}>{t("bills.pay")}</Button> : null}
                {["approved", "partially_paid", "paid"].includes(b.status) && can("bills.approve", project.id) ?
                  <ActionButton path={`/bills/${b.id}/reverse`} label={t("finance.reverse")} reason={t("common.reason")} variant="ghost" onDone={done} /> : null}
                {b.original_media_id ? <a className="btn-ghost min-h-8 px-2 text-xs" href={`/api/v1/media/${b.original_media_id}/file`} target="_blank" rel="noreferrer">{t("bills.original")}</a> : null}
              </div>} />
          );
        })}
      </Panel>
      <Modal open={editing !== null} onClose={() => { setEditing(null); list.reload(); }} title={t("bills.edit")} wide>
        {editing ? <BillEditor key={editing.id + editing.row_version} bill={editing} vendors={vendors.data ?? []} rooms={rooms.data ?? []}
          onDone={async () => { const b = await api.get<Bill[]>(`/projects/${project.id}/bills`); setEditing(b.find((x) => x.id === editing.id) ?? null); list.reload(); }} /> : null}
      </Modal>
      <Modal open={paying !== null} onClose={() => setPaying(null)} title={t("bills.pay")}>
        {paying ? <PayBill bill={paying} onDone={() => { setPaying(null); done(); }} /> : null}
      </Modal>
    </div>
  );
}
