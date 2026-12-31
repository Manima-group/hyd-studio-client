"use client";

import { useState } from "react";

import { ActionButton, ACTIONS_ROW, clean, useForm, type Media, type Room, type Stage, type TabProps } from "@/components/project/common";
import { useToast } from "@/components/toast";
import { ReviewSheet, ViewButton } from "@/components/review-sheet";
import {
  Button, Check, Empty, ErrorNote, Line, Loading, Modal, Panel, SelectField, StatusTag, TextArea, TextField, useAction, useLoad, useUploaded,
} from "@/components/ui";
import { api, items, newIdempotencyKey, uploadWithProgress, type Page } from "@/lib/api";
import { fmtDate, fmtDateTime, todayISO } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import { lighterPhoto } from "@/lib/photo";
import { sendOrQueue } from "@/lib/offline";
import { useSession } from "@/lib/session";

type Publication = { id: string; kind: string; title: string | null; body: string | null; status: string; published_at: string | null;
  withdrawn_reason: string | null; created_at: string; media: Media | null };
type Daily = { id: string; report_date: string; summary: string; blockers: string | null; tomorrow_plan: string | null; status: string;
  review_note: string | null; client_summary: string | null; published_at: string | null; auto_facts: Record<string, number> };
type Doc = { id: string; title: string; category: string; version: number; client_visible: boolean; previous_id: string | null; created_at: string; media: Media };
const DOC_CATEGORIES = ["drawing", "contract", "specification", "warranty", "manual", "as_built", "permit", "other"];

function Photos({ project }: TabProps) {
  const { t, locale } = useI18n();
  const { can } = useSession();
  const { run } = useAction();
  const uploaded = useUploaded();
  const rooms = useLoad((s) => api.get<Room[]>(`/projects/${project.id}/rooms`, s), [project.id]);
  const stages = useLoad((s) => api.get<Stage[]>(`/projects/${project.id}/stages`, s), [project.id]);
  const [room, setRoom] = useState("");
  const [stage, setStage] = useState("");
  const [caption, setCaption] = useState("");
  const [request, setRequest] = useState(false);
  const [pct, setPct] = useState<number | null>(null);
  const list = useLoad((s) => api.get<Page<Media>>(`/projects/${project.id}/media?kind=photo&limit=60${room ? `&room_id=${room}` : ""}${stage ? `&stage_id=${stage}` : ""}`, s),
    [project.id, room, stage]);
  const upload = async (files: FileList | null) => {
    let done = 0;
    for (const file of Array.from(files ?? [])) {
      const form = new FormData();
      form.set("file", await lighterPhoto(file));
      form.set("kind", "photo");
      if (caption) form.set("caption", caption);
      if (room) form.set("room_id", room);
      if (stage) form.set("stage_id", stage);
      form.set("request_publication", String(request));
      if (file.lastModified) form.set("taken_at", new Date(file.lastModified).toISOString());
      if (await run(() => uploadWithProgress(`/projects/${project.id}/media`, form, setPct))) done += 1;
    }
    uploaded(done, files?.length ?? 0);
    setPct(null);
    setCaption("");
    list.reload();
  };
  return (
    <Panel title={t("media.photos")}>
      <div className="mb-3 grid gap-2 sm:grid-cols-2 lg:grid-cols-4">
        <SelectField label={t("tasks.room")} value={room} onChange={(e) => setRoom(e.target.value)} placeholder={t("common.all")}
          options={(rooms.data ?? []).map((r) => ({ value: r.id, label: r.name }))} />
        <SelectField label={t("tasks.stage")} value={stage} onChange={(e) => setStage(e.target.value)} placeholder={t("common.all")}
          options={(stages.data ?? []).map((r) => ({ value: r.id, label: r.name }))} />
        {can("media.upload", project.id) ? <>
          <TextField label={t("media.caption")} value={caption} onChange={(e) => setCaption(e.target.value)} />
          <div className="flex flex-col justify-end gap-1">
            <Check label={t("media.request_publication")} checked={request} onChange={(e) => setRequest(e.target.checked)} />
            <label className="btn-primary min-h-9 cursor-pointer px-3 text-xs">
              {pct !== null ? t("media.uploading", { pct }) : t("media.upload_photos")}
              <input type="file" accept="image/*,video/mp4,video/quicktime" multiple capture="environment" className="sr-only" onChange={(e) => void upload(e.target.files)} />
            </label>
          </div>
        </> : null}
      </div>
      {list.error ? <ErrorNote error={list.error} /> : !list.data ? <Loading /> : items(list.data).length === 0 ? <Empty>{t("media.no_photos")}</Empty> : (
        <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-5">
          {items(list.data).map((m) => (
            <figure key={m.id} className="overflow-hidden rounded-lg border border-line bg-white">
              <a href={m.url} target="_blank" rel="noreferrer">
                { }
                {m.thumb_url ? <img src={m.thumb_url} alt={m.caption ?? t("media.photo")} loading="lazy" className="aspect-square w-full object-cover" />
                  : <span className="flex aspect-square items-center justify-center text-xs text-muted">{m.mime}</span>}
              </a>
              <figcaption className="p-1.5 text-[11px]">
                {m.caption ?? "—"}<span className="muted block">{fmtDateTime(m.taken_at ?? m.created_at, locale)}</span>
                {m.client_visible ? <span className="tag-ok">{t("media.client_visible")}</span> : null}
              </figcaption>
            </figure>
          ))}
        </div>
      )}
    </Panel>
  );
}

