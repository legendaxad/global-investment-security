import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { login, loginWithCode, logout, refreshAndRedirect, setLocale } from "@/lib/server/auth-handlers";
import { resetRefreshState } from "@/lib/server/refresh";

import { SITE, TOKENS, json, mockBackend, req, setEnv } from "./helpers";

beforeEach(() => {
  setEnv();
  resetRefreshState();
});
afterEach(() => vi.unstubAllGlobals());

describe("login", () => {
  it("puts tokens in httpOnly cookies, never in the JSON, and syncs the language", async () => {
    mockBackend((c) => (c.url.endsWith("/auth/login") ? json(200, TOKENS) : json(200, { language: "ko" })));
    const res = await login(req("/api/auth/login", { method: "POST", body: { email: "a@b.co", password: "pw" } }));
    const text = await res.text();
    expect(JSON.parse(text)).toEqual({ ok: true, language: "ko" });
    expect(text).not.toContain("new-access");
    expect(text).not.toContain("new-refresh");
    expect(res.cookies.get("gis_at")).toMatchObject({ value: "new-access", httpOnly: true, path: "/" });
    expect(res.cookies.get("gis_rt")).toMatchObject({ value: "new-refresh", httpOnly: true, path: "/api" });
    expect(res.cookies.get("NEXT_LOCALE")?.value).toBe("ko");
  });

  it("sets Secure cookies in production", async () => {
    setEnv({ COOKIE_SECURE: "true" });
    mockBackend((c) => (c.url.endsWith("/auth/login") ? json(200, TOKENS) : json(200, {})));
    const res = await login(req("/api/auth/login", { method: "POST", body: {} }));
    expect(res.cookies.get("gis_at")?.secure).toBe(true);
    expect(res.headers.get("set-cookie")).toContain("Secure");
  });

  it("mfa_required: keeps the mfa token in a 5-minute httpOnly cookie, hidden from JS", async () => {
    mockBackend(() => json(200, { mfa_required: true, mfa_token: "mfa-secret", expires_in: 600 }));
    const res = await login(req("/api/auth/login", { method: "POST", body: {} }));
    const text = await res.text();
    expect(JSON.parse(text)).toEqual({ mfa_required: true });
    expect(text).not.toContain("mfa-secret");
    expect(res.cookies.get("gis_mfa")).toMatchObject({ value: "mfa-secret", httpOnly: true, path: "/api/auth/2fa", maxAge: 300 });
    expect(res.cookies.get("gis_at")).toBeUndefined();
  });

  it("passes backend errors through (wrong password, rate limit)", async () => {
    mockBackend(() => json(429, { detail: "Too many failed login attempts. Try again later." }, { "retry-after": "900" }));
    const res = await login(req("/api/auth/login", { method: "POST", body: {} }));
    expect(res.status).toBe(429);
    expect(res.headers.get("retry-after")).toBe("900");
  });

  it("rejects a cross-origin login", async () => {
    const calls = mockBackend(() => json(200, TOKENS));
    const res = await login(req("/api/auth/login", { method: "POST", origin: "https://evil.example", body: {} }));
    expect(res.status).toBe(403);
    expect(calls).toHaveLength(0);
  });
});

describe("2FA login", () => {
  it("sends the cookie's mfa token with the code, then starts the session", async () => {
    const calls = mockBackend((c) => (c.url.endsWith("/auth/2fa/login") ? json(200, TOKENS) : json(200, { language: "en" })));
    const res = await loginWithCode(req("/api/auth/2fa", { method: "POST", cookies: { gis_mfa: "mfa-secret" }, body: { code: "123456" } }));
    expect(res.status).toBe(200);
    expect(JSON.parse(calls[0]!.body!)).toEqual({ mfa_token: "mfa-secret", code: "123456" });
    expect(res.cookies.get("gis_at")?.value).toBe("new-access");
    expect(res.cookies.get("gis_mfa")).toMatchObject({ value: "", maxAge: 0 });
  });

  it("without the mfa cookie answers mfa_expired", async () => {
    const calls = mockBackend(() => json(200, TOKENS));
    const res = await loginWithCode(req("/api/auth/2fa", { method: "POST", body: { code: "123456" } }));
    expect(res.status).toBe(401);
    expect(await res.json()).toMatchObject({ code: "mfa_expired" });
    expect(calls).toHaveLength(0);
  });
});

