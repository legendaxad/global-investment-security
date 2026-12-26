import { NextRequest, type NextResponse } from "next/server";
import { afterEach, describe, expect, it, vi } from "vitest";

import { gate } from "@/lib/auth-gate";
import { safeNext } from "@/lib/safe-next";
import { NOT_FOUND_PATH, proxy } from "@/proxy";

function page(path: string, cookies: Record<string, string> = {}) {
  const headers = new Headers();
  const cookie = Object.entries(cookies).map(([k, v]) => `${k}=${v}`).join("; ");
  if (cookie) headers.set("cookie", cookie);
  // Only /admin paths return a Promise (they ask the backend); see adminPage below.
  return proxy(new NextRequest(`http://site.test${path}`, { headers })) as NextResponse;
}

function adminPage(path: string, cookies: Record<string, string> = {}) {
  const headers = new Headers();
  const cookie = Object.entries(cookies).map(([k, v]) => `${k}=${v}`).join("; ");
  if (cookie) headers.set("cookie", cookie);
  return Promise.resolve(proxy(new NextRequest(`http://site.test${path}`, { headers })));
}

afterEach(() => vi.unstubAllEnvs());

describe("page gate (proxy.ts)", () => {
  it("redirects a logged-out visitor to /login with the page as next", () => {
    const res = page("/stocks/AAPL?tab=1");
    expect(res.status).toBe(307);
    expect(res.headers.get("location")).toBe("http://site.test/login?next=%2Fstocks%2FAAPL%3Ftab%3D1");
  });

  it.each(["/dashboard", "/search", "/watchlists/abc", "/alerts", "/notifications", "/settings", "/dividends"])("protects %s", (path) => {
    expect(page(path).headers.get("location")).toContain("/login?next=");
  });

  it("lets a logged-in visitor through, with a nonce CSP", () => {
    const res = page("/dashboard", { gis_at: "token" });
    expect(res.headers.get("location")).toBeNull();
    const csp = res.headers.get("content-security-policy")!;
    expect(csp).toMatch(/script-src 'self' 'nonce-[A-Za-z0-9+/=]+' 'strict-dynamic'/);
    expect(csp).toContain("frame-ancestors 'none'");
    expect(csp).toContain("object-src 'none'");
    expect(csp).toContain("img-src 'self' data: blob: https://static.finnhub.io https://static2.finnhub.io");
    expect(csp).not.toContain("unsafe-eval");
  });

  it("uses a fresh nonce per request", () => {
    const a = page("/").headers.get("content-security-policy");
    const b = page("/").headers.get("content-security-policy");
    expect(a).not.toBe(b);
  });

  it("an expired access cookie with a live session goes through the refresh route", () => {
    expect(page("/alerts", { gis_sess: "1" }).headers.get("location")).toBe("http://site.test/api/auth/refresh?next=%2Falerts");
  });

  it("public pages stay public; logged-in users skip the login page", () => {
    expect(page("/").headers.get("location")).toBeNull();
    expect(page("/login").headers.get("location")).toBeNull();
    expect(page("/login", { gis_at: "t" }).headers.get("location")).toBe("http://site.test/dashboard");
  });

  it("HSTS and upgrade-insecure-requests only in production", () => {
    expect(page("/").headers.get("strict-transport-security")).toBeNull();
    vi.stubEnv("COOKIE_SECURE", "true");
    const res = page("/");
    expect(res.headers.get("strict-transport-security")).toContain("max-age=63072000");
    expect(res.headers.get("content-security-policy")).toContain("upgrade-insecure-requests");
  });
});

describe("open redirect protection", () => {
  it.each([
    ["https://evil.example/x", "/dashboard"],
    ["//evil.example", "/dashboard"],
    ["/\\evil.example", "/dashboard"],
    ["%2F%2Fevil.example", "/dashboard"],
    ["javascript:alert(1)", "/dashboard"],
    ["/%0d%0aSet-Cookie:x", "/dashboard"],
    ["/api/auth/logout", "/dashboard"],
    ["/login?next=/x", "/dashboard"],
    ["", "/dashboard"],
    ["/stocks/AAPL?x=1#y", "/stocks/AAPL?x=1#y"],
    ["/watchlists", "/watchlists"],
  ])("safeNext(%j) -> %j", (input, expected) => {
    expect(safeNext(input)).toBe(expected);
  });

  it("the gate never builds an external next", () => {
    expect(gate({ pathname: "/dashboard", search: "", hasAccess: false, hasSession: false })).toBe("/login?next=%2Fdashboard");
  });
});

describe("/admin gate (proxy.ts)", () => {
  afterEach(() => vi.unstubAllGlobals());

  function backendAnswers(status: number) {
    const fetchMock = vi.fn(async () => new Response(status === 200 ? "{}" : '{"detail":"Not Found"}', { status }));
    vi.stubGlobal("fetch", fetchMock);
    return fetchMock;
  }

  const rewrittenTo = (res: NextResponse) => res.headers.get("x-middleware-rewrite");

  it.each(["/admin", "/admin/invites", "/admin/users", "/admin/whatever"])("a logged-out visitor of %s gets the 404 page, not a login redirect", async (path) => {
    const fetchMock = backendAnswers(200);
    const res = await adminPage(path);
    expect(res.headers.get("location")).toBeNull();
    expect(rewrittenTo(res)).toBe(`http://site.test${NOT_FOUND_PATH}`);
    expect(fetchMock).not.toHaveBeenCalled(); // no token, nothing to ask
  });

  it("a normal user gets exactly what an unknown path gets", async () => {
    backendAnswers(404);
    const res = await adminPage("/admin", { gis_at: "token" });
    expect(res.headers.get("location")).toBeNull();
    expect(rewrittenTo(res)).toBe(`http://site.test${NOT_FOUND_PATH}`);
  });

  it("the superadmin passes through, and the backend is asked with the token", async () => {
    const fetchMock = backendAnswers(200);
    const res = await adminPage("/admin/invites", { gis_at: "token" });
    expect(rewrittenTo(res)).toBeNull();
    expect(res.headers.get("content-security-policy")).toContain("nonce-");
    const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toMatch(/\/api\/v1\/admin\/session$/);
    expect(new Headers(init.headers).get("authorization")).toBe("Bearer token");
  });

  it("a rate-limited superadmin still gets the page (only the superadmin can get a 429)", async () => {
    backendAnswers(429);
    expect(rewrittenTo(await adminPage("/admin", { gis_at: "token" }))).toBeNull();
  });

  it.each([401, 403, 500, 503])("any other answer (%i) is a 404", async (status) => {
    backendAnswers(status);
    expect(rewrittenTo(await adminPage("/admin", { gis_at: "token" }))).toBe(`http://site.test${NOT_FOUND_PATH}`);
  });

  it("a backend that is down shows nothing either", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => { throw new Error("down"); }));
    expect(rewrittenTo(await adminPage("/admin", { gis_at: "token" }))).toBe(`http://site.test${NOT_FOUND_PATH}`);
  });

  it("an expired access cookie with a live session is refreshed first, like any page", async () => {
    const res = await adminPage("/admin/users", { gis_sess: "1" });
    expect(res.headers.get("location")).toBe("http://site.test/api/auth/refresh?next=%2Fadmin%2Fusers");
  });

  it("paths that only look like /admin are not gated", () => {
    expect(page("/administrator").headers.get("x-middleware-rewrite")).toBeNull();
    expect(gate({ pathname: "/admins", search: "", hasAccess: false, hasSession: true })).toBeNull();
  });
});
