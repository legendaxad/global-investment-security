// @vitest-environment jsdom
/** Dashboard heatmap, top movers and news. */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import { afterEach, describe, expect, it, vi } from "vitest";

import { heatColor, layoutHeatmap, NewsCard, TopMovers } from "@/components/market-pulse";
import { formatRelative } from "@/lib/format";
import { allowedBackendPath } from "@/lib/server/allowlist";
import { squarify } from "@/lib/treemap";
import type { HeatmapItem } from "@/lib/types";
import en from "@/messages/en.json";

import { json } from "./helpers";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function wrap(ui: React.ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <NextIntlClientProvider locale="en" messages={en} timeZone="UTC">
        {ui}
      </NextIntlClientProvider>
    </QueryClientProvider>,
  );
}

function item(symbol: string, sector: string, cap: number, pct: number | null = 1): HeatmapItem {
  return {
    symbol, name: symbol, sector, market_cap: cap,
    quote: pct === null ? null : { symbol, price: 100, change: pct, change_pct: pct, high: null, low: null, open: null, prev_close: null, ts: null, source: "t" },
  };
}

describe("squarify", () => {
  it("fills the box with areas proportional to the values", () => {
    const values = [6, 6, 4, 3, 2, 2, 1];
    const rects = squarify(values, (v) => v, { x: 0, y: 0, w: 600, h: 400 });
    expect(rects).toHaveLength(values.length);
    const total = rects.reduce((a, r) => a + r.w * r.h, 0);
    expect(total).toBeCloseTo(600 * 400, 6);
    for (const r of rects) {
      expect(r.w * r.h).toBeCloseTo((r.item / 24) * 600 * 400, 6);
      expect(r.x).toBeGreaterThanOrEqual(-1e-9);
      expect(r.y).toBeGreaterThanOrEqual(-1e-9);
      expect(r.x + r.w).toBeLessThanOrEqual(600 + 1e-9);
      expect(r.y + r.h).toBeLessThanOrEqual(400 + 1e-9);
    }
  });

  it("skips zero, negative and non-finite values and handles an empty box", () => {
    expect(squarify([0, -1, Number.NaN, 5], (v) => v, { x: 0, y: 0, w: 10, h: 10 }).map((r) => r.item)).toEqual([5]);
    expect(squarify([1, 2], (v) => v, { x: 0, y: 0, w: 0, h: 10 })).toEqual([]);
  });
});

describe("heatmap", () => {
  it("lays out every stock inside its sector", () => {
    const items = [item("A", "Tech", 30), item("B", "Tech", 10), item("C", "Energy", 20)];
    const { sectors, tiles } = layoutHeatmap(items, 800, 450);
    expect(sectors.map((s) => s.name).sort()).toEqual(["Energy", "Tech"]);
    expect(tiles.map((t) => t.item.symbol).sort()).toEqual(["A", "B", "C"]);
    const tech = sectors.find((s) => s.name === "Tech")!.rect;
    for (const t of tiles.filter((t) => t.item.sector === "Tech")) {
      expect(t.rect.x).toBeGreaterThanOrEqual(tech.x - 1e-9);
      expect(t.rect.y).toBeGreaterThanOrEqual(tech.y - 1e-9);
    }
  });

  it("colours: grey when unknown or flat, green up, red down, capped at 3 %", () => {
    expect(heatColor(null)).toBe("hsl(215 12% 62%)");
    expect(heatColor(0)).toBe("hsl(215 14% 42%)");
    expect(heatColor(1)).toMatch(/^hsl\(146 /);
    expect(heatColor(-1)).toMatch(/^hsl\(0 /);
    expect(heatColor(3)).toBe(heatColor(9));
  });

  it("the browser may reach the new read-only endpoints, and only with GET", () => {
    expect(allowedBackendPath("GET", ["market", "heatmap"])).toBe("market/heatmap");
    expect(allowedBackendPath("GET", ["market", "news"])).toBe("market/news");
    expect(allowedBackendPath("GET", ["stocks", "BRK.B", "news"])).toBe("stocks/BRK.B/news");
    expect(allowedBackendPath("POST", ["market", "news"])).toBeNull();
  });

  it("top movers lists gainers and losers from the heatmap response", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => json(200, {
      items: [], gainers: [item("NVDA", "Tech", 1, 4.2)], losers: [item("TSLA", "Consumer", 1, -2.5)], stale: false, as_of: "2026-12-18T00:00:00Z",
    })));
    wrap(<TopMovers />);
    await waitFor(() => expect(screen.getByTestId("gainers").textContent).toContain("NVDA"));
    expect(screen.getByTestId("losers").textContent).toContain("TSLA");
    expect(screen.getByTestId("gainers").textContent).toContain("+4.20%");
  });
});

