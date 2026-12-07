import { afterEach, describe, expect, it, vi } from "vitest";

import { buildEvent, parseDsn, reportError, scrubText } from "@/lib/server/sentry";

afterEach(() => {
  vi.unstubAllGlobals();
  delete process.env["SENTRY_DSN"];
});

describe("sentry (web)", () => {
  it("parses a DSN and rejects junk", () => {
    expect(parseDsn("https://abc123@o1.ingest.sentry.io/42")).toEqual({ key: "abc123", url: "https://o1.ingest.sentry.io/api/42/envelope/" });
    expect(parseDsn("")).toBeNull();
    expect(parseDsn("not a url")).toBeNull();
    expect(parseDsn("https://o1.ingest.sentry.io/42")).toBeNull();
  });

  it("scrubs tokens, JWTs and secrets; drops the query string", () => {
    const text = scrubText("Bearer abc.def failed for eyJhbGciOi.eyJzdWIi.sig with token=xyz&password=hunter2");
    for (const s of ["abc.def", "eyJhbGciOi", "xyz", "hunter2"]) expect(text).not.toContain(s);
    const event = buildEvent(new Error("boom token=xyz"), { path: "/api/bff/users/me?token=leak", method: "GET" });
    expect(JSON.stringify(event)).not.toContain("leak");
    expect(JSON.stringify(event)).not.toContain("xyz");
    expect(event.request).toEqual({ url: "/api/bff/users/me", method: "GET" });
  });

  it("does nothing without a DSN; sends one envelope with one", async () => {
    const fetchMock = vi.fn(async () => new Response(null, { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);
    await reportError(new Error("x"), { path: "/", method: "GET" });
    expect(fetchMock).not.toHaveBeenCalled();
    process.env["SENTRY_DSN"] = "https://k@sentry.example/7";
    await reportError(new Error("x"), { path: "/", method: "GET" });
    expect(fetchMock).toHaveBeenCalledOnce();
    const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("https://sentry.example/api/7/envelope/");
    expect(String(init.body)).not.toMatch(/cookie|authorization/i);
  });
});
