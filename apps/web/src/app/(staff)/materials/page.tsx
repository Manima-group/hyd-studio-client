"use client";

import Link from "next/link";
import { useState } from "react";

import { ACTIONS_ROW, clean, useForm } from "@/components/project/common";
import { RequestActions, type Material, type MR, type Vendor } from "@/components/project/materials";
import { Button, Check, Empty, ErrorNote, Line, Loading, Modal, PageHead, Pager, Panel, SelectField, TextField, useAction, useLoad } from "@/components/ui";
import { api } from "@/lib/api";
import { inr, qty, todayISO } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import { resolveLink } from "@/lib/links";
import { usePaged } from "@/lib/paged";
import { useSession } from "@/lib/session";

type VendorFull = Vendor & { gstin: string | null; contact_name: string | null; email: string | null; address: string | null; categories: string[] };
type Rate = { id: string; material_id: string; rate: string; valid_from: string; valid_to: string | null; approved: boolean };

function VendorForm({ vendor, onDone }: { vendor?: VendorFull; onDone: () => void }) {
  const { t } = useI18n();
  const { run, busy, fieldErrors } = useAction();
  const [f, set] = useForm({ name: vendor?.name ?? "", gstin: vendor?.gstin ?? "", contact_name: vendor?.contact_name ?? "", phone: vendor?.phone ?? "",
    email: vendor?.email ?? "", address: vendor?.address ?? "", categories: (vendor?.categories ?? []).join(", "), active: vendor?.active ?? true });
  return (
    <form className="grid gap-3 sm:grid-cols-2" onSubmit={async (e) => {
      e.preventDefault();
      const body = { ...clean(f), active: Boolean(f.active), categories: (f.categories as string).split(",").map((x) => x.trim()).filter(Boolean) };
      const r = vendor ? await run(() => api.patch(`/vendors/${vendor.id}`, body), t("common.saved")) : await run(() => api.post("/vendors", body), t("common.saved"));
      if (r) onDone();
    }}>
      <TextField className="sm:col-span-2" label={t("common.name")} required value={f.name as string} onChange={set("name")} error={fieldErrors.name} />
      <TextField label={t("common.gstin")} value={f.gstin as string} onChange={set("gstin")} error={fieldErrors.gstin} />
      <TextField label={t("materials.contact")} value={f.contact_name as string} onChange={set("contact_name")} />
      <TextField label={t("common.phone")} type="tel" value={f.phone as string} onChange={set("phone")} />
      <TextField label={t("common.email")} type="email" value={f.email as string} onChange={set("email")} />
      <TextField className="sm:col-span-2" label={t("common.address")} value={f.address as string} onChange={set("address")} />
      <TextField className="sm:col-span-2" label={t("materials.categories")} value={f.categories as string} onChange={set("categories")} hint={t("materials.comma_separated")} />
      <Check label={t("common.active")} checked={Boolean(f.active)} onChange={set("active")} />
      <Button type="submit" busy={busy} className="sm:col-span-2">{t("common.save")}</Button>
    </form>
  );
}

function Rates({ vendor, materials }: { vendor: VendorFull; materials: Material[] }) {
  const { t } = useI18n();
  const { run, busy } = useAction();
  const list = useLoad((s) => api.get<Rate[]>(`/vendors/${vendor.id}/rates`, s), [vendor.id]);
  const [f, set, setF] = useForm({ material_id: "", rate: "", valid_from: todayISO(), valid_to: "", approved: false });
  const name = (id: string) => materials.find((m) => m.id === id)?.name ?? id;
  return (
    <div className="grid gap-3">
      {!list.data ? <Loading /> : list.data.length === 0 ? <Empty>{t("materials.no_rates")}</Empty> : list.data.map((r) => (
        <Line key={r.id} title={`${name(r.material_id)} · ${inr(r.rate)}`} hint={`${r.valid_from} → ${r.valid_to ?? "…"}`}
          right={<span className={r.approved ? "tag-ok" : "tag-gray"}>{r.approved ? t("status.approved") : t("status.draft")}</span>} />
      ))}
      <form className="grid gap-2 sm:grid-cols-2" onSubmit={async (e) => {
        e.preventDefault();
        if (await run(() => api.post(`/vendors/${vendor.id}/rates`, { ...clean(f), approved: Boolean(f.approved) }), t("common.saved"))) {
          setF({ material_id: "", rate: "", valid_from: todayISO(), valid_to: "", approved: false }); list.reload();
        }
      }}>
        <SelectField label={t("materials.material")} required value={f.material_id as string} onChange={set("material_id")} placeholder={t("common.choose")}
          options={materials.map((m) => ({ value: m.id, label: m.name }))} />
        <TextField label={t("common.rate")} type="number" min="0" step="0.01" required value={f.rate as string} onChange={set("rate")} />
        <TextField label={t("materials.valid_from")} type="date" required value={f.valid_from as string} onChange={set("valid_from")} />
        <TextField label={t("materials.valid_to")} type="date" value={f.valid_to as string} onChange={set("valid_to")} />
        <Check label={t("materials.rate_approved")} checked={Boolean(f.approved)} onChange={set("approved")} />
        <Button type="submit" busy={busy}>{t("common.add")}</Button>
      </form>
    </div>
  );
}

