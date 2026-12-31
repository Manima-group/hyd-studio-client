"use client";

import { useState } from "react";

import { Button, Check, ErrorNote, Loading, TextArea, TextField, useAction, useLoad } from "@/components/ui";
import { api } from "@/lib/api";
import { useI18n } from "@/lib/i18n";

/** A term on one document. `id` says which saved term it came from; its words can be changed for this document alone. */
export type Term = { id: string | null; title: string; body: string };
export type SavedTerm = { id: string; title: string; body: string; locale: string; on_quotation: boolean; on_invoice: boolean };

const SMALL = "min-h-8 px-2 text-xs";

/** Tick boxes for the saved terms and conditions, all or a few, and a way to add a new one. */
export function TermsPicker({ value, onChange, locale }: { value: Term[]; onChange: (terms: Term[]) => void; locale: string }) {
  const { t } = useI18n();
  const { run, busy } = useAction();
  const saved = useLoad((s) => api.get<SavedTerm[]>("/terms-items", s), []);
  const [editing, setEditing] = useState<number | null>(null);
  const [adding, setAdding] = useState(false);
  const [fresh, setFresh] = useState({ title: "", body: "" });
  const [keep, setKeep] = useState(true);
  if (saved.error) return <ErrorNote error={saved.error} onRetry={saved.reload} />;
  if (!saved.data) return <Loading />;
  const offered = saved.data.filter((x) => x.locale === locale);
  const open = offered.filter((x) => !value.some((v) => v.id === x.id));
  // On the document the saved terms keep the order of the list, and the document's own ones follow.
  const place = (v: Term) => { const i = offered.findIndex((x) => x.id === v.id); return i < 0 ? offered.length : i; };
  const tick = (more: SavedTerm[]) => onChange([...value, ...more.map(({ id, title, body }) => ({ id, title, body }))].sort((a, b) => place(a) - place(b)));
  const set = (i: number, change: Partial<Term>) => onChange(value.map((v, j) => (j === i ? { ...v, ...change } : v)));
  const add = async () => {
    const term = { title: fresh.title.trim(), body: fresh.body.trim() };
    const made = keep ? await run(() => api.post<SavedTerm>("/terms-items", { ...term, locale, on_quotation: false, on_invoice: false }), t("terms.saved")) : null;
    if (keep && !made) return;
    if (made) saved.setData([...saved.data!, made]);
    onChange([...value, { id: made?.id ?? null, ...term }]);
    setFresh({ title: "", body: "" });
    setAdding(false);
  };
  return (
    <fieldset className="grid min-w-0 gap-1">
      <legend className="field-label mb-1">{t("quote.terms")}</legend>
      <div className="flex flex-wrap items-center gap-1.5">
        <Button variant="secondary" className={SMALL} disabled={!open.length} onClick={() => { setEditing(null); tick(open); }}>{t("terms.all")}</Button>
        <Button variant="secondary" className={SMALL} disabled={!value.length} onClick={() => { setEditing(null); onChange([]); }}>{t("terms.none")}</Button>
        <span className="muted" role="status">{t("terms.ticked", { n: value.length, total: value.length + open.length })}</span>
      </div>
      {[...offered.map((x) => ({ x, i: value.findIndex((v) => v.id === x.id) })), ...value.map((v, i) => ({ x: v, i })).filter(({ x }) => place(x) === offered.length)].map(({ x, i }) => {
        const v = i < 0 ? x : value[i];
        return (
          <div key={x.id ?? `own-${i}`} className="border-b border-line py-1">
            <div className="flex items-start gap-2">
              <div className="min-w-0 flex-1"><Check checked={i >= 0} onChange={() => { setEditing(null); if (i < 0) tick([x as SavedTerm]); else onChange(value.filter((_, j) => j !== i)); }}
                label={<><b className="font-semibold">{v.title}</b> <span className="muted">{shown(v.body, t)}</span></>} /></div>
              {i >= 0 ? <Button variant="ghost" className={SMALL} aria-label={`${t("common.edit")}: ${v.title}`} aria-expanded={editing === i} onClick={() => setEditing(editing === i ? null : i)}>{t("common.edit")}</Button> : null}
            </div>
            {i >= 0 && editing === i ? (
              <div className="grid gap-2 pb-2 pl-6">
                <TextField label={t("terms.title")} maxLength={120} required value={v.title} onChange={(e) => set(i, { title: e.target.value })} />
                <TextArea label={t("terms.body")} maxLength={2000} required value={v.body} onChange={(e) => set(i, { body: e.target.value })} hint={t("terms.only_here")} />
              </div>
            ) : null}
          </div>
        );
      })}
      {adding ? (
        <div className="mt-2 grid gap-2 rounded-lg border border-line p-2.5">
          <TextField label={t("terms.title")} maxLength={120} value={fresh.title} onChange={(e) => setFresh({ ...fresh, title: e.target.value })} />
          <TextArea label={t("terms.body")} maxLength={2000} value={fresh.body} onChange={(e) => setFresh({ ...fresh, body: e.target.value })} />
          <Check label={t("terms.keep")} checked={keep} onChange={(e) => setKeep(e.target.checked)} />
          <div className="flex gap-2"><Button busy={busy} disabled={!fresh.title.trim() || !fresh.body.trim()} onClick={() => void add()}>{t("terms.add")}</Button>
            <Button variant="ghost" onClick={() => setAdding(false)}>{t("common.cancel")}</Button></div>
        </div>
      ) : <Button variant="secondary" className="mt-2 justify-self-start" onClick={() => setAdding(true)}>{t("terms.new")}</Button>}
    </fieldset>
  );
}

/** `{tax}` in a saved term is written out on the document, following the GST choice. */
export const shown = (body: string, t: (k: string) => string) => body.replace("{tax}", `[${t("terms.tax_words")}]`);