describe("news", () => {
  it("renders headlines as external links and drops non-http URLs", async () => {
    const fetchMock = vi.fn(async () => json(200, {
      symbol: "AAPL", stale: false, as_of: "2026-12-18T00:00:00Z",
      items: [
        { id: 1, headline: "Apple ships a thing", summary: "More", source: "Reuters", url: "https://example.com/a", published_at: "2026-12-18T00:00:00Z", related: "AAPL" },
        { id: 2, headline: "Evil", summary: null, source: null, url: "javascript:alert(1)", published_at: "2026-12-18T00:00:00Z", related: null },
      ],
    }));
    vi.stubGlobal("fetch", fetchMock);
    wrap(<NewsCard symbol="AAPL" />);
    const link = await screen.findByRole("link", { name: /Apple ships a thing/ });
    expect(link.getAttribute("href")).toBe("https://example.com/a");
    expect(link.getAttribute("target")).toBe("_blank");
    expect(link.getAttribute("rel")).toContain("noopener");
    expect(screen.queryByText("Evil")).toBeNull();
    expect(String((fetchMock.mock.calls[0] as unknown[])[0])).toContain("stocks/AAPL/news");
  });

  it("formatRelative: minutes, hours, days, then a date", () => {
    const now = new Date("2026-12-18T12:00:00Z");
    expect(formatRelative("2026-12-18T11:55:00Z", "en", now)).toBe("5 minutes ago");
    expect(formatRelative("2026-12-18T09:00:00Z", "en", now)).toBe("3 hours ago");
    expect(formatRelative("2026-12-16T12:00:00Z", "en", now)).toBe("2 days ago");
    expect(formatRelative("2026-12-01T12:00:00Z", "en", now)).toBe("Dec 1, 2026");
    expect(formatRelative(null, "en", now)).toBe("—");
  });
});

describe("indicators", () => {
  it("sma waits for a full window", async () => {
    const { sma } = await import("@/lib/indicators");
    expect(sma([1, 2, 3, 4, 5], 3)).toEqual([null, null, 2, 3, 4]);
  });

  it("rsi is 100 for only gains, 0 for only losses, and null before enough data", async () => {
    const { rsi } = await import("@/lib/indicators");
    const up = Array.from({ length: 20 }, (_, i) => i + 1);
    const r = rsi(up, 14);
    expect(r.slice(0, 14).every((v) => v === null)).toBe(true);
    expect(r[14]).toBe(100);
    expect(rsi([...up].reverse(), 14)[19]).toBe(0);
    expect(rsi([1, 2], 14)).toEqual([null, null]);
  });

  it("rsi matches a known value (Wilder's example)", async () => {
    const { rsi } = await import("@/lib/indicators");
    const closes = [44.34, 44.09, 44.15, 43.61, 44.33, 44.83, 45.1, 45.42, 45.84, 46.08, 45.89, 46.03, 45.61, 46.28, 46.28, 46.0];
    expect(rsi(closes, 14)[14]).toBeCloseTo(70.46, 1);
  });
});