function Publications({ project }: TabProps) {
  const { t, locale } = useI18n();
  const { can } = useSession();
  const { run, busy } = useAction();
  const list = useLoad((s) => api.get<Publication[]>(`/projects/${project.id}/publications`, s), [project.id]);
  const [publishing, setPublishing] = useState<Publication | null>(null);
  const [f, set, setF] = useForm({ title: "", body: "" });
  const [note, setNote] = useForm({ title: "", body: "" });
  const approve = can("updates.publish", project.id);
  return (
    <Panel title={t("media.publications")}>
      <p className="muted mb-2">{t("media.publication_hint")}</p>
      {list.error ? <ErrorNote error={list.error} /> : !list.data ? <Loading /> : list.data.length === 0 ? <Empty>{t("media.no_publications")}</Empty> :
        list.data.map((p) => (
          <Line key={p.id} item={p.id} title={<>{t(`pub_kind.${p.kind}`)} · {p.title ?? p.media?.caption ?? "—"}</>}
            hint={<>{p.body}{p.media ? <a className="ml-1 underline" href={p.media.url} target="_blank" rel="noreferrer">{t("media.view")}</a> : null}
              <span className="block">{fmtDateTime(p.published_at ?? p.created_at, locale)}</span>{p.withdrawn_reason ? <span className="block">{p.withdrawn_reason}</span> : null}</>}
            right={<div className={ACTIONS_ROW}>
              <StatusTag status={p.status} />
              <ViewButton of={{ kind: "publication", id: p.id }} />
              {p.status === "pending" && approve ? <>
                <Button className="min-h-8 px-2.5 text-xs" onClick={() => { setPublishing(p); setF({ title: p.title ?? "", body: p.body ?? "" }); }}>{t("media.publish")}</Button>
                <ActionButton path={`/publications/${p.id}/return`} label={t("common.return")} reason={t("common.reason")} variant="ghost" onDone={list.reload} />
              </> : null}
              {p.status === "published" && approve ? <ActionButton path={`/publications/${p.id}/withdraw`} label={t("media.withdraw")} reason={t("common.reason")} variant="ghost" onDone={list.reload} /> : null}
            </div>} />
        ))}
      {can("media.upload", project.id) ? (
        <form className="mt-3 grid gap-2 border-t border-line pt-3" onSubmit={async (e) => {
          e.preventDefault();
          if (await run(() => api.post(`/projects/${project.id}/publications`, { kind: "update", ...clean(note) }), t("media.sent_for_approval"))) {
            setNote("title")({ target: { value: "" } }); setNote("body")({ target: { value: "" } }); list.reload();
          }
        }}>
          <TextField label={t("media.update_title")} value={note.title} onChange={setNote("title")} />
          <TextArea label={t("media.update_body")} required value={note.body} onChange={setNote("body")} />
          <Button type="submit" busy={busy}>{t("media.propose_update")}</Button>
        </form>
      ) : null}
      <Modal open={publishing !== null} onClose={() => setPublishing(null)} title={t("media.publish")} wide>
        {publishing ? <div className="mb-4 border-b border-line pb-4"><ReviewSheet of={{ kind: "publication", id: publishing.id }} /></div> : null}
        {publishing ? <form className="grid gap-3" onSubmit={async (e) => {
          e.preventDefault();
          if (await run(() => api.post(`/publications/${publishing.id}/publish`, clean(f)), t("media.published"))) { setPublishing(null); list.reload(); }
        }}>
          <TextField label={t("media.client_title")} value={f.title} onChange={set("title")} />
          <TextArea label={t("media.client_text")} value={f.body} onChange={set("body")} hint={t("media.client_text_hint")} />
          <Button type="submit" busy={busy}>{t("media.publish")}</Button>
        </form> : null}
      </Modal>
    </Panel>
  );
}

