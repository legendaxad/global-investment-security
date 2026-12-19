// @vitest-environment jsdom
/** Dividend tracker: chart layout, reminder text, the BFF allowlist and the stock page card. */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen } from "@testing-library/react";
import { createTranslator, NextIntlClientProvider } from "next-intl";
import { afterEach, describe, expect, it } from "vitest";

import { layoutBars, StockDividendsBody } from "@/components/dividends";
import { dividendText, formatDividend, frequencyText, isDividendNotification } from "@/lib/dividend-text";
import { allowedBackendPath } from "@/lib/server/allowlist";
import type { DividendEvent, SymbolDividends } from "@/lib/types";
import en from "@/messages/en.json";

afterEach(() => cleanup());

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

function ev(ex_date: string, amount: number, kind: DividendEvent["kind"] = "regular"): DividendEvent {
  return { ex_date, pay_date: null, record_date: null, declaration_date: null, amount, currency: "USD", frequency: 4, kind };
}

function symbolDividends(over: Partial<SymbolDividends> = {}): SymbolDividends {
  return {
    symbol: "AAPL",
    summary: {
      pays_dividend: true, annual_dividend: 1.08, frequency: 4, ttm_dividend: 1.07, last_ex_date: "2026-11-12", last_amount: 0.27,
      next_ex_date: "2027-02-09", next_pay_date: "2027-02-12", next_amount: 0.27, growth_1y: 4.9, source: "massive",
    },
    price: 216, dividend_yield: 0.5, growth_5y: 4.37, payout_ratio: 11.89,
    history: [ev("2027-02-09", 0.27), ev("2026-11-12", 0.27), ev("2026-08-10", 0.26)],
    cached: true, stale: false, as_of: "2026-12-19T00:00:00Z",
    ...over,
  };
}

describe("layoutBars", () => {
  it("puts payments oldest first, scales to the largest and marks declared ones", () => {
    const { bars, max, years } = layoutBars([ev("2027-02-09", 0.5), ev("2025-11-12", 0.25), ev("2026-05-10", 0.5, "special")], 300, 100, "2026-12-19");
    expect(bars.map((b) => b.event.ex_date)).toEqual(["2025-11-12", "2026-05-10", "2027-02-09"]);
    expect(max).toBe(0.5);
    expect(bars.map((b) => b.height)).toEqual([50, 100, 100]);
    expect(bars.map((b) => b.declared)).toEqual([false, false, true]);
    expect(years.map((y) => y.year)).toEqual([2025, 2026, 2027]);
    for (const b of bars) expect(b.x + b.width).toBeLessThanOrEqual(300);
  });

  it("is empty without payments", () => {
    expect(layoutBars([], 300, 100).bars).toEqual([]);
  });
});

describe("dividend text", () => {
  const t = createTranslator({ locale: "en", messages: en, namespace: "dividends" });
  const tr = (key: string, values?: Record<string, string | number>) => t(key as never, values as never);

  it("renders the in-app reminder safely", () => {
    expect(isDividendNotification({ type: "dividend" })).toBe(true);
    expect(isDividendNotification({ type: "earnings" })).toBe(false);
    const text = dividendText({ type: "dividend", date: "2027-01-08", items: [
      { symbol: "AAPL", amount: 0.27, pay_date: "2027-01-11" }, { symbol: "KO", amount: "x" }, null,
    ] }, tr, "en");
    expect(text).toBe(
      "These stocks go ex-dividend on Jan 8, 2027. Only shares held before that day receive the payout:\n" +
      "AAPL: $0.27 per share, paid Jan 11, 2027\nKO: ? per share, pay date not announced",
    );
  });

  it("formats dividend amounts with 2 decimals, 4 only when needed", () => {
    expect([0.27, 0.0042, 1234.5, null].map((v) => formatDividend(v, "en"))).toEqual(["$0.27", "$0.0042", "$1,234.50", "—"]);
  });

  it("names payment frequencies", () => {
    expect([4, 12, 1, 2, 52, 0, null].map((f) => frequencyText(f, tr))).toEqual(
      ["Quarterly", "Monthly", "Yearly", "Twice a year", "More than monthly", "Irregular", "Irregular"],
    );
  });
});

describe("dividend endpoints through the BFF", () => {
  it("allows the read-only dividend routes only", () => {
    expect(allowedBackendPath("GET", ["dividends", "portfolio"])).toBe("dividends/portfolio");
    expect(allowedBackendPath("GET", ["dividends", "upcoming"])).toBe("dividends/upcoming");
    expect(allowedBackendPath("GET", ["dividends", "BRK.B"])).toBe("dividends/BRK.B");
    expect(allowedBackendPath("POST", ["dividends", "portfolio"])).toBeNull();
    expect(allowedBackendPath("GET", ["dividends", "AAPL", "x"])).toBeNull();
  });
});

describe("StockDividendsBody", () => {
  it("shows the stats and a history chart", () => {
    wrap(<StockDividendsBody data={symbolDividends()} />);
    expect(screen.getByTestId("dividend-annual").textContent).toBe("$1.08");
    expect(screen.getByText("Quarterly")).toBeTruthy();
    expect(screen.getAllByText("Feb 9, 2027").length).toBeGreaterThan(0);
    expect(screen.getByTestId("dividend-chart").querySelectorAll("rect")).toHaveLength(3);
    expect(screen.queryByTestId("no-dividend")).toBeNull();
  });

  it("says No dividend for a stock or ETF that pays none, without a chart", () => {
    wrap(<StockDividendsBody data={symbolDividends({
      summary: { ...symbolDividends().summary, pays_dividend: false, annual_dividend: null, frequency: null, next_ex_date: null, next_pay_date: null },
      dividend_yield: null, history: [],
    })} />);
    expect(screen.getByTestId("no-dividend").textContent).toBe("No dividend");
    expect(screen.queryByTestId("dividend-chart")).toBeNull();
    expect(screen.queryByTestId("dividend-stats")).toBeNull();
  });

  it("explains when only Finnhub's annual figure is available", () => {
    wrap(<StockDividendsBody data={symbolDividends({ summary: { ...symbolDividends().summary, source: "finnhub", next_ex_date: null }, history: [] })} />);
    expect(screen.getByText(/annual figures shown come from Finnhub/)).toBeTruthy();
    expect(screen.getAllByText("Not declared").length).toBeGreaterThan(0);
  });
});
