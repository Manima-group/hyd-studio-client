import { ApiError, api, qs, setCsrf } from "@/lib/api";

type Call = { url: string; init: RequestInit };
let calls: Call[] = [];

function mockFetch(status: number, body: unknown) {
  calls = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init: RequestInit) => {
    calls.push({ url, init });
    return new Response(body === undefined ? null : JSON.stringify(body), {
      status, headers: { "content-type": "application/json" },
    });
  }));
}

afterEach(() => vi.unstubAllGlobals());

describe("api client", () => {
  it("sends the staff CSRF token and idempotency key on writes", async () => {
    setCsrf("staff-token");
    setCsrf("portal-token", "portal");
    mockFetch(200, { ok: true });
    await api.post("/payments", { amount: "10.00" }, "key-1");
    const h = calls[0].init.headers as Record<string, string>;
    expect(calls[0].url).toBe("/api/v1/payments");
    expect(h["x-csrf-token"]).toBe("staff-token");
    expect(h["idempotency-key"]).toBe("key-1");
  });
  it("uses the portal token for portal paths and none for reads", async () => {
    mockFetch(200, {});
    await api.post("/portal/feedback", { body: "hi" });
    expect((calls[0].init.headers as Record<string, string>)["x-csrf-token"]).toBe("portal-token");
    await api.get("/projects");
    expect((calls[1].init.headers as Record<string, string>)["x-csrf-token"]).toBeUndefined();
  });
  it("raises a typed error with the server's translation key", async () => {
    mockFetch(409, { error: { code: "conflict", message: "changed", message_key: "errors.conflict" } });
    const err = (await api.get("/x").catch((e: unknown) => e)) as ApiError;
    expect(err).toBeInstanceOf(ApiError);
    expect(err.status).toBe(409);
    expect(err.messageKey).toBe("errors.conflict");
  });
  it("reports network failures as status 0", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => { throw new TypeError("offline"); }));
    const err = (await api.get("/x").catch((e: unknown) => e)) as ApiError;
    expect(err.status).toBe(0);
    expect(err.code).toBe("network_error");
  });
  it("builds query strings from defined values only", () => {
    expect(qs({ a: 1, b: undefined, c: "", d: false, e: null })).toBe("?a=1&d=false");
    expect(qs({})).toBe("");
  });
});
