import { describe, expect, it } from "vitest";

import {
  auditQuery,
  cardLines,
  formatBytes,
  formatDuration,
  percentOf,
  safeAdminNext,
  sectionLevel,
  worst,
  type StatusSnapshot,
} from "@/lib/admin";
import { ApiError } from "@/lib/api";
import { errorKey } from "@/lib/errors";
import { accessRequestBody, accessRequestSchema, adminUnlockSchema, inviteCreateSchema } from "@/lib/schemas";

const MB = 1024 * 1024;

function snapshot(overrides: Partial<StatusSnapshot> = {}): StatusSnapshot {
  return {
    generated_at: "2026-12-08T10:00:00Z",
    level: "ok",
    services: [
      { name: "backend", level: "ok", last_seen: "2026-12-08T10:00:00Z", age_seconds: 4, interval_seconds: 30, detail: null },
      { name: "worker", level: "ok", last_seen: "2026-12-08T09:59:30Z", age_seconds: 30, interval_seconds: 60, detail: "checked 3" },
      { name: "bot", level: "error", last_seen: null, age_seconds: null, interval_seconds: 60, detail: null },
    ],
    database: { level: "ok", size_bytes: 52 * MB, connections: 7, max_connections: 40, alembic_revision: "9c4d2b7e1f30", rows: { users: 3, alerts: 5 } },
    redis: { level: "warn", used_bytes: 26 * MB, max_bytes: 32 * MB, percent: 81, keys: 120, evicted_keys: 0, oom_errors: 0 },
    providers: {
      level: "ok",
      quote_cache_hits_last_hour: 42,
      items: [
        { name: "finnhub", configured: true, calls_last_minute: 12, limit_per_minute: 50, rate_limited_last_hour: 1, last_error: null, level: "ok" },
        { name: "massive", configured: false, calls_last_minute: 0, limit_per_minute: 5, rate_limited_last_hour: 0, last_error: null, level: "unknown" },
      ],
    },
    alerts: { level: "ok", active: 4, notifications_24h: { queued: 0, sent: 9, failed: 1, expired: 2 }, last_check: null },
    security: { level: "ok", failed_logins_24h: 2, failed_admin_attempts_24h: 0, rate_limited_ips: 1, recent_events: [] },
    host: { level: "ok", mem_total: 1000 * MB, mem_available: 300 * MB, swap_total: 2048 * MB, swap_free: 1536 * MB, uptime_seconds: 90_000, disk_free: 10 * 1024 * MB, disk_total: 30 * 1024 * MB },
    app: {
      level: "warn",
      version: "v1.1.0",
      environment: "production",
      registration_mode: "invite",
      certificate: { expires_at: "2027-01-01T00:00:00Z", days_left: 24, level: "ok" },
      backup: { finished_at: null, age_hours: 30.5, level: "error", file: null, size_bytes: null },
    },
    ...overrides,
  };
}

describe("status helpers", () => {
  it("worst picks the most severe level", () => {
    expect(worst(["ok", "warn", "ok"])).toBe("warn");
    expect(worst(["ok", "unknown"])).toBe("unknown");
    expect(worst(["warn", "error"])).toBe("error");
    expect(worst([])).toBe("ok");
  });

  it("the services card is red when any heartbeat is stale; other cards use their own level", () => {
    const s = snapshot();
    expect(sectionLevel(s, "services")).toBe("error");
    expect(sectionLevel(s, "redis")).toBe("warn");
    expect(sectionLevel(s, "database")).toBe("ok");
  });

  it("formats bytes and durations for the cards", () => {
    expect(formatBytes(null)).toBe("—");
    expect(formatBytes(512)).toBe("512 B");
    expect(formatBytes(1536)).toBe("1.5 KB");
    expect(formatBytes(300 * MB)).toBe("300 MB");
    expect(formatBytes(2.5 * 1024 * MB)).toBe("2.5 GB");
    expect(formatDuration(null)).toBe("—");
    expect(formatDuration(45)).toBe("45s");
    expect(formatDuration(95)).toBe("1m 35s");
    expect(formatDuration(7260)).toBe("2h 1m");
    expect(formatDuration(200_000)).toBe("2d 7h");
    expect(percentOf(1, 4)).toBe(25);
    expect(percentOf(1, 0)).toBeNull();
  });

  it("builds card lines; names are shown as they are, labels are translation keys", () => {
    const s = snapshot();
    expect(cardLines(s, "services")).toEqual([["@backend", "4s"], ["@worker", "30s"], ["@bot", "—"]]);
    expect(cardLines(s, "host")).toContainEqual(["memoryAvailable", "300 MB / 1000 MB"]);
    expect(cardLines(s, "host")).toContainEqual(["swapUsed", "512 MB / 2.0 GB"]);
    expect(cardLines(s, "redis")[0]).toEqual(["memory", "26.0 MB / 32.0 MB (81%)"]);
    expect(cardLines(s, "database")).toContainEqual(["@users", "3"]);
    expect(cardLines(s, "providers")).toEqual([["@finnhub", "12/50 · 1×429"], ["@massive", "—"], ["cacheHits", "42"]]);
    expect(cardLines(s, "app")).toContainEqual(["certificate", "24d"]);
    expect(cardLines(s, "app")).toContainEqual(["backup", "30.5h"]);
    expect(cardLines(s, "alerts")).toContainEqual(["notifications24h", "0 / 9 / 1 / 2"]);
  });

  it("copes with a snapshot that has no data (fresh server, no state dir)", () => {
    const s = snapshot({
      host: { level: "unknown", mem_total: null, mem_available: null, swap_total: null, swap_free: null, uptime_seconds: null, disk_free: null, disk_total: null },
      app: { level: "ok", version: "dev", environment: "development", registration_mode: "open", certificate: null, backup: null },
    });
    expect(cardLines(s, "host")).toEqual([["memoryAvailable", "— / —"], ["swapUsed", "— / —"], ["diskFree", "— / —"], ["uptime", "—"]]);
    expect(cardLines(s, "app")).toContainEqual(["certificate", "—"]);
    expect(cardLines(s, "app")).toContainEqual(["backup", "—"]);
  });
});

