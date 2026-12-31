"use client";

import { useEffect, useSyncExternalStore } from "react";

type Title = { title: string; crumb?: string } | null;
let current: Title = null;
const listeners = new Set<() => void>();
const set = (v: Title) => { current = v; listeners.forEach((f) => f()); };
const subscribe = (f: () => void) => { listeners.add(f); return () => { listeners.delete(f); }; };

/** What the open page is called, for the header. Null until the page has said so. */
export const usePageTitle = () => useSyncExternalStore(subscribe, () => current, () => null);

/** Names the page in the header and in the browser tab. `crumb` is the small line above it. */
export function useSetPageTitle(title: string, crumb?: string) {
  useEffect(() => {
    set({ title, crumb });
    document.title = `${title} · HYD Studio`;
    return () => set(null);
  }, [title, crumb]);
}
