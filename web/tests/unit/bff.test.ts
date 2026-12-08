import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { clientIp } from "@/lib/server/backend";
import { proxyToBackend } from "@/lib/server/bff";
import { resetRefreshState } from "@/lib/server/refresh";

import { BACKEND, TOKENS, json, mockBackend, req, setEnv } from "./helpers";

const AUTH = { gis_at: "old-access", gis_rt: "old-refresh", gis_sess: "1" };

beforeEach(() => {
  setEnv();
  resetRefreshState();
});
afterEach(() => vi.unstubAllGlobals());

function bff(path: string, init: Parameters<typeof req>[1] = {}) {
  const url = new URL(`http://x${path}`);
  const segments = url.pathname.split("/").filter(Boolean).map(decodeURIComponent);
  return proxyToBackend(req(`/api/bff${path}`, init), segments);
}

describe("BFF proxy", () => {
  it("adds the Authorization header from the httpOnly cookie and forwards the query", async () => {
    const calls = mockBackend(() => json(200, { results: [] }));
    const res = await bff("/stocks/search?q=apple", { cookies: AUTH });
    expect(res.status).toBe(200);
    expect(calls).toHaveLength(1);
    expect(calls[0]!.url).toBe(`${BACKEND}/api/v1/stocks/search?q=apple`);
    expect(calls[0]!.headers.get("authorization")).toBe("Bearer old-access");
    expect(res.headers.get("cache-control")).toBe("no-store");
    expect(res.headers.get("set-cookie")).toBeNull();
  });

  it("passes the JSON body and status through", async () => {
    const calls = mockBackend(() => json(201, { id: "w1", name: "Tech" }));
    const res = await bff("/watchlists", { method: "POST", cookies: AUTH, body: { name: "Tech" } });
    expect(res.status).toBe(201);
    expect(await res.json()).toEqual({ id: "w1", name: "Tech" });
    expect(calls[0]!.body).toBe('{"name":"Tech"}');
    expect(calls[0]!.headers.get("content-type")).toBe("application/json");
  });

  it("refreshes once on a 401, retries once, and sets the new cookies", async () => {
    const calls = mockBackend((c) => {
      if (c.url.endsWith("/auth/refresh")) return json(200, TOKENS);
      return c.headers.get("authorization") === "Bearer new-access" ? json(200, { ok: 1 }) : json(401, { detail: "Invalid or expired token" });
    });
    const res = await bff("/users/me", { cookies: AUTH });
    expect(res.status).toBe(200);
    expect(calls.map((c) => c.url.replace(BACKEND, ""))).toEqual(["/api/v1/users/me", "/api/v1/auth/refresh", "/api/v1/users/me"]);
    expect(JSON.parse(calls[1]!.body!)).toEqual({ refresh_token: "old-refresh" });
    const access = res.cookies.get("gis_at")!;
    const refresh = res.cookies.get("gis_rt")!;
    expect(access).toMatchObject({ value: "new-access", httpOnly: true, path: "/", sameSite: "lax", maxAge: 900 });
    expect(refresh).toMatchObject({ value: "new-refresh", httpOnly: true, path: "/api" });
    expect(res.headers.get("set-cookie")).toContain("HttpOnly");
    // Tokens never appear in the body the browser reads.
    expect(await res.text()).not.toContain("new-access");
  });

  it("only retries once: a second 401 is passed through and keeps the session", async () => {
    const calls = mockBackend((c) => (c.url.endsWith("/auth/refresh") ? json(200, TOKENS) : json(401, { detail: "Invalid code" })));
    const res = await bff("/auth/2fa/verify", { method: "POST", cookies: AUTH, body: { code: "000000" } });
    expect(res.status).toBe(401);
    expect(calls).toHaveLength(3);
    expect(res.cookies.get("gis_at")?.value).toBe("new-access"); // rotated, not cleared
  });

  it("a failed refresh clears every auth cookie and answers session_expired", async () => {
    mockBackend((c) => (c.url.endsWith("/auth/refresh") ? json(401, { detail: "Invalid or expired refresh token" }) : json(401, {})));
    const res = await bff("/alerts", { cookies: AUTH });
    expect(res.status).toBe(401);
    expect(await res.json()).toMatchObject({ code: "session_expired" });
    for (const name of ["gis_at", "gis_rt", "gis_sess", "gis_mfa"]) {
      expect(res.cookies.get(name)).toMatchObject({ value: "", maxAge: 0 });
    }
  });

  it("refreshes before calling when only the refresh cookie is left", async () => {
    const calls = mockBackend((c) => (c.url.endsWith("/auth/refresh") ? json(200, TOKENS) : json(200, { items: [] })));
    const res = await bff("/watchlists", { cookies: { gis_rt: "old-refresh" } });
    expect(res.status).toBe(200);
    expect(calls.map((c) => c.url.split("/api/v1")[1])).toEqual(["/auth/refresh", "/watchlists"]);
    expect(calls[1]!.headers.get("authorization")).toBe("Bearer new-access");
  });

  it("concurrent 401s share ONE refresh (the backend treats reuse as theft)", async () => {
    let refreshes = 0;
    mockBackend(async (c) => {
      if (c.url.endsWith("/auth/refresh")) {
        refreshes += 1;
        await new Promise((r) => setTimeout(r, 20));
        return json(200, TOKENS);
      }
      return c.headers.get("authorization") === "Bearer new-access" ? json(200, { ok: 1 }) : json(401, {});
    });
    const paths = ["/users/me", "/watchlists", "/alerts", "/notifications", "/market/overview", "/stocks/AAPL/quote"];
    const results = await Promise.all(paths.map((p) => bff(p, { cookies: AUTH })));
    expect(results.map((r) => r.status)).toEqual(paths.map(() => 200));
    expect(refreshes).toBe(1);
    // A late request that still carries the old refresh token reuses the result too.
    const late = await bff("/users/me", { cookies: AUTH });
    expect(late.status).toBe(200);
    expect(refreshes).toBe(1);
  });

  it("keeps the cookies when the backend is down during refresh", async () => {
    mockBackend((c) => (c.url.endsWith("/auth/refresh") ? json(503, {}) : json(401, {})));
    const res = await bff("/alerts", { cookies: AUTH });
    expect(res.status).toBe(503);
    expect(res.cookies.get("gis_rt")).toBeUndefined();
  });

  it("without any session cookie answers 401 without calling the backend", async () => {
    const calls = mockBackend(() => json(200, {}));
    const res = await bff("/users/me");
    expect(res.status).toBe(401);
    expect(calls).toHaveLength(0);
  });

  it.each([
    ["GET", "/internal/telegram/me"],
    ["POST", "/internal/telegram/link"],
    ["GET", "/internal"],
    ["POST", "/auth/refresh"],
    ["POST", "/auth/login"],
    ["POST", "/auth/logout"],
    ["POST", "/auth/2fa/login"],
    ["GET", "/stocks/..%2Finternal%2Ftelegram%2Fme"],
    ["GET", "/stocks/%2E%2E/internal"],
    ["GET", "/health"],
    ["DELETE", "/users/me"],
    ["GET", "/stocks/AAPL/quote/extra"],
    ["GET", "/admin"],
    ["PUT", "/admin/session"],
    ["DELETE", "/admin/invites"],
    ["POST", "/admin/users/abc/promote"],
    ["POST", "/admin/users/abc/role"],
    ["GET", "/admin/../internal/telegram/me"],
    ["POST", "/access-requests"],
  ])("blocks %s %s (not on the allowlist)", async (method, path) => {
    const calls = mockBackend(() => json(200, {}));
    const res = await bff(path, { method, cookies: AUTH, body: method === "GET" || method === "DELETE" ? undefined : {} });
    expect(res.status).toBe(404);
    expect(calls).toHaveLength(0);
  });

  it("rejects a cross-origin POST with 403 and never calls the backend", async () => {
    const calls = mockBackend(() => json(201, {}));
    const evil = await bff("/alerts", { method: "POST", cookies: AUTH, origin: "https://evil.example", body: {} });
    expect(evil.status).toBe(403);
    expect(await evil.json()).toMatchObject({ code: "forbidden_origin" });
    const missing = await bff("/watchlists/abc", { method: "DELETE", cookies: AUTH, origin: null });
    expect(missing.status).toBe(403);
    const lookalike = await bff("/alerts", { method: "POST", cookies: AUTH, origin: "http://site.test.evil.example", body: {} });
    expect(lookalike.status).toBe(403);
    expect(calls).toHaveLength(0);
    // Same origin passes; GETs don't need an Origin.
    expect((await bff("/alerts", { method: "POST", cookies: AUTH, body: {} })).status).toBe(201);
    expect((await bff("/alerts", { cookies: AUTH, origin: null })).status).toBe(201);
  });

  it("forwards the Nginx X-Real-IP only behind a trusted proxy, never a client X-Forwarded-For", async () => {
    const calls = mockBackend(() => json(200, {}));
    const spoof = { "x-forwarded-for": "6.6.6.6", "x-real-ip": "203.0.113.9", "user-agent": "UA/1" };
    await bff("/users/me", { cookies: AUTH, headers: spoof });
    expect(calls[0]!.headers.get("x-forwarded-for")).toBeNull(); // no trusted proxy: send nothing
    expect(calls[0]!.headers.get("user-agent")).toBe("UA/1");
    setEnv({ TRUST_PROXY_HEADERS: "true" });
    await bff("/users/me", { cookies: AUTH, headers: spoof });
    expect(calls[1]!.headers.get("x-forwarded-for")).toBe("203.0.113.9");
    // Only a client X-Forwarded-For (no X-Real-IP): nothing is forwarded.
    await bff("/users/me", { cookies: AUTH, headers: { "x-forwarded-for": "6.6.6.6" } });
    expect(calls[2]!.headers.get("x-forwarded-for")).toBeNull();
  });

  it.each([
    ["203.0.113.9", "203.0.113.9"],
    ["2001:DB8::1", "2001:db8::1"],
    ["999.1.1.1", null],
    ["1.2.3.4, 5.6.7.8", null],
    ["evil\r\nx: y", null],
    ["", null],
  ])("validates X-Real-IP %j", (raw, expected) => {
    setEnv({ TRUST_PROXY_HEADERS: "true" });
    expect(clientIp(new Headers({ "x-real-ip": raw.replace("\r\n", " ") }))).toBe(expected);
  });

  it("syncs the language cookie from the profile", async () => {
    mockBackend(() => json(200, { language: "uz", timezone: "Asia/Tashkent" }));
    const res = await bff("/users/me", { method: "PATCH", cookies: AUTH, body: { language: "uz" } });
    expect(res.cookies.get("NEXT_LOCALE")?.value).toBe("uz");
  });
});

