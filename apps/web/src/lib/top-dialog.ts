import { useEffect, type RefObject } from "react";

/** The dialogs that are open, the last one on top. */
let open: HTMLDialogElement[] = [];
const listeners = new Set<() => void>();
const tell = () => listeners.forEach((f) => f());

export const subscribeTopDialog = (f: () => void) => { listeners.add(f); return () => { listeners.delete(f); }; };
export const getTopDialog = (): HTMLDialogElement | null => open[open.length - 1] ?? null;

/** Opens and closes a modal dialog, and lets messages know that they have to appear inside it. */
export function useModalDialog(ref: RefObject<HTMLDialogElement | null>, isOpen: boolean) {
  useEffect(() => {
    const d = ref.current;
    if (!d || !isOpen) return;
    if (!d.open) d.showModal();
    open = [...open, d];
    tell();
    return () => {
      open = open.filter((x) => x !== d);
      tell();
      if (d.open) d.close();
    };
  }, [ref, isOpen]);
}
