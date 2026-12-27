"use client";

import type { IChartApi, ISeriesApi } from "lightweight-charts";
import { useEffect, useRef } from "react";

import { formatPercent } from "@/lib/format";
import { chartLook, onThemeChange } from "@/lib/fx/palette";
import { intlLocale } from "@/lib/locales";
import type { Candle } from "@/lib/types";

const COLORS = ["#2e8bff", "#f5a524", "#e8549b", "#23b981"];
export const compareColor = (i: number) => COLORS[i % COLORS.length] ?? "#2e8bff";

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
      const chart = lib.createChart(container.current, {
        autoSize: true,
        ...chartLook(lib),
        rightPriceScale: { borderVisible: false },
        timeScale: { borderVisible: false },
        localization: { locale: intlLocale(locale) },
        handleScroll: { vertTouchDrag: false },
      });
      ref.current = { chart, lib, lines: new Map() };
      sync();
      const stopWatching = onThemeChange(() => chart.applyOptions(chartLook(lib)));
      cleanup = () => {
        stopWatching();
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

  return <div ref={container} role="group" aria-label={label} className="h-72 w-full sm:h-96" data-testid="compare-chart" />;
}
