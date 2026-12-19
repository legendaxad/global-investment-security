"use client";

import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { CalendarClock, Coins, FlaskConical } from "lucide-react";
import Link from "next/link";
import { useLocale, useTranslations } from "next-intl";
import { useState } from "react";

import { daysUntil } from "@/components/earnings";
import { Disclaimer, StaleNote } from "@/components/market";
import { Card, CardTitle, EmptyState, ErrorBox, LoadingRows, Notice, PageTitle, cx } from "@/components/ui";
import { api, seg } from "@/lib/api";
import { dividendDay, formatDividend, frequencyText } from "@/lib/dividend-text";
import { formatPercent } from "@/lib/format";
import type { HoldingDividend, PortfolioDividends, UpcomingDividend, UpcomingDividends } from "@/lib/types";

/** While some holdings have no data yet (small provider budget), ask again every minute. */
const PENDING_REFRESH_MS = 60_000;
const WINDOWS = [30, 60, 90] as const;
type Window = (typeof WINDOWS)[number];

export const dividendPortfolioKey = ["dividends", "portfolio"] as const;

export function DividendsView() {
  const t = useTranslations("dividends");
  const portfolio = useQuery({
    queryKey: dividendPortfolioKey,
    queryFn: () => api<PortfolioDividends>("dividends/portfolio"),
    staleTime: 5 * 60_000,
    refetchInterval: (q) => ((q.state.data?.pending ?? 0) > 0 ? PENDING_REFRESH_MS : false),
  });
  const p = portfolio.data;
  return (
    <div className="space-y-5">
      <PageTitle>{t("title")}</PageTitle>
      <p className="text-sm text-slate-600 dark:text-slate-400">{t("subtitle")}</p>
      {portfolio.isPending && <LoadingRows rows={3} />}
      {portfolio.isError && <ErrorBox error={portfolio.error} onRetry={() => void portfolio.refetch()} />}
      {p && !p.paper_trading && <Notice>{t("paperOff")}</Notice>}
      {p && p.paper_trading && p.holdings.length === 0 && (
        <EmptyState icon={<FlaskConical className="size-6" />} title={t("noHoldings")}>
          <Link href="/paper" className="text-brand-700 underline dark:text-brand-100">
            {t("noHoldingsLink")}
          </Link>
        </EmptyState>
      )}
      {p && p.holdings.length > 0 && <SummaryCard data={p} />}
      <UpcomingCard />
      {p && p.holdings.length > 0 && <HoldingsCard data={p} />}
      <Disclaimer />
    </div>
  );
}

function SummaryCard({ data }: { data: PortfolioDividends }) {
  const t = useTranslations("dividends");
  const locale = useLocale();
  const { totals } = data;
  const pct = (v: number | null) => formatPercent(v, locale, { signed: false });
  return (
    <Card aria-labelledby="dividend-summary">
      <CardTitle id="dividend-summary">{t("summary")}</CardTitle>
      <dl className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <Tile label={t("yearlyIncome")} testId="dividend-yearly">{formatDividend(totals.annual_income, locale)}</Tile>
        <Tile label={t("monthlyIncome")} testId="dividend-monthly">{formatDividend(totals.monthly_income, locale)}</Tile>
        <Tile label={t("portfolioYield")} hint={t("portfolioYieldHint")} testId="dividend-yield">{pct(totals.portfolio_yield)}</Tile>
        <Tile label={t("yieldOnCost")} hint={t("yieldOnCostHint")}>{pct(totals.yield_on_cost)}</Tile>
      </dl>
      <p className="mt-3 text-sm text-slate-600 dark:text-slate-400">
        {t("payingCount", { count: totals.paying, max: data.holdings.length })}
      </p>
      {data.pending > 0 && <p className="mt-2 text-sm text-amber-700 dark:text-amber-300" role="status">{t("pending", { count: data.pending })}</p>}
      <StaleNote stale={data.stale} />
    </Card>
  );
}

