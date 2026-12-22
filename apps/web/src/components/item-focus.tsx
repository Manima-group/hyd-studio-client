"use client";

import { usePathname, useSearchParams } from "next/navigation";
import { useEffect, useState } from "react";

import { ReviewSheet } from "@/components/review-sheet";
import { Modal } from "@/components/ui";
import { useI18n } from "@/lib/i18n";

const TICK = 150;
const GIVE_UP = 5000;

/**
 * Leads to the record a notification is about. The address carries its id as `item`: once the row with that id is on the
 * screen it is scrolled into view and marked. A record that is no longer in the list, for example because it has been dealt
 * with, is opened in a dialog instead.
 */
export function ItemFocus() {
  const { t } = useI18n();
  const path = usePathname();
  const search = useSearchParams();
  const item = search.get("item");
  const kind = search.get("kind");
  const [missing, setMissing] = useState<{ kind: string; id: string } | null>(null);

  useEffect(() => {
    if (!item) return;
    let row: HTMLElement | null = null;
    let waited = 0;
    const show = () => row?.scrollIntoView({ block: "center" });
    const timer = window.setInterval(() => {
      waited += TICK;
      if (row) { // lists above it may still have been loading, so settle once more
        if (waited < 900) return;
        window.clearInterval(timer);
        show();
        return;
      }
      const el = document.querySelector<HTMLElement>(`[data-item="${CSS.escape(item)}"]`);
      row = el?.closest<HTMLElement>("[data-row], .panel") ?? null;
      if (row) {
        row.setAttribute("data-found", "");
        row.tabIndex = -1;
        row.focus({ preventScroll: true });
        show();
        waited = 0;
      } else if (waited >= GIVE_UP) {
        window.clearInterval(timer);
        if (kind) setMissing({ kind, id: item });
      }
    }, TICK);
    return () => { window.clearInterval(timer); row?.removeAttribute("data-found"); setMissing(null); };
  }, [item, kind, path]);

  return (
    <Modal open={missing !== null} onClose={() => setMissing(null)} title={missing ? t(`approval_kind.${missing.kind}`) : ""} wide>
      {missing ? <ReviewSheet of={missing} /> : null}
    </Modal>
  );
}
