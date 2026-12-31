"use client";

import { useMemo, useState } from "react";

import { Button, SelectField, TextField, useLoad } from "@/components/ui";
import { api } from "@/lib/api";
import { inr } from "@/lib/format";
import { useTaxRates } from "@/lib/hooks";
import { useI18n } from "@/lib/i18n";
import { useSession } from "@/lib/session";

/** One payment of the split. The invoices are made from these. */
export type SplitPart = { label: string; percent: string | null; amount: string | null; due_note: string | null; due_date: string | null };
export type Billing = { gst: boolean; prices_include_gst: boolean; tax_rate_id: string; no_tax_reason: string; milestones: SplitPart[] };

const blank = (label: string, percent: string | null = null): SplitPart => ({ label, percent, amount: null, due_note: null, due_date: null });

/** A payment split such as 20/80 or 20/50/30, from the ones offered under Settings or typed freely. */
export function SplitEditor({ parts, onChange, total, ofRest, notes }: {
  parts: SplitPart[]; onChange: (parts: SplitPart[]) => void; total?: number; ofRest?: boolean; notes?: boolean;
}) {
  const { t } = useI18n();
  const settings = useLoad((s) => api.get<Record<string, unknown>>("/settings", s), []);
  const presets = String(settings.data?.["quote.payment_splits"] ?? "").split(",").map((x) => x.trim()).filter(Boolean);
  const name = (i: number, n: number) => (n === 1 ? t("billing.full") : i === 0 && !ofRest ? t("billing.advance") : i === n - 1 ? t("billing.on_completion") : n === 3 && !ofRest ? t("billing.in_progress") : t("billing.payment_n", { n: i + 1 }));
  const pick = (preset: string) => { const p = preset.split("/"); onChange(p.map((x, i) => blank(name(i, p.length), x))); };
  const now = parts.every((p) => p.percent) ? parts.map((p) => String(Number(p.percent))).join("/") : "";
  const set = (i: number, change: Partial<SplitPart>) => onChange(parts.map((p, j) => (j === i ? { ...p, ...change } : p)));
  const worth = (p: SplitPart) => (p.amount ? Number(p.amount) : total ? (total * Number(p.percent || 0)) / 100 : null);
  const percent = parts.reduce((a, p) => a + Number(p.percent || 0), 0);
  const fixed = parts.some((p) => p.amount);
  const left = total ? total - parts.reduce((a, p) => a + (worth(p) ?? 0), 0) : null;
  const chip = (id: string, label: string) => (
    <button key={id} type="button" aria-pressed={now === id} onClick={() => pick(id)}
      className={`min-h-9 rounded-full border px-3.5 text-[13px] font-medium ${now === id ? "border-ink bg-ink text-white" : "border-line bg-white hover:border-ink"}`}>{label}</button>
  );
  return (
    <fieldset className="grid min-w-0 gap-2.5">
      <legend className="field-label mb-1.5">{t(ofRest ? "billing.split_rest" : "billing.split")}</legend>
      <div className="flex flex-wrap gap-2">{chip("100", t("billing.full"))}{presets.filter((x) => x !== "100").map((x) => chip(x, x))}</div>
      {parts.map((p, i) => (
        <div key={i} role="group" aria-label={t("billing.payment_n", { n: i + 1 })} className="grid grid-cols-2 items-end gap-2 rounded-lg border border-line p-2.5 sm:grid-cols-[1fr_84px_130px_150px_auto]">
          <TextField className="col-span-2 sm:col-span-1" label={t("billing.payment_n", { n: i + 1 })} required maxLength={200} value={p.label} onChange={(e) => set(i, { label: e.target.value })} />
          <TextField label="%" type="number" inputMode="decimal" min="0" max="100" step="any" value={p.percent ?? ""} disabled={Boolean(p.amount)}
            onChange={(e) => set(i, { percent: e.target.value || null })} />
          <TextField label={t("billing.or_amount")} type="number" inputMode="decimal" min="0" step="0.01" value={p.amount ?? ""} disabled={Boolean(p.percent)}
            onChange={(e) => set(i, { amount: e.target.value || null })} />
          <TextField label={t("billing.due_optional")} type="date" value={p.due_date ?? ""} onChange={(e) => set(i, { due_date: e.target.value || null })} />
          <Button variant="ghost" className="min-h-9 justify-self-end px-2 text-xs" aria-label={`${t("common.remove")}: ${p.label || i + 1}`} disabled={parts.length === 1}
            onClick={() => onChange(parts.filter((_, j) => j !== i))}>{t("common.remove")}</Button>
          {notes ? <TextField className="col-span-2 sm:col-span-4" label={t("billing.when")} placeholder={t("billing.when_example")} value={p.due_note ?? ""} onChange={(e) => set(i, { due_note: e.target.value || null })} /> : null}
          {worth(p) ? <span className="muted self-center text-right tabular-nums sm:col-start-5">{inr(worth(p))}</span> : null}
        </div>
      ))}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <Button variant="secondary" disabled={parts.length >= 12} onClick={() => onChange([...parts, blank(t("billing.payment_n", { n: parts.length + 1 }), fixed || percent >= 100 ? null : String(Number((100 - percent).toFixed(3))))])}>{t("billing.add_payment")}</Button>
        <span role="status" className={`text-[13px] ${!splitOk(parts, total, ofRest) ? "text-bad" : "text-muted"}`}>
          {percent > 100 ? t("billing.over", { pct: Number(percent.toFixed(3)) })
            : ofRest && left !== null && Math.abs(left) > 1 ? t("billing.rest_open", { amount: inr(left) })
              : !fixed && percent < 100 ? t("billing.left_over", { pct: Number((100 - percent).toFixed(3)) })
                : fixed && left !== null && left > 1 ? t("billing.left_amount", { amount: inr(left) }) : t("billing.adds_up")}
        </span>
      </div>
    </fieldset>
  );
}

