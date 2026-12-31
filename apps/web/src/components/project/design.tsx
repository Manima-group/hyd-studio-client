"use client";

import { useState } from "react";

import { ActionButton, ACTIONS_ROW, MediaUploader, clean, useForm, type Media, type Room, type TabProps } from "@/components/project/common";
import { ViewButton } from "@/components/review-sheet";
import { Button, Empty, ErrorNote, Line, Loading, Modal, Panel, SelectField, StatusTag, TextArea, TextField, useAction, useLoad } from "@/components/ui";
import { api } from "@/lib/api";
import { fmtDate, fmtDateTime } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import { useSession } from "@/lib/session";

const CATEGORIES = ["plan", "rendering", "material", "elevation", "electrical", "other"];
type Version = {
  id: string; version: number; status: string; notes: string | null; internal_notes: string | null; media_ids: string[]; decision_due: string | null;
  client_feedback: string | null; decided_at: string | null; created_at: string;
};
type Design = { id: string; title: string; category: string; room_id: string | null; versions: Version[] };

function NewVersion({ design, projectId, onDone }: { design: Design; projectId: string; onDone: () => void }) {
  const { t } = useI18n();
  const { run, busy } = useAction();
  const [media, setMedia] = useState<Media[]>([]);
  const [f, set] = useForm({ notes: "", internal_notes: "", decision_due: "" });
  return (
    <form className="grid gap-3" onSubmit={async (e) => {
      e.preventDefault();
      if (await run(() => api.post(`/designs/${design.id}/versions`, { ...clean(f), media_ids: media.map((m) => m.id) }), t("saved.design_version"))) onDone();
    }}>
      <MediaUploader projectId={projectId} kind="drawing" label={t("design.add_files")} onUploaded={(m) => setMedia([...media, ...m])} />
      {media.length ? <p className="muted">{media.map((m) => m.original_name).join(", ")}</p> : null}
      <TextArea label={t("design.client_notes")} value={f.notes} onChange={set("notes")} hint={t("design.client_notes_hint")} />
      <TextArea label={t("design.internal_notes")} value={f.internal_notes} onChange={set("internal_notes")} hint={t("design.internal_hint")} />
      <TextField label={t("design.decision_due")} type="date" value={f.decision_due} onChange={set("decision_due")} />
      <Button type="submit" busy={busy} disabled={!media.length}>{t("common.save")}</Button>
    </form>
  );
}

export function DesignTab({ project }: TabProps) {
  const { t, locale } = useI18n();
  const { can } = useSession();
  const { run, busy } = useAction();
  const list = useLoad((s) => api.get<Design[]>(`/projects/${project.id}/designs`, s), [project.id]);
  const rooms = useLoad((s) => api.get<Room[]>(`/projects/${project.id}/rooms`, s), [project.id]);
  const [adding, setAdding] = useState<Design | null>(null);
  const [f, set, setF] = useForm({ title: "", category: "plan", room_id: "" });
  const manage = can("design.manage", project.id);
  if (list.error) return <ErrorNote error={list.error} onRetry={list.reload} />;
  if (!list.data) return <Loading />;
  return (
    <div className="grid gap-4">
      {manage ? (
        <Panel title={t("design.new")}>
          <form className="grid gap-2 sm:grid-cols-[1fr_160px_160px_auto] sm:items-end" onSubmit={async (e) => {
            e.preventDefault();
            if (await run(() => api.post(`/projects/${project.id}/designs`, clean(f)), t("saved.design"))) { setF({ title: "", category: "plan", room_id: "" }); list.reload(); }
          }}>
            <TextField label={t("design.title_field")} required value={f.title} onChange={set("title")} />
            <SelectField label={t("design.category")} value={f.category} onChange={set("category")} options={CATEGORIES.map((c) => ({ value: c, label: t(`design_cat.${c}`) }))} />
            <SelectField label={t("tasks.room")} value={f.room_id} onChange={set("room_id")} placeholder={t("common.none")}
              options={(rooms.data ?? []).map((r) => ({ value: r.id, label: r.name }))} />
            <Button type="submit" busy={busy}>{t("common.create")}</Button>
          </form>
        </Panel>
      ) : null}
      {list.data.length === 0 ? <Panel><Empty>{t("design.none")}</Empty></Panel> : list.data.map((d) => (
        <Panel key={d.id} title={<>{d.title} <span className="muted">· {t(`design_cat.${d.category}`)}</span></>}
          actions={manage ? <Button variant="secondary" className="min-h-8 px-2.5 text-xs" onClick={() => setAdding(d)}>{t("design.add_version")}</Button> : null}>
          {d.versions.length === 0 ? <Empty>{t("design.no_versions")}</Empty> : d.versions.map((v) => (
            <Line key={v.id} item={v.id} title={<>{t("design.version", { n: v.version })} · {fmtDateTime(v.created_at, locale)}</>}
              hint={<>
                {v.notes}{v.internal_notes ? <span className="block italic">{t("design.internal")}: {v.internal_notes}</span> : null}
                {v.decision_due ? <span className="block">{t("design.decision_due")}: {fmtDate(v.decision_due, locale)}</span> : null}
                {v.client_feedback ? <span className="notice mt-1 block">{t("design.client_feedback")}: {v.client_feedback}</span> : null}
                <span className="mt-1 flex flex-wrap gap-2">{v.media_ids.map((m, i) => (
                  <a key={m} className="underline" href={`/api/v1/media/${m}/file`} target="_blank" rel="noreferrer">{t("design.file_n", { n: i + 1 })}</a>))}</span>
              </>}
              right={<div className={ACTIONS_ROW}>
                <StatusTag status={v.status} />
                <ViewButton of={{ kind: "design", id: v.id }} />
                {v.status === "draft" && manage ? <ActionButton path={`/design-versions/${v.id}/submit-review`} check={{ kind: "design", id: v.id }} label={t("common.submit_for_review")} onDone={list.reload} /> : null}
                {v.status === "review" && can("design.publish", project.id) ? <>
                  <ActionButton path={`/design-versions/${v.id}/send-to-client`} check={{ kind: "design", id: v.id }} label={t("design.send_to_client")} variant="primary" onDone={list.reload} />
                  <ActionButton path={`/design-versions/${v.id}/return-to-draft`} label={t("common.return")} reason={t("common.reason")} onDone={list.reload} />
                </> : null}
              </div>} />
          ))}
        </Panel>
      ))}
      <Modal open={adding !== null} onClose={() => setAdding(null)} title={t("design.add_version")}>
        {adding ? <NewVersion design={adding} projectId={project.id} onDone={() => { setAdding(null); list.reload(); }} /> : null}
      </Modal>
    </div>
  );
}
