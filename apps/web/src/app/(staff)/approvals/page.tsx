"use client";

import { ClipboardCheck, Send } from "lucide-react";

import { QueueList, type QueueItem } from "@/components/approval-queue";
import { Empty, ErrorNote, Loading, PageHead, Panel, useLoad } from "@/components/ui";
import { api } from "@/lib/api";
import { useI18n } from "@/lib/i18n";

export default function Approvals() {
  const { t } = useI18n();
  const mine = useLoad((s) => api.get<QueueItem[]>("/approvals", s), []);
  const sent = useLoad((s) => api.get<QueueItem[]>("/approvals/sent", s), []);
  return (
    <>
      <PageHead title={t("nav.approvals")} />
      <Panel title={t("approvals.for_you")} icon={ClipboardCheck} sub={t("approvals.subtitle")}>
        {mine.error ? <ErrorNote error={mine.error} onRetry={mine.reload} /> : !mine.data ? <Loading /> : mine.data.length === 0
          ? <Empty>{t("approvals.none")}</Empty> : <QueueList items={mine.data} onDone={mine.reload} decide />}
      </Panel>
      <Panel title={t("approvals.sent")} icon={Send}>
        {sent.error ? <ErrorNote error={sent.error} onRetry={sent.reload} /> : !sent.data ? <Loading /> : sent.data.length === 0
          ? <Empty>{t("approvals.sent_none")}</Empty> : <QueueList items={sent.data} onDone={sent.reload} />}
      </Panel>
    </>
  );
}
