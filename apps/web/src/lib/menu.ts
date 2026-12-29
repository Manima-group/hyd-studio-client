import { useEffect, useSyncExternalStore } from "react";

let current: string | null = null;
const listeners = new Set<() => void>();
const set = (href: string | null) => { current = href; listeners.forEach((f) => f()); };
const subscribe = (f: () => void) => { listeners.add(f); return () => { listeners.delete(f); }; };

/** The menu item to mark when it is not the one the address suggests. */
export const useMenuItem = () => useSyncExternalStore(subscribe, () => current, () => null);

/** Marks another menu item while the calling page is open, e.g. Quotations for a quotation that is no project yet. */
export function useMarkMenu(href: string | null) {
  useEffect(() => { set(href); return () => set(null); }, [href]);
}
