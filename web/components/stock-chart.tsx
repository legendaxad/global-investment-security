"use client";

import type { IChartApi, ISeriesApi } from "lightweight-charts";
import { useLocale, useTranslations } from "next-intl";
import { useEffect, useRef } from "react";

import { formatPrice } from "@/lib/format";
import { intlLocale } from "@/lib/locales";
import type { Candle } from "@/lib/types";

function isDark(): boolean {
  const theme = document.documentElement.dataset.theme;
  if (theme === "dark") return true;
  if (theme === "light") return false;
  return window.matchMedia("(prefers-color-scheme: dark)").matches;
}

function palette(dark: boolean) {
  return dark
    ? { bg: "#0f172a", text: "#cbd5e1", grid: "#1e293b", up: "#34d399", down: "#f87171", upVol: "rgba(52,211,153,0.35)", downVol: "rgba(248,113,113,0.35)" }
    : { bg: "#ffffff", text: "#334155", grid: "#f1f5f9", up: "#0f8a4f", down: "#c62f2f", upVol: "rgba(15,138,79,0.3)", downVol: "rgba(198,47,47,0.3)" };
}

/**
 * Daily candlesticks with volume (TradingView lightweight-charts). Resizes with its
 * container (autoSize uses a ResizeObserver) and follows light/dark mode.
 * The TradingView attribution logo stays on, as the library's licence requires.
 */
export function StockChart({ candles, symbol, range }: { candles: Candle[]; symbol: string; range: string }) {
  const t = useTranslations("stock");
  const locale = useLocale();
  const container = useRef<HTMLDivElement>(null);
  const chartRef = useRef<{ chart: IChartApi; price: ISeriesApi<"Candlestick">; volume: ISeriesApi<"Histogram"> } | null>(null);

  // Create once.
  useEffect(() => {
    let disposed = false;
    let cleanup = () => {};
    void import("lightweight-charts").then(({ createChart, CandlestickSeries, HistogramSeries, ColorType }) => {
      if (disposed || !container.current) return;
      const colors = palette(isDark());
      const chart = createChart(container.current, {
        autoSize: true,
        layout: { background: { type: ColorType.Solid, color: colors.bg }, textColor: colors.text, attributionLogo: true },
        grid: { vertLines: { color: colors.grid }, horzLines: { color: colors.grid } },
        rightPriceScale: { borderVisible: false },
        timeScale: { borderVisible: false },
        localization: { locale: intlLocale(locale) },
        handleScroll: { vertTouchDrag: false },
      });
      const price = chart.addSeries(CandlestickSeries, {
        upColor: colors.up,
        downColor: colors.down,
        wickUpColor: colors.up,
        wickDownColor: colors.down,
        borderVisible: false,
        priceFormat: { type: "custom", formatter: (p: number) => formatPrice(p, locale), minMove: 0.01 },
      });
      price.priceScale().applyOptions({ scaleMargins: { top: 0.08, bottom: 0.28 } });
      const volume = chart.addSeries(HistogramSeries, {
        priceFormat: { type: "volume" },
        priceScaleId: "",
        lastValueVisible: false,
        priceLineVisible: false,
      });
      volume.priceScale().applyOptions({ scaleMargins: { top: 0.78, bottom: 0 } });
      chartRef.current = { chart, price, volume };

      const restyle = () => {
        const c = palette(isDark());
        chart.applyOptions({
          layout: { background: { type: ColorType.Solid, color: c.bg }, textColor: c.text },
          grid: { vertLines: { color: c.grid }, horzLines: { color: c.grid } },
        });
        price.applyOptions({ upColor: c.up, downColor: c.down, wickUpColor: c.up, wickDownColor: c.down });
      };
      const media = window.matchMedia("(prefers-color-scheme: dark)");
      media.addEventListener("change", restyle);
      window.addEventListener("themechange", restyle);
      cleanup = () => {
        media.removeEventListener("change", restyle);
        window.removeEventListener("themechange", restyle);
        chart.remove();
        chartRef.current = null;
      };
      setData(candles);
    });
    return () => {
      disposed = true;
      cleanup();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [locale]);

  function setData(rows: Candle[]) {
    const ref = chartRef.current;
    if (!ref) return;
    const colors = palette(isDark());
    const byDay = rows.map((c) => ({ ...c, time: c.ts.slice(0, 10) }));
    ref.price.setData(byDay.map(({ time, open, high, low, close }) => ({ time, open, high, low, close })));
    ref.volume.setData(
      byDay.map(({ time, volume, open, close }) => ({ time, value: volume, color: close >= open ? colors.upVol : colors.downVol })),
    );
    ref.chart.timeScale().fitContent();
  }

  useEffect(() => setData(candles), [candles]); // eslint-disable-line react-hooks/exhaustive-deps

  const first = candles[0];
  const last = candles[candles.length - 1];
  return (
    <figure className="m-0">
      <div
        ref={container}
        role="img"
        aria-label={t("chartLabel", { symbol, range })}
        className="h-72 w-full sm:h-96"
        data-testid="stock-chart"
      />
      {first && last && (
        <figcaption className="sr-only">
          {symbol}: {first.ts.slice(0, 10)} {formatPrice(first.close, locale)} → {last.ts.slice(0, 10)} {formatPrice(last.close, locale)}
        </figcaption>
      )}
    </figure>
  );
}