describe("audit filters", () => {
  it("sends only the filters that are set, the email lower-cased", () => {
    expect(auditQuery({ event: "", email: " ", since: "", until: "" }, null)).toEqual({ limit: 50 });
    expect(auditQuery({ event: "login_failed", email: " Bob@Example.COM ", since: "", until: "" }, 120, 20)).toEqual({
      limit: 20,
      event: "login_failed",
      email: "bob@example.com",
      cursor: 120,
    });
  });

  it("date range covers whole local days, until inclusive", () => {
    const q = auditQuery({ event: "", email: "", since: "2026-12-01", until: "2026-12-07" }, null);
    expect(new Date(q.since as string).getTime()).toBe(new Date(2026, 11, 1).getTime());
    expect(new Date(q.until as string).getTime()).toBe(new Date(2026, 11, 8).getTime());
  });
});

describe("admin navigation and errors", () => {
  it("only returns to /admin pages after unlocking", () => {
    expect(safeAdminNext("/admin/invites")).toBe("/admin/invites");
    expect(safeAdminNext("/admin")).toBe("/admin");
    for (const bad of [null, "", "/dashboard", "//evil.example", "https://evil.example/admin", "/admin/../dashboard", "/admin/x?y=1"]) {
      expect(safeAdminNext(bad)).toBe("/admin");
    }
  });

  it("maps admin error codes to messages", () => {
    expect(errorKey(new ApiError(401, "admin_invalid", "x"))).toBe("errors.admin_invalid");
    expect(errorKey(new ApiError(429, "admin_locked", "x"))).toBe("errors.admin_locked");
    expect(errorKey(new ApiError(403, "2fa_required", "x"))).toBe("errors.twofa_required");
    expect(errorKey(new ApiError(400, "cannot_disable_self", "x"))).toBe("errors.cannot_disable_self");
    expect(errorKey(new ApiError(409, "invite_not_unused", "x"))).toBe("errors.invite_not_unused");
  });
});

describe("admin forms", () => {
  it("unlock needs the admin password and a 6-digit code (no recovery codes)", () => {
    expect(adminUnlockSchema.safeParse({ password: "p", code: "123 456" }).data).toEqual({ password: "p", code: "123456" });
    expect(adminUnlockSchema.safeParse({ password: "p", code: "ABCD-EFGH" }).success).toBe(false);
    expect(adminUnlockSchema.safeParse({ password: "", code: "123456" }).success).toBe(false);
  });

  it("invite count is 1-20; days come from the fixed choices", () => {
    for (const count of ["1", "9", "20"]) expect(inviteCreateSchema.safeParse({ count, days: "14", note: "" }).success).toBe(true);
    for (const count of ["0", "21", "-1", "1.5", "x", ""]) expect(inviteCreateSchema.safeParse({ count, days: "14", note: "" }).success).toBe(false);
    expect(inviteCreateSchema.safeParse({ count: "1", days: "never", note: "" }).success).toBe(true);
    expect(inviteCreateSchema.safeParse({ count: "1", days: "365", note: "" }).success).toBe(false);
    expect(inviteCreateSchema.safeParse({ count: "1", days: "7", note: "x".repeat(101) }).success).toBe(false);
  });
});

describe("request access form", () => {
  const valid = { name: "Ann", email: "ann@example.com", reason: "I follow markets.", telegram_username: "", language: "en" as const, website: "" };

  it("validates the fields like the backend", () => {
    expect(accessRequestSchema.safeParse(valid).success).toBe(true);
    expect(accessRequestSchema.safeParse({ ...valid, reason: "x".repeat(501) }).success).toBe(false);
    expect(accessRequestSchema.safeParse({ ...valid, telegram_username: "@ab" }).success).toBe(false);
    expect(accessRequestSchema.safeParse({ ...valid, telegram_username: "@ann_trader" }).success).toBe(true);
    expect(accessRequestSchema.safeParse({ ...valid, email: "nope" }).success).toBe(false);
  });

  it("leaves out empty optional fields and strips the @", () => {
    expect(accessRequestBody(valid)).toEqual({ name: "Ann", email: "ann@example.com", reason: "I follow markets.", language: "en" });
    expect(accessRequestBody({ ...valid, telegram_username: "@ann_trader" }).telegram_username).toBe("ann_trader");
  });

  it("passes a filled honeypot on, so the backend can drop the request quietly", () => {
    expect(accessRequestBody({ ...valid, website: "http://spam" }).website).toBe("http://spam");
  });
});