function DailyReports({ project }: TabProps) {
  const { t, locale } = useI18n();
  const { can } = useSession();
  const toast = useToast();
  const { run, busy } = useAction();
  const list = useLoad((s) => api.get<Page<Daily>>(`/projects/${project.id}/daily-reports?limit=30`, s), [project.id]);
  const [f, set, setF] = useForm({ report_date: todayISO(), summary: "", blockers: "", tomorrow_plan: "" });
  const [review, setReview] = useState<Daily | null>(null);
  const [rv, setRv, setRvF] = useForm({ decision: "approved", note: "", client_summary: "", publish: false });
  return (
    <Panel title={t("media.daily_reports")}>
      {can("reports.daily", project.id) ? (
        <form className="mb-3 grid gap-2 sm:grid-cols-2" onSubmit={async (e) => {
          e.preventDefault();
          try {
            const r = await sendOrQueue({ path: `/projects/${project.id}/daily-reports`, method: "POST", idempotencyKey: newIdempotencyKey(), label: t("media.daily_report"), body: clean(f) });
            if (r.queued) toast.info(t("offline.queued")); else toast.success(t("media.report_sent"));
            setF({ report_date: todayISO(), summary: "", blockers: "", tomorrow_plan: "" });
            list.reload();
          } catch (err) { toast.error(err); }
        }}>
          <TextField label={t("media.report_date")} type="date" required value={f.report_date} onChange={set("report_date")} />
          <span />
          <TextArea className="sm:col-span-2" label={t("media.work_done")} required value={f.summary} onChange={set("summary")} />
          <TextArea label={t("tasks.blocker")} value={f.blockers} onChange={set("blockers")} />
          <TextArea label={t("media.tomorrow_plan")} value={f.tomorrow_plan} onChange={set("tomorrow_plan")} />
          <Button type="submit" className="sm:col-span-2">{t("media.submit_report")}</Button>
        </form>
      ) : null}
      {list.error ? <ErrorNote error={list.error} /> : !list.data ? <Loading /> : items(list.data).length === 0 ? <Empty>{t("media.no_reports")}</Empty> :
        items(list.data).map((d) => (
          <Line key={d.id} item={d.id} title={fmtDate(d.report_date, locale)}
            hint={<>{d.summary}{d.blockers ? <span className="block text-bad">{d.blockers}</span> : null}
              {Object.keys(d.auto_facts ?? {}).length ? <span className="block">{Object.entries(d.auto_facts).map(([k, v]) => `${t(`facts.${k}`)}: ${v}`).join(" · ")}</span> : null}
              {d.client_summary ? <span className="block italic">{t("media.client_summary")}: {d.client_summary}</span> : null}
              {d.review_note ? <span className="block">{d.review_note}</span> : null}</>}
            right={<div className={ACTIONS_ROW}><StatusTag status={d.status} />
              <ViewButton of={{ kind: "daily_report", id: d.id }} />
              {d.status === "submitted" && can("updates.publish", project.id) ? <Button variant="secondary" className="min-h-8 px-2.5 text-xs"
                onClick={() => { setReview(d); setRvF({ decision: "approved", note: "", client_summary: "", publish: false }); }}>{t("common.review")}</Button> : null}
            </div>} />
        ))}
      <Modal open={review !== null} onClose={() => setReview(null)} title={t("media.review_report")} wide>
        {review ? <div className="mb-4 border-b border-line pb-4"><ReviewSheet of={{ kind: "daily_report", id: review.id }} /></div> : null}
        {review ? <form className="grid gap-3" onSubmit={async (e) => {
          e.preventDefault();
          if (await run(() => api.post(`/daily-reports/${review.id}/review`, { ...clean(rv), publish: Boolean(rv.publish) }), t("saved.report_review"))) { setReview(null); list.reload(); }
        }}>
          <SelectField label={t("common.decision")} value={rv.decision as string} onChange={setRv("decision")}
            options={[{ value: "approved", label: t("common.approve") }, { value: "returned", label: t("common.return") }]} />
          <TextArea label={t("common.note")} value={rv.note as string} onChange={setRv("note")} />
          {rv.decision === "approved" ? <>
            <Check label={t("media.publish_to_client")} checked={Boolean(rv.publish)} onChange={setRv("publish")} />
            {rv.publish ? <TextArea label={t("media.client_summary")} required value={rv.client_summary as string} onChange={setRv("client_summary")} hint={t("media.client_text_hint")} /> : null}
          </> : null}
          <Button type="submit" busy={busy}>{t("common.save")}</Button>
        </form> : null}
      </Modal>
    </Panel>
  );
}

