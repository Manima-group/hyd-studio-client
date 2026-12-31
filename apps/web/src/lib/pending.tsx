"use client";

import { usePathname } from "next/navigation";
import { createContext, useContext, useEffect, useState, type ReactNode } from "react";

import { api, onChange } from "@/lib/api";

export type PendingItem = {
  id: string; act: "do" | "check"; kind: string; title: string; link: string; project_id: string | null; project_code: string | null; lead: boolean;
};
type Pending = { menu: Record<string, number>; projects: Record<string, Record<string, number>>; items: PendingItem[]; ready?: boolean };
const NONE: Pending = { menu: {}, projects: {}, items: [] };
const PendingContext = createContext<Pending>(NONE);

/** What waits for the signed-in person. Read again on every page, after each change they make, and once a minute. */
export function PendingProvider({ active, children }: { active: boolean; children: ReactNode }) {
  const pathname = usePathname();
  const [pending, setPending] = useState<Pending>(NONE);
  useEffect(() => {
    if (!active) return;
    let timer = 0;
    let stopped = false;
    const load = () => api.get<Pending>("/pending").then((r) => { if (!stopped) setPending({ ...r, ready: true }); })
      .catch(() => { if (!stopped) setPending((p) => ({ ...p, ready: true })); });
    const soon = () => { window.clearTimeout(timer); timer = window.setTimeout(load, 300); };
    void load();
    const off = onChange(soon);
    const id = window.setInterval(load, 60000);
    return () => { stopped = true; off(); window.clearTimeout(timer); window.clearInterval(id); };
  }, [active, pathname]);
  return <PendingContext.Provider value={pending}>{children}</PendingContext.Provider>;
}

export const usePending = () => useContext(PendingContext);
export const pendingIn = (p: Pending, projectId: string) => Object.values(p.projects[projectId] ?? {}).reduce((a, n) => a + n, 0);