describe("delete account route", () => {
  beforeEach(() => setEnv());
  afterEach(() => vi.unstubAllGlobals());
  it("is allowed as POST only", async () => {
    const { allowedBackendPath } = await import("@/lib/server/allowlist");
    expect(allowedBackendPath("POST", ["users", "me", "delete"])).toBe("users/me/delete");
    expect(allowedBackendPath("GET", ["users", "me", "delete"])).toBeFalsy();
    expect(allowedBackendPath("DELETE", ["users", "me"])).toBeFalsy();
  });
});

describe("admin routes through the BFF", () => {
  it.each([
    ["GET", "/admin/session"],
    ["POST", "/admin/session"],
    ["DELETE", "/admin/session"],
    ["GET", "/admin/status"],
    ["GET", "/admin/invites"],
    ["POST", "/admin/invites"],
    ["POST", "/admin/invites/0b6c2a0e-8f7e-4c4f-9a43-0c5d1f1d2e3f/revoke"],
    ["GET", "/admin/requests"],
    ["POST", "/admin/requests/0b6c2a0e-8f7e-4c4f-9a43-0c5d1f1d2e3f/approve"],
    ["POST", "/admin/requests/0b6c2a0e-8f7e-4c4f-9a43-0c5d1f1d2e3f/reject"],
    ["GET", "/admin/users"],
    ["POST", "/admin/users/0b6c2a0e-8f7e-4c4f-9a43-0c5d1f1d2e3f/disable"],
    ["POST", "/admin/users/0b6c2a0e-8f7e-4c4f-9a43-0c5d1f1d2e3f/enable"],
    ["POST", "/admin/users/0b6c2a0e-8f7e-4c4f-9a43-0c5d1f1d2e3f/revoke-sessions"],
    ["GET", "/admin/audit"],
  ])("forwards %s %s with the bearer token", async (method, path) => {
    const calls = mockBackend(() => json(200, {}));
    const res = await bff(path, { method, cookies: AUTH, body: method === "POST" ? {} : undefined });
    expect(res.status).toBe(200);
    expect(calls).toHaveLength(1);
    expect(calls[0]!.url).toContain(`/api/v1${path}`);
  });

  it("passes the backend's plain 404 through unchanged for a non-admin", async () => {
    mockBackend(() => json(404, { detail: "Not Found" }));
    const res = await bff("/admin/status", { cookies: AUTH });
    expect(res.status).toBe(404);
    expect(await res.json()).toEqual({ detail: "Not Found" });
  });
});
