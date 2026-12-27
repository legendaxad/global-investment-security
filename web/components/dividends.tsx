"use client";

import { useQuery } from "@tanstack/react-query";
import { Coins } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useEffect, useRef, useState } from "react";

import { Disclaimer, StaleNote } from "@/components/market";
import { Card, CardTitle, EmptyState, ErrorBox, Skeleton, cx } from "@/components/ui";
import { api, seg } from "@/lib/api";
import { dividendDay, formatDividend, frequencyText } from "@/lib/dividend-text";
import { formatPercent } from "@/lib/format";
import type { DividendEvent, DividendKind, SymbolDividends } from "@/lib/types";

export const dividendKey = (symbol: string) => ["dividends", symbol] as const;

const KIND_COLOR: Record<DividendKind, string> = {
  regular: "#2563eb",
  special: "#f59e0b",
  capital_gain: "#94a3b8",
};

/** Today's date (UTC) as YYYY-MM-DD, to compare with dividend dates. */
export function todayIso(now: Date = new Date()): string {
  return now.toISOString().slice(0, 10);
}

export interface Bar {
  event: DividendEvent;
  x: number;
  width: number;
  height: number;
  declared: boolean; // ex-date still ahead: announced, not paid yet
}

export interface BarLayout {
  bars: Bar[];
  max: number;
  years: { year: number; x: number }[];
}

/** One bar per payment, oldest left, on a `width` x `height` canvas. */
export function layoutBars(history: DividendEvent[], width: number, height: number, today = todayIso()): BarLayout {
  const events = [...history].sort((a, b) => a.ex_date.localeCompare(b.ex_date));
  const max = Math.max(0, ...events.map((e) => e.amount));
  if (events.length === 0 || max <= 0) return { bars: [], max: 0, years: [] };
  const slot = width / events.length;
  const barWidth = Math.max(1, Math.min(slot * 0.7, 28));
  const bars = events.map((event, i) => ({
    event,
    x: i * slot + (slot - barWidth) / 2,
    width: barWidth,
    height: (event.amount / max) * height,
    declared: event.ex_date > today,
  }));
  const years: { year: number; x: number }[] = [];
  for (const bar of bars) {
    const year = Number(bar.event.ex_date.slice(0, 4));
    if (years.at(-1)?.year !== year) years.push({ year, x: bar.x });
  }
  return { bars, max, years };
}

const H = 180;
const TOP = 12;
const AXIS = 22;
const LEFT = 56;

/** The element's width in CSS pixels, kept up to date (so chart text stays at its real size). */
function useWidth<T extends HTMLElement>(fallback: number) {
  const ref = useRef<T>(null);
  const [width, setWidth] = useState(fallback);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const update = () => setWidth(Math.max(200, Math.round(el.clientWidth)) || fallback);
    update();
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(update);
    observer.observe(el);
    return () => observer.disconnect();
  }, [fallback]);
  return [ref, width] as const;
}

export function DividendHistoryChart({ history }: { history: DividendEvent[] }) {
  const t = useTranslations("dividends");
  const locale = useLocale();
  const [ref, W] = useWidth<HTMLElement>(600);
  const plotH = H - TOP - AXIS;
  const { bars, max, years } = layoutBars(history, W - LEFT, plotH);
  if (bars.length === 0) return null;
  const kinds = [...new Set(bars.map((b) => b.event.kind))];
  return (
    <figure className="space-y-2" ref={ref}>
      <svg width={W} height={H} viewBox={`0 0 ${W} ${H}`} className="block max-w-full" role="img" aria-label={t("chartLabel", { count: bars.length })} data-testid="dividend-chart">
        {[0, 0.5, 1].map((f) => {
          const y = TOP + plotH - f * plotH;
          return (
            <g key={f}>
              <line x1={LEFT} x2={W} y1={y} y2={y} stroke="currentColor" strokeWidth={0.5} className="text-slate-200 dark:text-slate-700" />
              <text x={LEFT - 6} y={y + 3.5} textAnchor="end" fontSize={11} fill="currentColor" className="text-slate-400">
                {formatDividend(max * f, locale)}
              </text>
            </g>
          );
        })}
        {bars.map((b) => (
          <rect
            key={`${b.event.ex_date}-${b.event.kind}`}
            x={LEFT + b.x}
            y={TOP + plotH - b.height}
            width={b.width}
            height={Math.max(b.height, 1)}
            rx={1.5}
            fill={KIND_COLOR[b.event.kind]}
            fillOpacity={b.declared ? 0.35 : 1}
            stroke={b.declared ? KIND_COLOR[b.event.kind] : undefined}
            strokeDasharray={b.declared ? "3 2" : undefined}
          >
            <title>{`${dividendDay(b.event.ex_date, locale)}: ${formatDividend(b.event.amount, locale)}${b.declared ? ` (${t("declared")})` : ""}`}</title>
          </rect>
        ))}
        {years.map((y) => (
          <text key={y.year} x={LEFT + y.x} y={H - 6} fontSize={11} fill="currentColor" className="text-slate-600 dark:text-slate-400">
            {y.year}
          </text>
        ))}
      </svg>
      <figcaption className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-slate-600 dark:text-slate-400">
        {kinds.map((k) => (
          <span key={k} className="inline-flex items-center gap-1.5">
            <span aria-hidden className="size-2.5 rounded-sm" style={{ backgroundColor: KIND_COLOR[k] }} />
            {t(`kind.${k}`)}
          </span>
        ))}
        {bars.some((b) => b.declared) && (
          <span className="inline-flex items-center gap-1.5">
            <span aria-hidden className="size-2.5 rounded-sm border border-dashed border-brand-600 bg-brand-600/30" />
            {t("declared")}
          </span>
        )}
      </figcaption>
    </figure>
  );
}