describe("logout", () => {
  it("revokes the session at the backend and clears all cookies", async () => {
    const calls = mockBackend(() => json(204, null));
    const res = await logout(req("/api/auth/logout", { method: "POST", cookies: { gis_at: "a", gis_rt: "r-token", gis_sess: "1" } }));
    expect(res.status).toBe(204);
    expect(calls[0]!.url).toMatch(/\/auth\/logout$/);
    expect(JSON.parse(calls[0]!.body!)).toEqual({ refresh_token: "r-token" });
    for (const name of ["gis_at", "gis_rt", "gis_sess"]) expect(res.cookies.get(name)?.maxAge).toBe(0);
  });

  it("clears cookies even if the backend is down", async () => {
    mockBackend(() => {
      throw new Error("down");
    });
    const res = await logout(req("/api/auth/logout", { method: "POST", cookies: { gis_rt: "r-token" } }));
    expect(res.status).toBe(204);
    expect(res.cookies.get("gis_rt")?.maxAge).toBe(0);
  });
});

describe("page refresh redirect", () => {
  it("rotates the tokens and returns to the (relative) page", async () => {
    mockBackend(() => json(200, TOKENS));
    const res = await refreshAndRedirect(req("/api/auth/refresh?next=%2Fstocks%2FAAPL", { cookies: { gis_rt: "r" } }));
    expect(res.status).toBe(303);
    expect(res.headers.get("location")).toBe(`${SITE}/stocks/AAPL`);
    expect(res.cookies.get("gis_at")?.value).toBe("new-access");
  });

  it.each(["https://evil.example/", "//evil.example", "/\\evil.example", "%2F%2Fevil.example"])("never redirects off-site (%s)", async (next) => {
    mockBackend(() => json(200, TOKENS));
    const res = await refreshAndRedirect(req(`/api/auth/refresh?next=${encodeURIComponent(next)}`, { cookies: { gis_rt: "r" } }));
    expect(res.headers.get("location")).toBe(`${SITE}/dashboard`);
  });

  it("a rejected refresh goes to /login and clears cookies", async () => {
    mockBackend(() => json(401, {}));
    const res = await refreshAndRedirect(req("/api/auth/refresh?next=%2Falerts", { cookies: { gis_rt: "r" } }));
    expect(res.headers.get("location")).toBe(`${SITE}/login?next=%2Falerts`);
    expect(res.cookies.get("gis_rt")?.maxAge).toBe(0);
  });
});

it("forwards the client IP and User-Agent on login, 2FA and refresh", async () => {
  setEnv({ TRUST_PROXY_HEADERS: "true" });
  const calls = mockBackend((c) =>
    c.url.endsWith("/auth/login") ? json(200, { mfa_required: true, mfa_token: "m", expires_in: 300 }) : json(200, TOKENS),
  );
  const headers = { "x-real-ip": "198.51.100.4", "x-forwarded-for": "6.6.6.6", "user-agent": "UA/2" };
  await login(req("/api/auth/login", { method: "POST", body: {}, headers }));
  await loginWithCode(req("/api/auth/2fa", { method: "POST", body: { code: "123456" }, cookies: { gis_mfa: "m" }, headers }));
  await refreshAndRedirect(req("/api/auth/refresh?next=%2Fdashboard", { cookies: { gis_rt: "r" }, headers }));
  const paths = calls.map((c) => new URL(c.url).pathname);
  expect(paths).toEqual(expect.arrayContaining(["/api/v1/auth/login", "/api/v1/auth/2fa/login", "/api/v1/auth/refresh"]));
  for (const c of calls) {
    expect(c.headers.get("x-forwarded-for")).toBe("198.51.100.4");
    expect(c.headers.get("user-agent")).toBe("UA/2");
  }
});

it("locale route only accepts supported languages", async () => {
  const ok = await setLocale(req("/api/locale", { method: "POST", body: { locale: "uz" } }));
  expect(ok.cookies.get("NEXT_LOCALE")?.value).toBe("uz");
  expect((await setLocale(req("/api/locale", { method: "POST", body: { locale: "fr" } }))).status).toBe(422);
});