function Documents({ project }: TabProps) {
  const { t, locale } = useI18n();
  const { can } = useSession();
  const { run } = useAction();
  const [history, setHistory] = useState(false);
  const list = useLoad((s) => api.get<Doc[]>(`/projects/${project.id}/documents${history ? "?include_history=true" : ""}`, s), [project.id, history]);
  const [f, set, setF] = useForm({ title: "", category: "drawing", client_visible: false, previous_id: "" });
  const [pct, setPct] = useState<number | null>(null);
  const manage = can("projects.manage", project.id) || can("design.manage", project.id);
  const upload = async (file: File | undefined) => {
    if (!file || !f.title) return;
    const form = new FormData();
    form.set("file", file);
    form.set("title", f.title as string);
    form.set("category", f.category as string);
    form.set("client_visible", String(Boolean(f.client_visible)));
    if (f.previous_id) form.set("previous_id", f.previous_id as string);
    if (await run(() => uploadWithProgress(`/projects/${project.id}/documents`, form, setPct), t("saved.document"))) {
      setF({ title: "", category: "drawing", client_visible: false, previous_id: "" });
      list.reload();
    }
    setPct(null);
  };
  return (
    <Panel title={t("media.documents")} actions={<Check label={t("media.show_history")} checked={history} onChange={(e) => setHistory(e.target.checked)} />}>
      {list.error ? <ErrorNote error={list.error} /> : !list.data ? <Loading /> : list.data.length === 0 ? <Empty>{t("media.no_documents")}</Empty> :
        list.data.map((d) => (
          <Line key={d.id} title={<a className="hover:underline" href={d.media.url} target="_blank" rel="noreferrer">{d.title} · v{d.version}</a>}
            hint={`${t(`doc_cat.${d.category}`)} · ${fmtDateTime(d.created_at, locale)}`}
            right={<div className={ACTIONS_ROW}>
              <span className={d.client_visible ? "tag-ok" : "tag-gray"}>{d.client_visible ? t("media.client_visible") : t("media.internal")}</span>
              {manage ? <ActionButton path={`/documents/${d.id}/visibility`} body={{ client_visible: !d.client_visible }}
                label={d.client_visible ? t("media.hide_from_client") : t("media.share_with_client")} variant="ghost" onDone={list.reload} /> : null}
            </div>} />
        ))}
      {manage ? (
        <div className="mt-3 grid gap-2 border-t border-line pt-3 sm:grid-cols-2 lg:grid-cols-4 lg:items-end">
          <TextField label={t("media.doc_title")} required value={f.title as string} onChange={set("title")} />
          <SelectField label={t("media.category")} value={f.category as string} onChange={set("category")} options={DOC_CATEGORIES.map((c) => ({ value: c, label: t(`doc_cat.${c}`) }))} />
          <SelectField label={t("media.new_version_of")} value={f.previous_id as string} onChange={set("previous_id")} placeholder={t("media.new_document")}
            options={(list.data ?? []).map((d) => ({ value: d.id, label: `${d.title} v${d.version}` }))} />
          <div>
            <Check label={t("media.share_with_client")} checked={Boolean(f.client_visible)} onChange={set("client_visible")} />
            <label className={`btn-primary min-h-9 px-3 text-xs ${f.title ? "cursor-pointer" : "pointer-events-none opacity-50"}`}>
              {pct !== null ? t("media.uploading", { pct }) : t("media.upload_document")}
              <input type="file" className="sr-only" accept="application/pdf,image/*" disabled={!f.title} onChange={(e) => void upload(e.target.files?.[0])} />
            </label>
          </div>
        </div>
      ) : null}
    </Panel>
  );
}

export function MediaTab(props: TabProps) {
  return (
    <div className="grid gap-4">
      <Photos {...props} />
      <Publications {...props} />
      <DailyReports {...props} />
      <Documents {...props} />
    </div>
  );
}
