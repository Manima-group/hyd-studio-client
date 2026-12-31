"use client";

import { ChevronRight } from "lucide-react";
import Link from "next/link";

import { Button, Empty, ErrorNote, Line, Loading, PageHead, Pager, Panel, useAction } from "@/components/ui";
import { api, type Page } from "@/lib/api";
import { fmtDateTime } from "@/lib/format";
import { useI18n } from "@/lib/i18n";
import { usePaged } from "@/lib/paged";
import { resolveLink } from "@/lib/links";

type N = { id: string; kind: string; title: string; body: string | null; link: string | null; project_id: string | null; read_at: string | null; created_at: string };

export default function Notifications() {
  const { t, locale } = useI18n();
  const { run, busy } = useAction();
  const res = usePaged<N, Page<N> & { unread: number }>("/notifications");
  return (
    <>
      <PageHead title={t("notifications.title")} actions={res.data?.unread ? <Button variant="secondary" busy={busy}
        onClick={async () => { if (await run(() => api.post("/notifications/read-all"))) res.reload(); }}>{t("notifications.mark_all")}</Button> : null} />
      <Panel>
        {res.error ? <ErrorNote error={res.error} /> : !res.data ? <Loading /> : res.data.items.length === 0 ? <Empty>{t("notifications.none")}</Empty> :
          res.data.items.map((n) => (
            <Link key={n.id} href={resolveLink(n.link, n.project_id)} className="-mx-2 block rounded-lg px-2 hover:bg-[#f6f6f1]"
              onClick={() => { if (!n.read_at) void api.post(`/notifications/${n.id}/read`); }}>
              <Line title={<span className={n.read_at ? "font-normal" : ""}>{tOrTitle(t, n)}</span>}
                hint={<>{n.body}<span className="block">{fmtDateTime(n.created_at, locale)}</span></>}
                right={<span className="flex items-center gap-2">{!n.read_at ? <span className="tag-info">{t("notifications.new")}</span> : null}
                  <ChevronRight size={16} aria-hidden /></span>} />
            </Link>
          ))}
        <Pager page={res.data} onChange={res.setOffset} />
      </Panel>
    </>
  );
}

/** Notification titles are stored in English by the server; a known kind is shown in the person's language instead. */
function tOrTitle(t: (k: string) => string, n: N): string {
  const k = `notification.${n.kind}`;
  const s = t(k);
  return s === n.kind.split(".").pop()!.replace(/_/g, " ") ? n.title : s;
}
