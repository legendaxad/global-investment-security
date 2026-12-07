import { NextRequest } from "next/server";
import { afterEach, describe, expect, it, vi } from "vitest";

import { gate } from "@/lib/auth-gate";
import { safeNext } from "@/lib/safe-next";
import { proxy } from "@/proxy";

function page(path: string, cookies: Record<string, string> = {}) {
  const headers = new Headers();
  const cookie = Object.entries(cookies).map(([k, v]) => `${k}=${v}`).join("; ");
  if (cookie) headers.set("cookie", cookie);
  return proxy(new NextRequest(`http://site.test${path}`, { headers }));
}

afterEach(() => vi.unstubAllEnvs());

describe("page gate (proxy.ts)", () => {
  it("redirects a logged-out visitor to /login with the page as next", () => {
    const res = page("/stocks/AAPL?tab=1");
    expect(res.status).toBe(307);
    expect(res.headers.get("location")).toBe("http://site.test/login?next=%2Fstocks%2FAAPL%3Ftab%3D1");
  });

  it.each(["/dashboard", "/search", "/watchlists/abc", "/alerts", "/notifications", "/settings"])("protects %s", (path) => {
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
