"use client";

import { inr } from "@/lib/format";
import { useI18n } from "@/lib/i18n";

export type Totals = {
  gross: string; discount: string; fees: string; net: string; tax: string; total: string; tax_breakdown?: Record<string, string>;
  original_total?: string; discount_percent?: string; saved?: string; // present when there is a discount
};

function Row({ label, value, className = "" }: { label: string; value: string; className?: string }) {
  return <div className={`flex justify-between gap-3 ${className}`}><span>{label}</span><span>{value}</span></div>;
}

/** The price a client reads: the original price crossed out, the discount below it, then the price to pay. */
export function PriceSummary({ totals: s }: { totals: Totals }) {
  const { t } = useI18n();
  const taxes = Object.entries(s.tax_breakdown ?? {});
  return (
    <div className="rounded-lg bg-[#f6f6f1] p-3 text-[13px]" data-testid="price-summary">
      {s.original_total ? <>
        <div className="flex justify-between gap-3 text-muted"><span>{t("quote.original_price")}</span><s>{inr(s.original_total)}</s></div>
        <Row label={t("quote.discount_n", { n: s.discount_percent ?? "" })} value={`−${inr(s.saved)}`} className="font-semibold text-ok" />
        <Row label={t("quote.final_price")} value={inr(s.total)} className="mt-1 text-lg font-bold" />
      </> : <Row label={t("common.total")} value={inr(s.total)} className="text-lg font-bold" />}
      <div className="mt-2 grid gap-0.5 border-t border-line pt-2 text-xs text-muted">
        <Row label={t("quote.items_total")} value={inr(s.gross)} />
        {Number(s.discount) ? <Row label={t("quote.items_discount")} value={`−${inr(s.discount)}`} /> : null}
        {Number(s.fees) ? <Row label={t("quote.fees")} value={inr(s.fees)} /> : null}
        <Row label={t("common.net")} value={inr(s.net)} />
        {taxes.length ? taxes.map(([rate, amount]) => <Row key={rate} label={`${t("common.tax")} ${rate}%`} value={inr(amount)} />)
          : <Row label={t("common.tax")} value={inr(s.tax)} />}
      </div>
    </div>
  );
}
