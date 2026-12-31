import { ApiError } from "@/lib/api";

const MAX_PER_PAGE = 5;
const sent = new Set<string>();

/** The page is older than the server: a part of the app it asks for was replaced by an update. */
export const isOldPage = (e: unknown) => /ChunkLoadError|Loading chunk|dynamically imported module|Failed to load chunk/i.test(`${(e as Error)?.name} ${(e as Error)?.message}`);

/** Loads the page again, once in ten seconds at most. Returns false when that has just been tried. */
export function reloadOldPage(): boolean {
  try {
    if (Date.now() - Number(window.sessionStorage.getItem("hyd.reloaded") ?? 0) < 10_000) return false;
    window.sessionStorage.setItem("hyd.reloaded", String(Date.now()));
  } catch {
    return false;
  }
  window.location.reload();
  return true;
}

/**
 * Browser extensions run code in every page, and their failures reach the page's own error events. Ours are always errors
 * with a trace through the app's files; an extension's name its own files, or are bare texts with no trace at all.
 */
export function isFromApp(e: unknown): boolean {
  const stack = (e as Error | undefined)?.stack;
  return typeof stack === "string" && stack.includes("/_next/static/") && !/\b[a-z-]*extension:\/\//.test(stack);
}

/** Tells the server about a mistake in the app itself, for the list at /errors. Answers of the API are recorded there already. */
export function reportError(e: unknown) {
  if (e instanceof ApiError || (e as Error)?.name === "AbortError") return;
  const err = e instanceof Error ? e : new Error(String(e));
  const key = `${err.name}|${err.message}`;
  if (sent.has(key) || sent.size >= MAX_PER_PAGE || process.env.NODE_ENV !== "production") return;
  sent.add(key);
  void fetch("/api/v1/client-errors", {
    method: "POST", keepalive: true, headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ kind: err.name.slice(0, 120), message: err.message.slice(0, 2000), stack: (err.stack ?? "").slice(0, 10_000),
      path: window.location.pathname.slice(0, 300) }),
  }).catch(() => undefined);
}