export default function MaterialsPage() {
  const { t } = useI18n();
  const { can, canAny } = useSession();
  const { run, busy } = useAction();
  const [status, setStatus] = useState("");
  const mrs = usePaged<MR>("/material-requests", { status });
  const materials = useLoad((s) => api.get<Material[]>("/materials", s), []);
  const vendors = useLoad((s) => api.get<VendorFull[]>("/vendors", s), []);
  const [dialog, setDialog] = useState<{ kind: "vendor" | "rates"; vendor?: VendorFull } | null>(null);
  const [m, setM, setMF] = useForm({ name: "", category: "", unit: "nos", specification: "" });
  const proc = can("procurement.manage");
  return (
    <>
      <PageHead title={t("nav.materials")} subtitle={t("materials.subtitle")} />
      {canAny(["materials.request", "materials.validate", "materials.approve", "procurement.manage"]) ? (
        <Panel title={t("materials.requests")} actions={<SelectField className="w-48" label={t("common.status")} value={status} onChange={(e) => setStatus(e.target.value)} placeholder={t("common.all")}
          options={["requested", "approved", "ordered", "partially_received", "received", "rejected"].map((s) => ({ value: s, label: t(`status.${s}`) }))} />}>
          {mrs.error ? <ErrorNote error={mrs.error} /> : !mrs.data ? <Loading /> : mrs.data.items.length === 0 ? <Empty>{t("materials.no_requests")}</Empty> : mrs.data.items.map((r) => (
            <Line key={r.id} item={r.id} title={<Link className="hover:underline" href={resolveLink(`/materials/${r.id}`, r.project_id)}>{r.lines.map((l) => `${l.description} ${qty(l.approved_quantity ?? l.quantity)} ${l.unit}`).join(", ")}</Link>}
              hint={<>{`${r.number} · ${r.project_code} · ${r.project_title} · ${r.requester_name} · ${t(`priority.${r.urgency}`)}`}{r.reason ? <span className="block">{r.reason}</span> : null}</>}
              right={<div className={ACTIONS_ROW}><RequestActions m={r} onDone={mrs.reload} /></div>} />
          ))}
          <Pager page={mrs.data} onChange={mrs.setOffset} />
        </Panel>
      ) : null}
      <div className="grid gap-4 lg:grid-cols-2">
        <Panel title={t("materials.catalog")}>
          {!materials.data ? <Loading /> : materials.data.length === 0 ? <Empty>{t("materials.no_materials")}</Empty> : materials.data.map((x) => (
            <Line key={x.id} title={x.name} hint={[x.category, x.unit].filter(Boolean).join(" · ")} />
          ))}
          {proc ? <form className="mt-3 grid gap-2 sm:grid-cols-[1fr_120px_80px_auto] sm:items-end" onSubmit={async (e) => {
            e.preventDefault();
            if (await run(() => api.post("/materials", { ...clean(m), active: true }), t("common.saved"))) { setMF({ name: "", category: "", unit: "nos", specification: "" }); materials.reload(); }
          }}>
            <TextField label={t("common.name")} required value={m.name} onChange={setM("name")} />
            <TextField label={t("bills.category")} value={m.category} onChange={setM("category")} />
            <TextField label={t("common.unit")} required value={m.unit} onChange={setM("unit")} />
            <Button type="submit" busy={busy}>{t("common.add")}</Button>
          </form> : null}
        </Panel>
        <Panel title={t("materials.vendors")} actions={proc ? <Button variant="secondary" onClick={() => setDialog({ kind: "vendor" })}>{t("materials.new_vendor")}</Button> : null}>
          {!vendors.data ? <Loading /> : vendors.data.length === 0 ? <Empty>{t("materials.no_vendors")}</Empty> : vendors.data.map((v) => (
            <Line key={v.id} title={v.name} hint={[v.contact_name, v.phone, v.gstin].filter(Boolean).join(" · ")}
              right={proc ? <div className="flex gap-1.5">
                <Button variant="ghost" className="min-h-8 px-2 text-xs" onClick={() => setDialog({ kind: "rates", vendor: v })}>{t("materials.rates")}</Button>
                <Button variant="ghost" className="min-h-8 px-2 text-xs" onClick={() => setDialog({ kind: "vendor", vendor: v })}>{t("common.edit")}</Button>
              </div> : <span className={v.active ? "tag-ok" : "tag-gray"}>{v.active ? t("common.active") : t("common.inactive")}</span>} />
          ))}
        </Panel>
      </div>
      <Modal open={dialog !== null} onClose={() => setDialog(null)} wide title={dialog?.kind === "rates" ? `${t("materials.rates")} · ${dialog.vendor?.name}` : t("materials.vendor")}>
        {dialog?.kind === "vendor" ? <VendorForm vendor={dialog.vendor} onDone={() => { setDialog(null); vendors.reload(); }} /> : null}
        {dialog?.kind === "rates" && dialog.vendor ? <Rates vendor={dialog.vendor} materials={materials.data ?? []} /> : null}
      </Modal>
    </>
  );
}
