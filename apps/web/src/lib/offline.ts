/**
 * Offline drafts. Field actions (attendance taps, work updates, daily reports) are queued in IndexedDB with a
 * stable idempotency key and replayed when the connection returns; the server de-duplicates on that key, so
 * a retry can never create a second record.
 */
import { ApiError, request } from "@/lib/api";

export type Draft = {
  id: string;
  path: string;
  method: "POST" | "PUT" | "PATCH";
  body: unknown;
  idempotencyKey: string;
  label: string;
  createdAt: string;
  /** Why the server did not accept it. */
  problem?: { status: number; code: string; messageKey: string; message: string };
};

const DB = "hyd-offline";
const STORE = "drafts";

function open(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const r = indexedDB.open(DB, 1);
    r.onupgradeneeded = () => r.result.createObjectStore(STORE, { keyPath: "id" });
    r.onsuccess = () => resolve(r.result);
    r.onerror = () => reject(r.error);
  });
}

async function tx<T>(mode: IDBTransactionMode, fn: (s: IDBObjectStore) => IDBRequest<T>): Promise<T> {
  const db = await open();
  return new Promise((resolve, reject) => {
    const t = db.transaction(STORE, mode);
    const req = fn(t.objectStore(STORE));
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
  });
}

export const listDrafts = () => tx<Draft[]>("readonly", (s) => s.getAll() as IDBRequest<Draft[]>);
export const saveDraft = (d: Draft) => tx("readwrite", (s) => s.put(d));
export const removeDraft = (id: string) => tx("readwrite", (s) => s.delete(id));
/** Removes every queued draft from this device (used on sign-out so nothing is left for the next user). */
export const clearDrafts = () => tx("readwrite", (s) => s.clear());

/** Sends now if online; otherwise (or on a network failure) keeps a draft for later. */
export async function sendOrQueue<T>(d: Omit<Draft, "id" | "createdAt">): Promise<{ queued: boolean; result?: T }> {
  const draft: Draft = { ...d, id: d.idempotencyKey, createdAt: new Date().toISOString() };
  if (typeof navigator !== "undefined" && !navigator.onLine) {
    await saveDraft(draft);
    return { queued: true };
  }
  try {
    const result = await request<T>(d.path, { method: d.method, body: d.body, idempotencyKey: d.idempotencyKey });
    return { queued: false, result };
  } catch (e) {
    if (e instanceof ApiError && e.status === 0) {
      await saveDraft(draft);
      return { queued: true };
    }
    throw e;
  }
}

/** Replays queued drafts in order. Validation failures stay queued with the reason so the person can act. */
export async function flushDrafts(): Promise<{ sent: number; failed: number; problem?: Draft["problem"] }> {
  let sent = 0;
  let failed = 0;
  let problem: Draft["problem"];
  const drafts = (await listDrafts()).sort((a, b) => a.createdAt.localeCompare(b.createdAt));
  for (const d of drafts) {
    try {
      await request(d.path, { method: d.method, body: d.body, idempotencyKey: d.idempotencyKey });
      await removeDraft(d.id);
      sent += 1;
    } catch (e) {
      if (e instanceof ApiError && e.status === 0) break; // still offline
      failed += 1;
      const { status = -1, code = "", messageKey = "", message } = e as Partial<ApiError> & Error;
      problem = { status, code, messageKey, message };
      await saveDraft({ ...d, problem });
    }
  }
  return { sent, failed, problem };
}