function Stat({ label, value, hint, testId }: { label: string; value: string; hint?: string | null; testId?: string }) {
  return (
    <div>
      <dt className="text-xs text-slate-600 dark:text-slate-400">{label}</dt>
      <dd className="tabular font-medium text-slate-900 dark:text-slate-100" data-testid={testId}>
        {value}
        {hint && <span className="block text-xs font-normal text-slate-600 dark:text-slate-400">{hint}</span>}
      </dd>
    </div>
  );
}

/** Dividend stats, a history chart and the payment list, for the stock page. */
export function StockDividends({ symbol }: { symbol: string }) {
  const t = useTranslations("dividends");
  const q = useQuery({
    queryKey: dividendKey(symbol),
    queryFn: () => api<SymbolDividends>(`dividends/${seg(symbol)}`),
    staleTime: 60 * 60_000,
  });
  return (
    <Card aria-labelledby="stock-dividends-title">
      <CardTitle id="stock-dividends-title">{t("title")}</CardTitle>
      {q.isPending ? (
        <Skeleton className="h-40 w-full" />
      ) : q.isError ? (
        <ErrorBox error={q.error} onRetry={() => void q.refetch()} />
      ) : (
        <StockDividendsBody data={q.data} />
      )}
    </Card>
  );
}

export function StockDividendsBody({ data }: { data: SymbolDividends }) {
  const t = useTranslations("dividends");
  const locale = useLocale();
  const s = data.summary;
  const pct = (v: number | null) => formatPercent(v, locale, { signed: false });
  return (
    <div className="space-y-4">
      {!s.pays_dividend ? (
        <EmptyState icon={<Coins className="size-6" />} title={<span data-testid="no-dividend">{t("noDividend")}</span>}>
          {t("noDividendText")}
        </EmptyState>
      ) : (
        <dl className="grid grid-cols-2 gap-x-4 gap-y-3 text-sm sm:grid-cols-4" data-testid="dividend-stats">
          <Stat label={t("annualPerShare")} value={formatDividend(s.annual_dividend, locale)} testId="dividend-annual" />
          <Stat label={t("yield")} value={pct(data.dividend_yield)} />
          <Stat label={t("frequency")} value={frequencyText(s.frequency, (k) => t(k as never))} />
          <Stat label={t("payoutRatio")} value={pct(data.payout_ratio)} />
          <Stat
            label={t("nextExDate")}
            value={s.next_ex_date ? dividendDay(s.next_ex_date, locale) : t("notDeclared")}
            hint={s.next_ex_date && s.next_amount != null ? t("perShare", { amount: formatDividend(s.next_amount, locale) }) : null}
          />
          <Stat label={t("nextPayDate")} value={s.next_pay_date ? dividendDay(s.next_pay_date, locale) : t("notDeclared")} />
          <Stat label={t("growth1y")} value={formatPercent(s.growth_1y, locale)} />
          <Stat label={t("growth5y")} value={formatPercent(data.growth_5y, locale)} />
        </dl>
      )}
      {s.source === "finnhub" && <p className="text-xs text-amber-700 dark:text-amber-300">{t("finnhubOnly")}</p>}
      {data.history.length > 0 && (
        <>
          <DividendHistoryChart history={data.history} />
          <details className="text-sm">
            <summary className="cursor-pointer font-medium text-brand-700 dark:text-brand-100">{t("historyTable", { count: data.history.length })}</summary>
            <div className="mt-2 max-h-72 overflow-auto">
              <table className="data-table w-full text-sm" data-testid="dividend-history">
                <thead>
                  <tr className="text-left text-xs text-slate-600 dark:text-slate-400">
                    <th scope="col" className="py-1 pr-3 font-medium">{t("exDate")}</th>
                    <th scope="col" className="py-1 pr-3 font-medium">{t("payDate")}</th>
                    <th scope="col" className="py-1 pr-3 text-right font-medium">{t("amount")}</th>
                    <th scope="col" className="py-1 font-medium">{t("type")}</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-(--panel-line)">
                  {data.history.map((e) => (
                    <tr key={`${e.ex_date}-${e.kind}`} className={cx(e.ex_date > todayIso() && "text-slate-600 dark:text-slate-400")}>
                      <td className="py-1.5 pr-3">{dividendDay(e.ex_date, locale)}</td>
                      <td className="py-1.5 pr-3">{dividendDay(e.pay_date, locale)}</td>
                      <td className="tabular py-1.5 pr-3 text-right">{formatDividend(e.amount, locale, e.currency)}</td>
                      <td className="py-1.5 text-xs">
                        {t(`kind.${e.kind}`)}
                        {e.ex_date > todayIso() && ` · ${t("declared")}`}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </details>
        </>
      )}
      <StaleNote stale={data.stale} />
      <Disclaimer />
    </div>
  );
}
