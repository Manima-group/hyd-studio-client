/**
 * Same-origin proxy to the Python API. Keeps session cookies first-party and lets the API origin be set at
 * runtime (HYD_API_ORIGIN) without rebuilding. Only /api/v1/* is forwarded.
 */
import type { NextRequest } from "next/server";

const ORIGIN = (process.env.HYD_API_ORIGIN ?? "http://localhost:8000").replace(/\/$/, "");
const FORWARD_REQUEST = ["accept", "accept-language", "content-type", "cookie", "x-csrf-token", "idempotency-key",
  "x-correlation-id", "user-agent"];
const DROP_RESPONSE = new Set(["content-encoding", "content-length", "transfer-encoding", "connection"]);

async function proxy(req: NextRequest, ctx: { params: Promise<{ path: string[] }> }) {
  const { path } = await ctx.params;
  if (path[0] !== "v1") return new Response("Not found", { status: 404 });
  const target = `${ORIGIN}/api/${path.map(encodeURIComponent).join("/")}${req.nextUrl.search}`;
  const headers = new Headers();
  for (const h of FORWARD_REQUEST) {
    const v = req.headers.get(h);
    if (v) headers.set(h, v);
  }
  const fwd = req.headers.get("x-forwarded-for");
  const real = req.headers.get("x-real-ip");
  if (fwd || real) headers.set("x-forwarded-for", fwd ?? real ?? "");
  const hasBody = !["GET", "HEAD"].includes(req.method);
  let upstream: Response;
  try {
    upstream = await fetch(target, {
      method: req.method,
      headers,
      body: hasBody ? await req.arrayBuffer() : undefined,
      redirect: "manual",
      cache: "no-store",
    });
  } catch {
    return Response.json({ error: { code: "service_unavailable", message: "Service unavailable", message_key: "errors.service_unavailable" } },
      { status: 503 });
  }
  const out = new Headers();
  upstream.headers.forEach((v, k) => {
    if (!DROP_RESPONSE.has(k) && k !== "set-cookie") out.set(k, v);
  });
  for (const c of upstream.headers.getSetCookie()) out.append("set-cookie", c);
  return new Response(upstream.body, { status: upstream.status, headers: out });
}

export const GET = proxy;
export const POST = proxy;
export const PUT = proxy;
export const PATCH = proxy;
export const DELETE = proxy;
export const dynamic = "force-dynamic";
