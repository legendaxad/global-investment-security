// @vitest-environment jsdom
/** Shared pieces of the 2026 redesign: segments, indicator switches, the movers tape, the scene's geometry. */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import { useState } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { toggled } from "@/components/chart-controls";
import { MoversTicker } from "@/components/movers-ticker";
import { Segments } from "@/components/ui";
import { buildPlates, servo } from "@/lib/fx/core";
import { sampleCandles } from "@/lib/fx/sample-candles";
import type { HeatmapItem } from "@/lib/types";
import en from "@/messages/en.json";

import { json } from "./helpers";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function mover(symbol: string, pct: number): HeatmapItem {
  return {
    symbol, name: symbol, sector: "Technology", market_cap: 1,
    quote: { symbol, price: 100, change: pct, change_pct: pct, high: null, low: null, open: null, prev_close: null, ts: null, source: "t" },
  };
}

function renderTicker(response: Response) {
  vi.stubGlobal("fetch", vi.fn(async () => response));
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <NextIntlClientProvider locale="en" messages={en} timeZone="UTC">
        <MoversTicker />
      </NextIntlClientProvider>
    </QueryClientProvider>,
  );
}

describe("Segments", () => {
  function Demo() {
    const [value, setValue] = useState("1M");
    return <Segments label="Range" value={value} options={[["1M", "1M"], ["3M", "3M"], ["1Y", "1Y"]]} onChange={setValue} />;
  }
  const checked = () => screen.getAllByRole("radio").filter((r) => r.getAttribute("aria-checked") === "true").map((r) => r.textContent);

  it("selects by click and moves with the arrow keys, wrapping at the ends", () => {
    render(<Demo />);
    fireEvent.click(screen.getByRole("radio", { name: "3M" }));
    expect(checked()).toEqual(["3M"]);
    fireEvent.keyDown(screen.getByRole("radiogroup"), { key: "ArrowRight" });
    fireEvent.keyDown(screen.getByRole("radiogroup"), { key: "ArrowRight" });
    expect(checked()).toEqual(["1M"]);
    fireEvent.keyDown(screen.getByRole("radiogroup"), { key: "ArrowLeft" });
    expect(checked()).toEqual(["1Y"]);
    expect(document.activeElement?.textContent).toBe("1Y");
  });

  it("keeps one stop in the tab order", () => {
    render(<Demo />);
    expect(screen.getAllByRole("radio").map((r) => r.tabIndex)).toEqual([0, -1, -1]);
  });
});

describe("indicator switches", () => {
  it("adds and removes without touching the original list", () => {
    const active = ["sma20"] as const;
    expect(toggled(active, "rsi")).toEqual(["sma20", "rsi"]);
    expect(toggled(active, "sma20")).toEqual([]);
    expect(active).toEqual(["sma20"]);
  });
});

describe("MoversTicker", () => {
  it("shows each mover once to assistive tech and can be paused", async () => {
    renderTicker(json(200, { items: [], gainers: [mover("AAA", 2)], losers: [mover("BBB", -1)], as_of: "2026-12-27T00:00:00Z", stale: false }));
    expect(await screen.findAllByRole("link")).toHaveLength(2); // the copy that fills the loop is hidden
    fireEvent.click(screen.getByRole("button", { name: "Pause animation" }));
    expect(screen.getByRole("button", { name: "Play animation" })).toBeTruthy();
    expect(document.querySelector(".ticker-window")?.hasAttribute("data-paused")).toBe(true);
  });

  it("shows nothing instead of invented prices when there are no movers", async () => {
    const { container } = renderTicker(json(200, { items: [], gainers: [], losers: [], as_of: "2026-12-27T00:00:00Z", stale: false }));
    await vi.waitFor(() => expect(container.childElementCount).toBe(0));
  });
});

describe("home chart sample", () => {
  it("is the same for everyone, valid and only on weekdays", () => {
    const year = sampleCandles("1Y");
    expect(year).toHaveLength(252);
    expect(sampleCandles("1M")).toEqual(year.slice(-22));
    for (const c of year) {
      expect(c.high).toBeGreaterThanOrEqual(Math.max(c.open, c.close));
      expect(c.low).toBeLessThanOrEqual(Math.min(c.open, c.close));
      expect([0, 6]).not.toContain(new Date(c.ts).getUTCDay());
    }
  });
});

describe("core scene", () => {
  it("has a closed shell of finite plates and eases from 0 to 1", () => {
    const plates = buildPlates();
    expect(plates.length).toBeGreaterThan(12);
    expect(JSON.stringify(plates)).not.toMatch(/null|NaN/);
    expect([servo(-1), servo(0), servo(1), servo(5)]).toEqual([0, 0, 1, 1]);
  });
});
