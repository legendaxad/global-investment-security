"use client";

import dynamic from "next/dynamic";
import { useTranslations } from "next-intl";
import { useEffect, useMemo, useRef, useState } from "react";

import { IndicatorToggles, toggled } from "@/components/chart-controls";
import type { Indicator } from "@/components/stock-chart";
import { Segments, Skeleton } from "@/components/ui";
import { sampleCandles } from "@/lib/fx/sample-candles";
import { CHART_RANGES, type ChartRange } from "@/lib/types";

const CHART_BOX = "h-72 w-full sm:h-96";
const StockChart = dynamic(() => import("@/components/stock-chart").then((m) => m.StockChart), {
  ssr: false,
  loading: () => <Skeleton className={CHART_BOX} />,
});

/** The real chart component on invented prices. The chart library loads only when this comes near. */
export function ChartDemo() {
  const t = useTranslations("home");
  const ts = useTranslations("stock");
  const [range, setRange] = useState<ChartRange>("6M");
  const [indicators, setIndicators] = useState<Indicator[]>(["sma20"]);
  const [near, setNear] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const candles = useMemo(() => sampleCandles(range), [range]);

  useEffect(() => {
    if (!box.current) return;
    const seen = new IntersectionObserver(
      ([entry]) => {
        if (!entry?.isIntersecting) return;
        setNear(true);
        seen.disconnect();
      },
      { rootMargin: "400px" },
    );
    seen.observe(box.current);
    return () => seen.disconnect();
  }, []);

  return (
    <div ref={box} className="panel p-4 sm:p-5">
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <p className="text-sm font-medium text-amber-800 dark:text-amber-200">{t("chartSample")}</p>
        <Segments label={ts("range")} value={range} onChange={setRange} options={CHART_RANGES.map((r) => [r, r] as const)} />
      </div>
      {near ? <StockChart candles={candles} symbol={t("chartSymbol")} range={range} indicators={indicators} /> : <Skeleton className={CHART_BOX} />}
      <div className="mt-4">
        <IndicatorToggles active={indicators} onToggle={(i) => setIndicators((cur) => toggled(cur, i))} />
      </div>
    </div>
  );
}
