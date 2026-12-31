/**
 * Thin client for the HYD Studio API. Requests go to the same origin (`/api/v1/...`), which the Next.js
 * server proxies to the Python API, so session cookies stay first-party and HttpOnly.
 */

export type ApiErrorBody = {
  error: { code: string; message: string; message_key?: string; fields?: Record<string, string>; correlation_id?: string };
};

export class ApiError extends Error {
  status: number;
  code: string;
  messageKey: string;
  fields: Record<string, string>;
  correlationId?: string;

  constructor(status: number, body: ApiErrorBody | null, fallback: string) {
    super(body?.error?.message ?? fallback);
    this.status = status;
    // An answer without a body of ours comes from something in front of the API, e.g. while the app is being updated.
    this.code = body?.error?.code ?? (status === 0 ? "network_error" : status === 413 ? "upload_too_large" : status === 429 ? "rate_limited"
      : status >= 502 && status <= 504 ? "service_unavailable" : status >= 500 ? "internal_error" : "http_error");
    this.messageKey = body?.error?.message_key ?? `errors.${this.code}`;
    this.fields = body?.error?.fields ?? {};
    this.correlationId = body?.error?.correlation_id;
  }
}

let staffCsrf = "";
let portalCsrf = "";

export function setCsrf(token: string, scope: "staff" | "portal" = "staff") {
  if (scope === "staff") staffCsrf = token;
  else portalCsrf = token;
}

export function newIdempotencyKey(): string {
  return typeof crypto !== "undefined" && "randomUUID" in crypto
    ? crypto.randomUUID()
    : `${Date.now()}-${Math.random().toString(36).slice(2)}`;
}

const listeners = new Set<() => void>();
/** Calls back after every change that was saved, so that counts elsewhere on the screen can follow. */
export function onChange(fn: () => void): () => void {
  listeners.add(fn);
  return () => { listeners.delete(fn); };
}

const signedOutListeners = new Set<() => void>();
/** Calls back when the server no longer knows a staff member who was working. */
export function onSignedOut(fn: () => void): () => void {
  signedOutListeners.add(fn);
  return () => { signedOutListeners.delete(fn); };
}
function failed(path: string, status: number, body: ApiErrorBody | null, fallback: string): ApiError {
  const e = new ApiError(status, body, fallback);
  if (e.code === "unauthenticated" && !path.startsWith("/portal/")) signedOutListeners.forEach((fn) => fn());
  return e;
}

type Options = {
  method?: string;
  body?: unknown;
  form?: FormData;
  idempotencyKey?: string;
  signal?: AbortSignal;
  raw?: boolean;
};

export async function request<T = unknown>(path: string, opts: Options = {}): Promise<T> {
  const method = (opts.method ?? (opts.body !== undefined || opts.form ? "POST" : "GET")).toUpperCase();
  const portal = path.startsWith("/portal/");
  const headers: Record<string, string> = { Accept: "application/json" };
  if (method !== "GET" && method !== "HEAD") headers["x-csrf-token"] = portal ? portalCsrf : staffCsrf;
  if (opts.idempotencyKey) headers["idempotency-key"] = opts.idempotencyKey;
  let body: BodyInit | undefined;
  if (opts.form) body = opts.form;
  else if (opts.body !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(opts.body);
  }
  let res: Response;
  try {
    res = await fetch(`/api/v1${path}`, { method, headers, body, credentials: "same-origin", signal: opts.signal, cache: "no-store" });
  } catch (e) {
    if ((e as Error).name === "AbortError") throw e;
    throw new ApiError(0, null, "Network unavailable");
  }
  if (!res.ok) {
    let parsed: ApiErrorBody | null = null;
    try {
      parsed = (await res.json()) as ApiErrorBody;
    } catch {
      parsed = null;
    }
    throw failed(path, res.status, parsed, res.statusText);
  }
  if (method !== "GET" && method !== "HEAD") listeners.forEach((fn) => fn());
  if (opts.raw) return res as unknown as T;
  if (res.status === 204) return undefined as T;
  const type = res.headers.get("content-type") ?? "";
  return (type.includes("application/json") ? await res.json() : await res.text()) as T;
}

export const api = {
  get: <T = unknown>(path: string, signal?: AbortSignal) => request<T>(path, { signal }),
  post: <T = unknown>(path: string, body?: unknown, idempotencyKey?: string) =>
    request<T>(path, { method: "POST", body: body ?? {}, idempotencyKey }),
  put: <T = unknown>(path: string, body: unknown) => request<T>(path, { method: "PUT", body }),
  patch: <T = unknown>(path: string, body: unknown) => request<T>(path, { method: "PATCH", body }),
  upload: <T = unknown>(path: string, form: FormData) => request<T>(path, { method: "POST", form }),
};

/** Builds a query string from defined values only. */
export function qs(params: Record<string, string | number | boolean | undefined | null>): string {
  const u = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== null && v !== "") u.set(k, String(v));
  const s = u.toString();
  return s ? `?${s}` : "";
}

export type Page<T> = { items: T[]; total: number; limit: number; offset: number };
export const items = <T,>(x: T[] | Page<T> | undefined): T[] => (!x ? [] : Array.isArray(x) ? x : x.items);

/** Multipart upload with progress (fetch cannot report upload progress). */
export function uploadWithProgress<T = unknown>(path: string, form: FormData, onProgress?: (pct: number) => void): Promise<T> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", `/api/v1${path}`);
    xhr.withCredentials = true;
    xhr.setRequestHeader("x-csrf-token", path.startsWith("/portal/") ? portalCsrf : staffCsrf);
    xhr.setRequestHeader("Accept", "application/json");
    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable && onProgress) onProgress(Math.round((e.loaded / e.total) * 100));
    };
    xhr.onerror = () => reject(new ApiError(0, null, "Network unavailable"));
    xhr.onload = () => {
      let parsed: unknown = null;
      try {
        parsed = JSON.parse(xhr.responseText);
      } catch {
        parsed = null;
      }
      if (xhr.status >= 200 && xhr.status < 300) resolve(parsed as T);
      else reject(failed(path, xhr.status, parsed as ApiErrorBody | null, xhr.statusText));
    };
    xhr.send(form);
  });
}
