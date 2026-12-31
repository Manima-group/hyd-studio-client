"use client";

import { Plus, Receipt } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";

import { ActionButton, ACTIONS_ROW, clean, useForm, type Room, type TabProps } from "@/components/project/common";
import { METHODS } from "@/components/project/finance";
import type { Vendor } from "@/components/project/materials";
import { useMyProjects } from "@/components/project/my-projects";
import { ViewButton } from "@/components/review-sheet";
import {
  Button, Empty, ErrorNote, Loading, Modal, Panel, SelectField, StatusTag, TextArea, TextField, useAction, useLoad,
} from "@/components/ui";
import { Chain, Num, Row, Table } from "@/components/ui/table";
import { api, uploadWithProgress } from "@/lib/api";
import { fmtDate, inr, todayISO } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import { resolveLink } from "@/lib/links";
import { useSession } from "@/lib/session";

export const BILL_CATEGORIES = ["material", "labour", "transport", "equipment", "consumables", "services", "other"];
type Field = { value: string | null; confidence: string; source?: string };
type Extraction = { fields?: Record<string, Field>; checks?: string[] };
export type Bill = {
  id: string; project_id: string; vendor_id: string | null; vendor_name: string | null; bill_number: string | null; bill_date: string | null;
  subtotal: string | null; tax_amount: string | null; amount: string | null; paid_amount: string; category: string | null; room_id: string | null;
  po_id: string | null; notes: string | null; status: string; original_media_id: string | null; duplicate_flags: string[];
  return_reason: string | null; reversal_reason: string | null; submitted_by: string | null; extraction: Extraction | null; row_version: number; project_code?: string; project_title?: string; submitter_name?: string | null;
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

const BILL_STEPS = ["submitted", "project_verified", "accounts_reviewed", "approved", "paid"];
/** Whose turn it is on a bill that the signed-in person cannot move on. */
const BILL_NEXT: Record<string, string> = { submitted: "manager", project_verified: "accounts", accounts_reviewed: "owner", approved: "accounts", partially_paid: "accounts" };

function BillActions({ b, onDone, onEdit, onPay }: { b: Bill; onDone: () => void; onEdit: () => void; onPay: () => void }) {
  const { t } = useI18n();
  const { can, me } = useSession();
  const mine = b.submitted_by === me?.id;
  const may = (perm: string) => can(perm, b.project_id);
  const sheet = { kind: "bill", id: b.id };
  const step = (path: string, label: string) => <ActionButton path={`/bills/${b.id}/${path}`} check={sheet} label={label} variant="primary" onDone={onDone} />;
  const forward = mine ? null : b.status === "submitted" && may("bills.verify") ? step("verify", t("bills.verify_site"))
    : b.status === "project_verified" && may("bills.review") ? step("review", t("bills.review_accounts"))
      : b.status === "accounts_reviewed" && may("bills.approve") ? step("approve", t("common.approve")) : null;
  const pay = ["approved", "partially_paid"].includes(b.status) && may("vendorpayments.manage");
  return (
    <div className={ACTIONS_ROW}>
      <ViewButton of={sheet} name={b.bill_number ?? b.vendor_name ?? undefined} />
      {["draft", "returned"].includes(b.status) && (mine || may("bills.review")) ?
        <Button variant="secondary" className="min-h-8 px-2.5 text-xs" onClick={onEdit}>{t("common.edit")}</Button> : null}
      {["draft", "returned"].includes(b.status) && mine ? step("submit", t("common.submit")) : null}
      {forward}
      {forward && b.status === "accounts_reviewed" ? <ActionButton path={`/bills/${b.id}/reject`} label={t("common.reject")} reason={t("common.reason")} variant="ghost" onDone={onDone} /> : null}
      {forward ? <ActionButton path={`/bills/${b.id}/return`} label={t("common.return")} reason={t("common.reason")} variant="secondary" onDone={onDone} /> : null}
      {pay ? <Button className="min-h-8 px-2.5 text-xs" onClick={onPay}>{t("bills.pay")}</Button> : null}
      {["approved", "partially_paid", "paid"].includes(b.status) && may("bills.approve") ?
        <ActionButton path={`/bills/${b.id}/reverse`} label={t("finance.reverse")} reason={t("common.reason")} variant="ghost" onDone={onDone} /> : null}
      {!forward && !pay && BILL_NEXT[b.status] ? <span className="muted">{t("common.next_role", { role: t(`role.${BILL_NEXT[b.status]}`) })}{mine ? ` · ${t("bills.not_own")}` : ""}</span> : null}
    </div>
  );
}

/** Bills with the checks behind and ahead of them. Editing and paying open here, wherever the table is shown. */
export function BillsTable({ bills, onDone, showProject }: { bills: Bill[]; onDone: () => void; showProject?: boolean }) {
  const { t, locale } = useI18n();
  const [editing, setEditing] = useState<Bill | null>(null);
  const [paying, setPaying] = useState<Bill | null>(null);
  return (
    <>
      <Table label={t("bills.title")} head={[t("bills.bill"), t("materials.vendor"), { label: t("common.amount"), num: true }, t("projects.progress"), ""]}>
        {bills.map((b) => (
          <Row key={b.id} item={b.id}
            title={showProject ? <Link className="hover:underline" href={resolveLink(`/bills/${b.id}`, b.project_id)}>{b.bill_number ?? t("bills.no_number")}</Link> : b.bill_number ?? t("bills.no_number")}
            hint={<>{[b.notes ?? (b.category ? t(`bill_cat.${b.category}`) : null), showProject ? b.project_title : null, b.bill_date ? fmtDate(b.bill_date, locale) : null].filter(Boolean).join(" · ")}
              {b.duplicate_flags?.length ? <span className="tag-warn ml-1 whitespace-normal">{t("bills.possible_duplicate")}</span> : null}
              {b.return_reason && b.status === "returned" ? <span className="block text-bad">{b.return_reason}</span> : null}
              {b.reversal_reason ? <span className="block">{b.reversal_reason}</span> : null}</>}>
            <td>{b.vendor_name ?? t("bills.unnamed_vendor")}</td>
            <Num>{b.amount ? inr(b.amount) : "—"}{Number(b.paid_amount) ? <span className="block text-[11.5px] text-muted">{t("finance.paid")} {inr(b.paid_amount)}</span> : null}</Num>
            <td>{b.status === "partially_paid" ? <Chain steps={BILL_STEPS} at="approved" /> : BILL_STEPS.includes(b.status) ? <Chain steps={BILL_STEPS} at={b.status} /> : <StatusTag status={b.status} />}</td>
            <td><BillActions b={b} onDone={onDone} onEdit={() => setEditing(b)} onPay={() => setPaying(b)} /></td>
          </Row>
        ))}
      </Table>
      <BillDialog bill={editing} onClose={() => { setEditing(null); onDone(); }} />
      <Modal open={paying !== null} onClose={() => setPaying(null)} title={t("bills.pay")}>
        {paying ? <PayBill bill={paying} onDone={() => { setPaying(null); onDone(); }} /> : null}
      </Modal>
    </>
  );
}

/** The photo of the bill beside its fields. The person who made the bill can send it from here. */
function BillDialog({ bill: opened, onClose }: { bill: Bill | null; onClose: () => void }) {
  const { t } = useI18n();
  const { me } = useSession();
  const pid = opened?.project_id;
  const vendors = useLoad((s) => (pid ? api.get<Vendor[]>("/vendors", s).catch(() => []) : Promise.resolve([])), [pid]);
  const rooms = useLoad((s) => (pid ? api.get<Room[]>(`/projects/${pid}/rooms`, s).catch(() => []) : Promise.resolve([])), [pid]);
  const fresh = useLoad((s) => (opened ? api.get<Bill[]>(`/projects/${opened.project_id}/bills`, s).then((l) => l.find((x) => x.id === opened.id) ?? opened) : Promise.resolve(null)), [opened?.id]);
  const bill = fresh.data?.id === opened?.id ? fresh.data : null;
  return (
    <Modal open={opened !== null} onClose={onClose} title={t("bills.edit")} wide>
      {!bill ? <Loading /> : <>
        <BillEditor key={bill.id + bill.row_version} bill={bill} vendors={vendors.data ?? []} rooms={rooms.data ?? []} onDone={fresh.reload} />
        {bill.submitted_by === me?.id && ["draft", "returned"].includes(bill.status) ? (
          <div className="mt-4 flex flex-wrap items-center gap-2 border-t border-line pt-4">
            <ActionButton path={`/bills/${bill.id}/submit`} check={{ kind: "bill", id: bill.id }} label={t("bills.send")} variant="primary" onDone={onClose} />
            <span className="muted">{t("bills.send_hint")}</span>
          </div>
        ) : null}
      </>}
    </Modal>
  );
}

/** Starts a bill with what is known at the counter, then opens it so that its photo can be added before it is sent. */
export function SubmitBill({ projectId, onDone }: { projectId?: string; onDone: () => void }) {
  const { t } = useI18n();
  const { run, busy, fieldErrors } = useAction();
  const projects = useMyProjects("bills.submit");
  const blank = { project: "", vendor_name: "", notes: "", amount: "" };
  const [f, set, setF] = useForm(blank);
  const [bill, setBill] = useState<Bill | null>(null);
  const pid = projectId ?? (f.project || projects[0]?.id);
  if (!pid) return <Empty>{t("projects.none")}</Empty>;
  return (
    <>
      <form className="grid items-end gap-2.5 sm:grid-cols-2 lg:grid-cols-[repeat(auto-fit,minmax(170px,1fr))]" onSubmit={async (e) => {
        e.preventDefault();
        const b = await run(() => api.post<Bill>(`/projects/${pid}/bills`, clean({ vendor_name: f.vendor_name, notes: f.notes, amount: f.amount })));
        if (b) { setF({ ...blank, project: f.project }); setBill(b); onDone(); }
      }}>
        {projectId ? null : <SelectField label={t("reports.project")} value={pid} onChange={set("project")} options={projects.map((p) => ({ value: p.id, label: `${p.code} · ${p.title}` }))} />}
        <TextField label={t("materials.vendor")} required value={f.vendor_name} onChange={set("vendor_name")} error={fieldErrors.vendor_name} />
        <TextField label={t("bills.what_for")} value={f.notes} onChange={set("notes")} />
        <TextField label={`${t("common.amount")} (₹)`} type="number" min="0.01" step="0.01" required value={f.amount} onChange={set("amount")} error={fieldErrors.amount} />
        <Button type="submit" busy={busy}>{t("bills.continue")}</Button>
      </form>
      <p className="muted mt-2">{t("bills.photo_next")}</p>
      <BillDialog bill={bill} onClose={() => { setBill(null); onDone(); }} />
    </>
  );
}

const BILL_STATUSES = ["submitted", "project_verified", "accounts_reviewed", "approved", "partially_paid", "paid", "returned", "rejected", "reversed", "draft"];
export function BillStatusFilter({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  const { t } = useI18n();
  return <SelectField className="w-44" label={t("common.status")} value={value} onChange={(e) => onChange(e.target.value)} placeholder={t("common.all")}
    options={BILL_STATUSES.map((s) => ({ value: s, label: t(`status.${s}`) }))} />;
}

export function BillsTab({ project, reload }: TabProps) {
  const { t } = useI18n();
  const { can } = useSession();
  const [status, setStatus] = useState("");
  const list = useLoad((s) => api.get<Bill[]>(`/projects/${project.id}/bills${status ? `?status=${status}` : ""}`, s), [project.id, status]);
  const done = () => { list.reload(); reload(); };
  return (
    <div className="grid gap-[18px]">
      <Panel title={t("bills.title")} icon={Receipt} sub={t("bills.flow_hint")} actions={<BillStatusFilter value={status} onChange={setStatus} />}>
        {list.error ? <ErrorNote error={list.error} /> : !list.data ? <Loading /> : list.data.length === 0 ? <Empty>{t("bills.none")}</Empty> :
          <BillsTable bills={list.data} onDone={done} />}
      </Panel>
      {can("bills.submit", project.id) ? <Panel title={t("bills.new")} icon={Plus}><SubmitBill projectId={project.id} onDone={list.reload} /></Panel> : null}
    </div>
  );
}
