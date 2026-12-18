"use client";

import type { IChartApi, ISeriesApi } from "lightweight-charts";
import { useEffect, useRef } from "react";

import { formatPercent } from "@/lib/format";
import { intlLocale } from "@/lib/locales";
import type { Candle } from "@/lib/types";

const COLORS = ["#2563eb", "#f59e0b", "#db2777", "#10b981"];
export const compareColor = (i: number) => COLORS[i % COLORS.length] ?? "#2563eb";

export interface ComparePoint {
  time: string;
  value: number;
}

/** Closing prices as % change from the first close in the range (0 % at the start). */
export function normalise(candles: readonly Candle[]): ComparePoint[] {
  const base = candles[0]?.close;
  if (!base) return [];
  return candles.map((c) => ({ time: c.ts.slice(0, 10), value: ((c.close - base) / base) * 100 }));
}

function isDark(): boolean {
  const theme = document.documentElement.dataset.theme;
  if (theme === "dark") return true;
  if (theme === "light") return false;
  return window.matchMedia("(prefers-color-scheme: dark)").matches;
}

/** Several lines on one % scale. The TradingView attribution logo stays on (licence). */
export function CompareChart({
  series,
  locale,
  label,
}: {
  series: { symbol: string; color: string; points: ComparePoint[] }[];
  locale: string;
  label: string;
}) {
  const container = useRef<HTMLDivElement>(null);
  const ref = useRef<{ chart: IChartApi; lib: typeof import("lightweight-charts"); lines: Map<string, ISeriesApi<"Line">> } | null>(null);
  const latest = useRef(series);

  const sync = () => {
    const r = ref.current;
    if (!r) return;
    const wanted = new Set(latest.current.map((s) => s.symbol));
    for (const [sym, line] of r.lines) {
      if (!wanted.has(sym)) {
        r.chart.removeSeries(line);
        r.lines.delete(sym);
      }
    }
    for (const s of latest.current) {
      let line = r.lines.get(s.symbol);
      if (!line) {
        line = r.chart.addSeries(r.lib.LineSeries, {
          lineWidth: 2,
          priceLineVisible: false,
          title: s.symbol,
          priceFormat: { type: "custom", formatter: (p: number) => formatPercent(p, locale), minMove: 0.01 },
        });
        r.lines.set(s.symbol, line);
      }
      line.applyOptions({ color: s.color });
      line.setData(s.points);
    }
    r.chart.timeScale().fitContent();
  };

  useEffect(() => {
    let disposed = false;
    let cleanup = () => {};
    void import("lightweight-charts").then((lib) => {
      if (disposed || !container.current) return;
      const dark = isDark();
      const chart = lib.createChart(container.current, {
        autoSize: true,
        layout: {
          background: { type: lib.ColorType.Solid, color: dark ? "#0f172a" : "#ffffff" },
          textColor: dark ? "#cbd5e1" : "#334155",
          attributionLogo: true,
        },
        grid: { vertLines: { color: dark ? "#1e293b" : "#f1f5f9" }, horzLines: { color: dark ? "#1e293b" : "#f1f5f9" } },
        rightPriceScale: { borderVisible: false },
        timeScale: { borderVisible: false },
        localization: { locale: intlLocale(locale) },
        handleScroll: { vertTouchDrag: false },
      });
      ref.current = { chart, lib, lines: new Map() };
      sync();
      cleanup = () => {
        chart.remove();
        ref.current = null;
      };
    });
    return () => {
      disposed = true;
      cleanup();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [locale]);

  useEffect(() => {
    latest.current = series;
    sync();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [series]);

  return <div ref={container} role="img" aria-label={label} className="h-72 w-full sm:h-96" data-testid="compare-chart" />;
}
