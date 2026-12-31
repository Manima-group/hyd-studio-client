"use client";

import { Building2 } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";

import { TodoPanel } from "@/components/todo-panel";
import {
  Button, Count, Empty, ErrorNote, Loading, Modal, PageHead, Pager, Panel, Progress, SelectField, StatusTag, TextField, useAction, useLoad,
} from "@/components/ui";
import { Num, Row, Table } from "@/components/ui/table";
import { api, items, qs, type Page } from "@/lib/api";
import { inr } from "@/lib/format";
import { useUsers } from "@/lib/hooks";
import { useDebounced } from "@/lib/hooks";
import { usePaged } from "@/lib/paged";
import { useI18n } from "@/lib/i18n";
import { pendingIn, usePending } from "@/lib/pending";
import { useSession } from "@/lib/session";

export type Project = {
  id: string; code: string; title: string; status: string; client_id: string; client_name: string; property_id: string | null;
  manager_user_id: string | null; manager_name: string | null; site_address: string | null; site_latitude: number | null; site_longitude: number | null; site_map_url: string | null;
  directions_url: string | null; start_date: string | null;
  target_handover: string | null; revised_handover: string | null; published_progress: string; published_progress_at: string | null;
  contract_value?: string; contract_net?: string; contract_tax?: string; manager_contact_phone: string | null; notes: string | null;
  verified_progress?: string; accepted_quotation_version_id: string | null; enquiry_id: string | null; row_version: number;
};
const STATUSES = ["planned", "mobilizing", "active", "on_hold", "quality_inspection", "handover_ready", "handed_over", "cancelled", "archived"];

function NewProject({ onDone }: { onDone: (id: string) => void }) {
  const { t } = useI18n();
  const users = useUsers();
  const { run, busy, fieldErrors } = useAction();
  const [q, setQ] = useState("");
  const search = useDebounced(q);
  const clients = useLoad((s) => api.get<Page<{ id: string; name: string }>>(`/clients${qs({ q: search, limit: 20 })}`, s).then(items), [search]);
  const [f, setF] = useState({ title: "", client_id: "", manager_user_id: "", site_address: "", start_date: "", target_handover: "", manager_contact_phone: "" });
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value });
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    const r = await run(() => api.post<{ id: string }>("/projects", Object.fromEntries(Object.entries(f).map(([k, v]) => [k, v || null]))),
      t("projects.created"));
    if (r) onDone(r.id);
  };
  return (
    <form onSubmit={submit} className="grid gap-3 sm:grid-cols-2">
      <TextField className="sm:col-span-2" label={t("projects.title_field")} required value={f.title} onChange={set("title")} error={fieldErrors.title} />
      <TextField label={t("common.search")} value={q} onChange={(e) => setQ(e.target.value)} />
      <SelectField label={t("clients.client")} required value={f.client_id} onChange={set("client_id")} placeholder={t("common.choose")}
        options={(clients.data ?? []).map((c) => ({ value: c.id, label: c.name }))} />
      <SelectField label={t("projects.manager")} value={f.manager_user_id} onChange={set("manager_user_id")} placeholder={t("common.choose")}
        options={users.map((u) => ({ value: u.id, label: u.display_name }))} />
      <TextField label={t("projects.manager_phone")} type="tel" value={f.manager_contact_phone} onChange={set("manager_contact_phone")} />
      <TextField label={t("projects.start_date")} type="date" value={f.start_date} onChange={set("start_date")} />
      <TextField label={t("projects.target_handover")} type="date" value={f.target_handover} onChange={set("target_handover")} />
      <TextField className="sm:col-span-2" label={t("projects.site_address")} value={f.site_address} onChange={set("site_address")} />
      <Button type="submit" busy={busy} className="sm:col-span-2">{t("common.create")}</Button>
    </form>
  );
}

export default function Projects() {
  const pending = usePending();
  const { t } = useI18n();
  const router = useRouter();
  const { can } = useSession();
  const [status, setStatus] = useState("");
  const [q, setQ] = useState("");
  const [creating, setCreating] = useState(false);
  const money = can("finance.view");
  const list = usePaged<Project>("/projects", { status, q });
  return (
    <>
      <PageHead title={t("projects.title")} />
      {/* together, so that what waits does not push the list down once it arrives */}
      {!pending.ready ? <Loading /> : <>
      <TodoPanel />
      <Panel title={t("projects.title")} icon={Building2} actions={can("projects.manage") ? <Button onClick={() => setCreating(true)}>{t("projects.new")}</Button> : null}>
        <div className="mb-3 grid gap-2 sm:grid-cols-[1fr_220px]">
          <TextField label={t("common.search")} value={q} onChange={(e) => setQ(e.target.value)} />
          <SelectField label={t("common.status")} value={status} onChange={(e) => setStatus(e.target.value)} placeholder={t("common.all")}
            options={STATUSES.map((s) => ({ value: s, label: t(`status.${s}`) }))} />
        </div>
        {list.error ? <ErrorNote error={list.error} onRetry={list.reload} /> : !list.data ? <Loading /> :
          list.data.items.length === 0 ? <Empty>{t("projects.none")}</Empty> : (
            <Table label={t("projects.title")} head={[t("projects.project"), t("clients.client"), t("attendance.site"), t("projects.progress"),
              ...(money ? [{ label: t("finance.contract_value"), num: true as const }] : []), t("common.status"), ""]}>
              {list.data.items.map((p) => (
                <Row key={p.id} title={<Link href={`/projects/${p.id}`} className="hover:underline">{p.title}<Count n={pendingIn(pending, p.id)} className="ml-2" /></Link>} hint={p.code}>
                  <td>{p.client_name}</td>
                  <td className="max-w-56">{p.site_address ?? "—"}</td>
                  <td className="min-w-32"><Progress value={p.verified_progress ?? 0} label={t("projects.progress")} />
                    <span className="text-[11.5px] text-muted">{Math.round(Number(p.verified_progress ?? 0))}%</span></td>
                  {money ? <Num>{Number(p.contract_value) ? inr(p.contract_value) : <span className="text-muted">{t("projects.not_approved_yet")}</span>}</Num> : null}
                  <td><StatusTag status={p.status} /></td>
                  <td><Link href={`/projects/${p.id}`} className="btn-primary min-h-8 px-2.5 text-xs" aria-label={`${t("portal.open")}: ${p.title}`}>{t("portal.open")}</Link></td>
                </Row>
              ))}
            </Table>
          )}
        <Pager page={list.data} onChange={list.setOffset} />
      </Panel>
      </>}
      <Modal open={creating} onClose={() => setCreating(false)} title={t("projects.new")} wide>
        <NewProject onDone={(id) => router.push(`/projects/${id}`)} />
      </Modal>
    </>
  );
}