function Tile({ label, hint, testId, children }: { label: string; hint?: string; testId?: string; children: React.ReactNode }) {
  return (
    <div className="rounded-xl border border-slate-200 p-4 dark:border-slate-800">
      <dt className="text-xs text-slate-500 dark:text-slate-400">{label}</dt>
      <dd className="mt-1 text-lg font-semibold tabular-nums text-slate-900 dark:text-white" data-testid={testId}>
        {children}
      </dd>
      {hint && <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">{hint}</p>}
    </div>
  );
}

function UpcomingCard() {
  const t = useTranslations("dividends");
  const locale = useLocale();
  const [days, setDays] = useState<Window>(30);
  const q = useQuery({
    queryKey: ["dividends", "upcoming", days],
    queryFn: () => api<UpcomingDividends>("dividends/upcoming", { query: { days } }),
    placeholderData: keepPreviousData,
    staleTime: 5 * 60_000,
    refetchInterval: (query) => ((query.state.data?.pending ?? 0) > 0 ? PENDING_REFRESH_MS : false),
  });
  return (
    <Card aria-labelledby="dividend-upcoming">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
        <h2 id="dividend-upcoming" className="text-base font-semibold text-slate-900 dark:text-slate-100">
          {t("upcoming")}
        </h2>
        <div role="radiogroup" aria-label={t("window")} className="inline-flex rounded-lg border border-slate-200 p-0.5 dark:border-slate-700">
          {WINDOWS.map((w) => (
            <button
              key={w}
              type="button"
              role="radio"
              aria-checked={days === w}
              onClick={() => setDays(w)}
              className={cx(
                "min-h-9 rounded-md px-2.5 text-sm font-medium",
                days === w ? "bg-brand-600 text-white" : "text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800",
              )}
            >
              {t("days", { count: w })}
            </button>
          ))}
        </div>
      </div>
      <p className="-mt-1 mb-3 text-sm text-slate-600 dark:text-slate-400">{t("upcomingHint")}</p>
      {q.isPending ? (
        <LoadingRows rows={3} />
      ) : q.isError ? (
        <ErrorBox error={q.error} onRetry={() => void q.refetch()} />
      ) : (
        <>
          {q.data.items.length === 0 ? (
            <EmptyState icon={<CalendarClock className="size-6" />} title={t("noUpcoming", { count: q.data.days })} />
          ) : (
            <ul className={cx("divide-y divide-slate-100 dark:divide-slate-800", q.isFetching && "opacity-60")} data-testid="dividend-upcoming">
              {q.data.items.map((item) => (
                <UpcomingRow key={`${item.symbol}-${item.ex_date}-${item.kind}`} item={item} />
              ))}
            </ul>
          )}
          {q.data.expected_total > 0 && (
            <p className="mt-3 text-sm font-medium text-slate-800 dark:text-slate-200" data-testid="dividend-expected">
              {t("expectedTotal", { amount: formatDividend(q.data.expected_total, locale), count: q.data.days })}
            </p>
          )}
          {q.data.pending > 0 && <p className="mt-2 text-xs text-amber-700 dark:text-amber-300">{t("pending", { count: q.data.pending })}</p>}
          <StaleNote stale={q.data.stale} />
        </>
      )}
      <p className="mt-3 text-xs text-slate-500 dark:text-slate-400">{t("declaredOnly")}</p>
    </Card>
  );
}

function UpcomingRow({ item }: { item: UpcomingDividend }) {
  const t = useTranslations("dividends");
  const locale = useLocale();
  const exAhead = item.date === item.ex_date;
  const days = daysUntil(item.date);
  return (
    <li>
      <Link href={`/stocks/${seg(item.symbol)}`} className="flex items-center gap-3 rounded-md px-1 py-2 hover:bg-slate-50 dark:hover:bg-slate-800/60">
        <span className="flex w-12 shrink-0 flex-col items-center rounded-md bg-brand-50 py-1 text-brand-700 dark:bg-brand-700/40 dark:text-brand-100">
          <span className="text-[10px] font-semibold uppercase">
            {new Intl.DateTimeFormat(locale, { month: "short", timeZone: "UTC" }).format(new Date(`${item.date}T12:00:00Z`))}
          </span>
          <span className="text-lg leading-none font-bold">{Number(item.date.slice(8, 10))}</span>
        </span>
        <span className="min-w-0 flex-1">
          <span className="flex flex-wrap items-center gap-1.5">
            <span className="font-semibold text-slate-900 dark:text-slate-100">{item.symbol}</span>
            <span
              className={cx(
                "rounded-full px-2 py-0.5 text-[11px] font-medium",
                exAhead ? "bg-amber-100 text-amber-800 dark:bg-amber-900/50 dark:text-amber-200" : "bg-emerald-100 text-emerald-800 dark:bg-emerald-900/50 dark:text-emerald-200",
              )}
            >
              {exAhead ? t("exDividend") : t("payment")}
            </span>
            {item.in_portfolio && <span className="text-[11px] text-slate-500 dark:text-slate-400">{t("held", { count: item.shares ?? 0 })}</span>}
            {!item.in_portfolio && item.in_watchlist && <span className="text-[11px] text-slate-500 dark:text-slate-400">{t("watched")}</span>}
          </span>
          <span className="block truncate text-xs text-slate-500 dark:text-slate-400">
            {item.name}
            {exAhead && item.pay_date && ` · ${t("paidOn", { date: dividendDay(item.pay_date, locale) })}`}
            {!exAhead && ` · ${t("exOn", { date: dividendDay(item.ex_date, locale) })}`}
          </span>
        </span>
        <span className="text-right text-xs text-slate-600 dark:text-slate-300">
          <span className="tabular block font-medium">{t("perShare", { amount: formatDividend(item.amount, locale, item.currency) })}</span>
          {item.expected_amount != null ? (
            <span className="tabular block text-emerald-700 dark:text-emerald-300">{t("expected", { amount: formatDividend(item.expected_amount, locale) })}</span>
          ) : (
            <span className="block text-slate-500 dark:text-slate-400">
              {days <= 0 ? t("today") : days === 1 ? t("tomorrow") : t("inDays", { count: days })}
            </span>
          )}
        </span>
      </Link>
    </li>
  );
}

function HoldingsCard({ data }: { data: PortfolioDividends }) {
  const t = useTranslations("dividends");
  return (
    <Card aria-labelledby="dividend-holdings">
      <CardTitle id="dividend-holdings">{t("holdings")}</CardTitle>
      <div className="overflow-x-auto">
        <table className="w-full text-sm" data-testid="dividend-holdings">
          <thead>
            <tr className="text-left text-xs text-slate-500 dark:text-slate-400">
              <th scope="col" className="pb-2 pr-3 font-medium">{t("stock")}</th>
              <th scope="col" className="pb-2 pr-3 text-right font-medium">{t("annualPerShare")}</th>
              <th scope="col" className="pb-2 pr-3 text-right font-medium">{t("annualIncome")}</th>
              <th scope="col" className="pb-2 pr-3 text-right font-medium">{t("yield")}</th>
              <th scope="col" className="pb-2 pr-3 text-right font-medium">{t("yieldOnCost")}</th>
              <th scope="col" className="pb-2 pr-3 font-medium">{t("frequency")}</th>
              <th scope="col" className="pb-2 pr-3 font-medium">{t("nextExDate")}</th>
              <th scope="col" className="pb-2 font-medium">{t("nextPayDate")}</th>
            </tr>
          </thead>
          <tbody>
            {data.holdings.map((h) => (
              <HoldingRow key={h.symbol} h={h} />
            ))}
          </tbody>
        </table>
      </div>
      <p className="mt-3 text-xs text-slate-500 dark:text-slate-400">{t("holdingsNote")}</p>
    </Card>
  );
}

function HoldingRow({ h }: { h: HoldingDividend }) {
  const t = useTranslations("dividends");
  const locale = useLocale();
  const pct = (v: number | null) => formatPercent(v, locale, { signed: false });
  const date = (iso: string | null) => (iso ? dividendDay(iso, locale) : h.source === "finnhub" ? "—" : t("notDeclared"));
  return (
    <tr className="border-t border-slate-100 dark:border-slate-800" data-testid={`dividend-row-${h.symbol}`}>
      <td className="py-2 pr-3">
        <Link href={`/stocks/${seg(h.symbol)}`} className="font-medium text-brand-700 hover:underline dark:text-brand-100">
          {h.symbol}
        </Link>{" "}
        <span className="tabular-nums">× {h.qty}</span>
        <span className="block max-w-48 truncate text-xs text-slate-500 dark:text-slate-400">{h.name}</span>
      </td>
      {h.status === "ok" ? (
        <>
          <td className="tabular py-2 pr-3 text-right">{formatDividend(h.annual_dividend, locale)}</td>
          <td className="tabular py-2 pr-3 text-right font-medium">{formatDividend(h.annual_income, locale)}</td>
          <td className="tabular py-2 pr-3 text-right">{pct(h.yield_on_price)}</td>
          <td className="tabular py-2 pr-3 text-right">{pct(h.yield_on_cost)}</td>
          <td className="py-2 pr-3">{h.source === "finnhub" ? "—" : frequencyText(h.frequency, (k) => t(k as never))}</td>
          <td className="py-2 pr-3 whitespace-nowrap">{date(h.next_ex_date)}</td>
          <td className="py-2 whitespace-nowrap">
            {date(h.next_pay_date)}
            {h.next_pay_date && h.next_amount != null && (
              <span className="tabular block text-xs text-slate-500 dark:text-slate-400">{formatDividend(h.next_amount * h.qty, locale)}</span>
            )}
          </td>
        </>
      ) : (
        <td colSpan={7} className="py-2 text-slate-500 dark:text-slate-400">
          {h.status === "no_dividend" ? (
            <span className="inline-flex items-center gap-1.5">
              <Coins className="size-4" aria-hidden />
              {t("noDividend")}
            </span>
          ) : (
            <span role="status">{t("loadingData")}</span>
          )}
        </td>
      )}
    </tr>
  );
}
