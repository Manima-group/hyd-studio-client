"use client";

import { useLayoutEffect, useRef, type ReactNode } from "react";

import { openRow, TodoTag } from "@/components/ui";
import { useI18n } from "@/lib/i18n";

export type Column = string | { label: string; num: true };

/** Copies the column names onto the cells of a table, for the cards that rows become on a phone (see globals.css). */
export function useCardLabels() {
  const table = useRef<HTMLTableElement>(null);
  useLayoutEffect(() => {
    const names = Array.from(table.current?.tHead?.rows[0]?.cells ?? [], (c) => c.textContent ?? "");
    for (const cell of table.current?.querySelectorAll<HTMLTableCellElement>("tbody td, tfoot td") ?? []) {
      cell.dataset.label = cell.colSpan > 1 ? "" : names[cell.cellIndex] ?? "";
    }
  });
  return table;
}

/**
 * A bordered table. Rows are `Row` elements. A column marked `num` is aligned right. On a phone every row becomes a card with the
 * column names beside the values, so that no button is ever off the edge of the screen.
 */
export function Table({ head, children, foot, label }: { head: Column[]; children: ReactNode; foot?: ReactNode; label?: string }) {
  const table = useCardLabels();
  return (
    <div className="table-wrap" tabIndex={0} role="group" aria-label={label}>
      <table ref={table} className="data-table">
        <thead><tr>{head.map((h, i) => (typeof h === "string" ? <th key={i} scope="col">{h}</th> : <th key={i} scope="col" className="num">{h.label}</th>))}</tr></thead>
        <tbody>{children}</tbody>
        {foot ? <tfoot>{foot}</tfoot> : null}
      </table>
    </div>
  );
}

/**
 * One record. The first cell holds its name, with a smaller line under it. A press anywhere on the row opens the record, and the
 * row is marked while it waits for the signed-in person. `item` is the id of the record, so that a notification can lead here.
 */
export function Row({ item, title, hint, children }: { item?: string; title: ReactNode; hint?: ReactNode; children?: ReactNode }) {
  return (
    <tr data-row data-item={item} onClick={openRow}>
      <td><strong data-title className="font-semibold"><TodoTag id={item} />{title}</strong>{hint ? <div className="text-[11.5px] text-muted">{hint}</div> : null}</td>
      {children}
    </tr>
  );
}

export const Num = ({ children }: { children: ReactNode }) => <td className="num">{children}</td>;

/** The stages a record goes through, with those behind it in green and the present one in yellow. */
export function Chain({ steps, at, label }: { steps: readonly string[]; at: string; label?: string }) {
  const { t } = useI18n();
  const now = steps.indexOf(at);
  const over = now === steps.length - 1;
  return (
    <ol className="chain" aria-label={label ?? t("common.stages")}>
      {steps.map((s, i) => {
        const state = i < now || (over && i === now) ? "done" : i === now ? "now" : undefined;
        return <li key={s} data-at={state} aria-current={i === now ? "step" : undefined}><span>{t(`status.${s}`)}</span></li>;
      })}
    </ol>
  );
}

/** Horizontal bars for comparing amounts, each with its figure written out. */
export function Bars({ rows, dark }: { rows: { key: string; label: string; share: number; text: string }[]; dark?: boolean }) {
  return (
    <ul className="grid gap-2">
      {rows.map((r) => (
        <li key={r.key} className="grid grid-cols-[1fr_auto] items-center gap-x-2.5 text-[12.5px] sm:grid-cols-[150px_1fr_110px]">
          <span className="min-w-0 break-words">{r.label}</span>
          <span aria-hidden className="track order-last col-span-2 my-1 h-3.5 sm:order-none sm:col-span-1 sm:my-0">
            <b style={{ width: `${Math.max(0, Math.min(100, r.share))}%` }} className={dark ? "!bg-sidebar" : ""} />
          </span>
          <b className="text-right tabular-nums">{r.text}</b>
        </li>
      ))}
    </ul>
  );
}