describe("compare", () => {
  it("parseSymbols keeps valid, unique, upper-cased symbols, at most 4", async () => {
    const { parseSymbols } = await import("@/app/(app)/compare/compare-view");
    expect(parseSymbols("aapl, msft,,AAPL,bad symbol,brk.b,nvda,tsla")).toEqual(["AAPL", "MSFT", "BRK.B", "NVDA"]);
    expect(parseSymbols(null)).toEqual([]);
  });

  it("normalise starts at 0 % and follows the close", async () => {
    const { normalise } = await import("@/components/compare-chart");
    const c = (day: string, close: number) => ({ ts: `${day}T00:00:00Z`, open: close, high: close, low: close, close, volume: 1 });
    expect(normalise([c("2026-01-02", 100), c("2026-01-05", 110), c("2026-01-06", 90)])).toEqual([
      { time: "2026-01-02", value: 0 },
      { time: "2026-01-05", value: 10 },
      { time: "2026-01-06", value: -10 },
    ]);
    expect(normalise([])).toEqual([]);
  });

  it("/compare is behind login", async () => {
    const { isProtected } = await import("@/lib/auth-gate");
    expect(isProtected("/compare")).toBe(true);
  });
});

describe("earnings", () => {
  it("daysUntil counts calendar days", async () => {
    const { daysUntil } = await import("@/components/earnings");
    const now = new Date("2026-12-18T23:30:00Z");
    expect(daysUntil("2026-12-18", now)).toBe(0);
    expect(daysUntil("2026-12-19", now)).toBe(1);
    expect(daysUntil("2027-01-01", now)).toBe(14);
  });

  it("earningsText renders the reminder in-app, safely", async () => {
    const { earningsText } = await import("@/lib/earnings-text");
    const { createTranslator } = await import("next-intl");
    const t = createTranslator({ locale: "en", messages: en, namespace: "earnings" });
    const text = earningsText({ type: "earnings", date: "2027-01-08", items: [{ symbol: "AAPL", hour: "bmo" }, { symbol: "MSFT", hour: "x" }, null] },
      (k, v) => t(k as never, v as never), "en");
    expect(text).toBe("Stocks on your watchlist report earnings on Jan 8, 2027:\nAAPL: Before the open\nMSFT: Time not announced");
  });

  it("the earnings endpoints are reachable read-only", () => {
    expect(allowedBackendPath("GET", ["earnings", "upcoming"])).toBe("earnings/upcoming");
    expect(allowedBackendPath("GET", ["stocks", "AAPL", "earnings"])).toBe("stocks/AAPL/earnings");
    expect(allowedBackendPath("DELETE", ["earnings", "upcoming"])).toBeNull();
  });
});

describe("paper insights", () => {
  it("groups by industry with cash, and finds best, worst and largest", async () => {
    const { computeInsights } = await import("@/components/paper-insights");
    const pos = (symbol: string, industry: string | null, value: number, pct: number | null) => ({
      symbol, name: symbol, qty: 1, reserved_qty: 0, avg_cost: 1, cost_basis: 1, price: 1, price_as_of: null, price_stale: false,
      market_value: value, unrealized_pnl: 0, unrealized_pnl_pct: pct, realized_pnl: 0, industry,
    });
    const p = { equity: 100_000, cash: 50_000, positions: [pos("AAPL", "Technology", 30_000, 10), pos("MSFT", "Technology", 10_000, -5), pos("XOM", null, 10_000, 2)] };
    const ins = computeInsights(p as never);
    expect(ins.slices.map((s) => [s.kind, s.label, Math.round(s.pct)])).toEqual([["industry", "Technology", 40], ["other", null, 10], ["cash", null, 50]]);
    expect(ins.best?.symbol).toBe("AAPL");
    expect(ins.worst?.symbol).toBe("MSFT");
    expect(ins.largest?.position.symbol).toBe("AAPL");
    expect(Math.round(ins.largest?.pct ?? 0)).toBe(30);
  });
});

describe("leaderboard", () => {
  it("nickname rule and endpoints", async () => {
    const { NICKNAME_RE } = await import("@/app/(app)/paper/leaderboard/leaderboard-view");
    expect(NICKNAME_RE.test("Bull_Run-1")).toBe(true);
    expect(NICKNAME_RE.test("ab")).toBe(false);
    expect(NICKNAME_RE.test("<b>hi</b>")).toBe(false);
    expect(allowedBackendPath("GET", ["paper", "leaderboard"])).toBe("paper/leaderboard");
    expect(allowedBackendPath("PUT", ["paper", "leaderboard", "profile"])).toBe("paper/leaderboard/profile");
    expect(allowedBackendPath("POST", ["paper", "leaderboard", "profile"])).toBeNull();
  });
});