/** Whether a split can be saved: every payment has a name and a size, and together they are not more than the whole. */
export function splitOk(parts: SplitPart[], total?: number, ofRest?: boolean): boolean {
  if (!parts.length || parts.some((p) => !p.label.trim() || !(Number(p.percent) > 0 || Number(p.amount) > 0))) return false;
  if (parts.reduce((a, p) => a + Number(p.percent || 0), 0) > 100) return false;
  if (!ofRest || !total) return true;
  return Math.abs(total - parts.reduce((a, p) => a + (p.amount ? Number(p.amount) : (total * Number(p.percent)) / 100), 0)) <= 1;
}

/** The answers for one quotation. With `initial` they are those of an existing one, whose lines keep their rates unless one is chosen. */
export function useBilling(initial?: Partial<Billing>) {
  const { t } = useI18n();
  const taxes = useTaxRates();
  const keepRates = initial !== undefined;
  const [b, setB] = useState<Billing>(() => ({
    gst: true, prices_include_gst: false, tax_rate_id: "", no_tax_reason: "", ...initial,
    milestones: initial?.milestones?.length ? initial.milestones : initial ? [blank(t("billing.full"), "100")] : [blank(t("billing.advance"), "50"), blank(t("billing.on_completion"), "50")],
  }));
  const rate = b.tax_rate_id || (keepRates ? "" : taxes[0]?.id ?? "");
  const ok = splitOk(b.milestones) && (b.gst || Boolean(b.no_tax_reason.trim()));
  const body = useMemo(() => ({ ...b, tax_rate_id: (b.gst && rate) || null, no_tax_reason: b.gst ? null : b.no_tax_reason,
    prices_include_gst: b.gst && b.prices_include_gst }), [b, rate]);
  return { b, set: (change: Partial<Billing>) => setB((old) => ({ ...old, ...change })), ok, body, taxes, rate, keepRates };
}

/** Asked whenever a quotation is prepared: with or without GST, and in which payments. */
export function BillingFields({ state, total }: { state: ReturnType<typeof useBilling>; total?: number }) {
  const { t } = useI18n();
  const { can } = useSession();
  const { b, set, taxes, rate, keepRates } = state;
  const choice = b.gst ? (b.prices_include_gst ? "inside" : "added") : "none";
  return (
    <>
      <fieldset className="grid gap-1.5">
        <legend className="field-label mb-1.5">{t("billing.gst")}</legend>
        <div className="grid gap-2 sm:grid-cols-3">
          {(["added", "inside", "none"] as const).map((x) => (
            <label key={x} className={`flex cursor-pointer items-start gap-2 rounded-lg border p-2.5 text-[13px] ${choice === x ? "border-ink bg-[#f6f6f1]" : "border-line"}`}>
              <input type="radio" name="gst" className="mt-0.5 h-4 w-4 accent-brand-deep" checked={choice === x} onChange={() => set({ gst: x !== "none", prices_include_gst: x === "inside" })} />
              <span><b className="block font-semibold">{t(`billing.gst_${x}`)}</b><span className="muted">{t(`billing.gst_${x}_hint`)}</span></span>
            </label>
          ))}
        </div>
      </fieldset>
      {b.gst ? (taxes.length || keepRates ? (
        <SelectField label={t("billing.rate")} value={rate} onChange={(e) => set({ tax_rate_id: e.target.value })} placeholder={keepRates ? t("billing.keep_rates") : undefined}
          options={taxes.map((x) => ({ value: x.id, label: `${x.name} (${Number(x.rate)}%)` }))} />
      ) : <p className="notice">{t("billing.no_rates")}</p>) : (
        <div>
          <TextField label={t("quote.no_tax_reason")} required maxLength={500} value={b.no_tax_reason} onChange={(e) => set({ no_tax_reason: e.target.value })} />
          {can("tax.configure") ? null : <p className="muted mt-1">{t("billing.no_gst_check")}</p>}
        </div>
      )}
      <SplitEditor notes parts={b.milestones} onChange={(milestones) => set({ milestones })} total={total} />
    </>
  );
}
