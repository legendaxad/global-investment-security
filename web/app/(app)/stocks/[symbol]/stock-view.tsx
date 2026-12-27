"use client";

import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { ArrowLeft, Building2, ExternalLink, GitCompareArrows, SearchX, Sparkles } from "lucide-react";
import Link from "next/link";
import { useLocale, useTranslations } from "next-intl";
import { useState } from "react";

import { AddToWatchlist } from "@/components/add-to-watchlist";
import { AlertForm } from "@/components/alert-form";
import { IndicatorToggles, toggled } from "@/components/chart-controls";
import { StockDiscussion } from "@/components/community";
import { StockDividends } from "@/components/dividends";
import { StockEarnings } from "@/components/earnings";
import { NewsCard } from "@/components/market-pulse";
import { PaperTicket } from "@/components/paper-ticket";
import { DayRange, DelayedBadge, Disclaimer, Price, PriceChange, StaleNote } from "@/components/market";
import { StockChart, type Indicator } from "@/components/stock-chart";
import { Card, CardTitle, EmptyState, ErrorBox, Segments, Skeleton, Stat, buttonClass, cx } from "@/components/ui";
import { ApiError, api, seg } from "@/lib/api";
import { IMAGE_HOSTS } from "@/lib/csp";
import { formatChange, formatCompact, formatDate, formatDateTime, formatNumber, formatPercent, formatPrice } from "@/lib/format";
import { useMe, useTimeZone } from "@/lib/hooks";
import { CHART_RANGES, type CandlesResponse, type ChartRange, type QuoteResponse, type StockDetail } from "@/lib/types";

const QUOTE_REFRESH_MS = 30_000;

export function StockView({ symbol }: { symbol: string }) {
  const t = useTranslations("stock");
  const tp = useTranslations("paper");
  const ta = useTranslations("assistant");
  const { data: me } = useMe();
  const detail = useQuery({ queryKey: ["stock", symbol], queryFn: () => api<StockDetail>(`stocks/${seg(symbol)}`), staleTime: 10 * 60_000 });

  if (detail.isError && detail.error instanceof ApiError && detail.error.status === 404) {
    return (
      <EmptyState icon={<SearchX className="size-8" />} title={t("notFound", { symbol })}>
        <Link href="/search" className="text-brand-700 underline dark:text-brand-100">
          {t("backToSearch")}
        </Link>
      </EmptyState>
    );
  }

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <Link href="/search" className="inline-flex items-center gap-1 text-sm text-slate-600 hover:text-slate-900 dark:text-slate-400 dark:hover:text-white">
          <ArrowLeft className="size-4" aria-hidden />
          {t("backToSearch")}
        </Link>
        <div className="flex flex-wrap gap-2">
          <Link href={`/compare?symbols=${encodeURIComponent(symbol)},SPY`} className={buttonClass("secondary", "sm")}>
            <GitCompareArrows className="size-4" aria-hidden />
            {t("compareWith")}
          </Link>
          <Link href={`/assistant?ask=${encodeURIComponent(ta("askAboutPrompt", { symbol }))}`} className={buttonClass("secondary", "sm")}>
            <Sparkles className="size-4" aria-hidden />
            {ta("askAbout", { symbol })}
          </Link>
        </div>
      </div>
      <QuoteHeader symbol={symbol} detail={detail.data} detailError={detail.isError ? detail.error : null} onRetry={() => void detail.refetch()} />
      <div className="grid items-start gap-5 lg:grid-cols-[minmax(0,1fr)_21rem]">
        <div className="min-w-0 space-y-5">
          <ChartCard symbol={symbol} />
          <div className="grid gap-5 md:grid-cols-2">
            <MetricsCard detail={detail.data} loading={detail.isPending} />
            <ProfileCard detail={detail.data} loading={detail.isPending} />
          </div>
          <StockDividends symbol={symbol} />
          <StockEarnings symbol={symbol} />
        </div>
        <aside aria-label={t("actions")} className="min-w-0 space-y-5">
          {me?.paper_trading && (
            <Card aria-labelledby="paper-ticket">
              <CardTitle id="paper-ticket">{tp("ticketTitle")}</CardTitle>
              <PaperTicket symbol={symbol} />
            </Card>
          )}
          <Card aria-labelledby="add-wl">
            <CardTitle id="add-wl">{t("addToWatchlist")}</CardTitle>
            <AddToWatchlist symbol={symbol} />
          </Card>
          <Card aria-labelledby="new-alert">
            <CardTitle id="new-alert">{t("createAlert")}</CardTitle>
            <AlertForm symbol={symbol} />
          </Card>
          <p className="text-xs text-slate-600 dark:text-slate-400">{t("watchOnlyNote")}</p>
        </aside>
      </div>
      <div className="grid items-start gap-5 lg:grid-cols-2">
        <NewsCard symbol={symbol} limit={6} />
        <StockDiscussion symbol={symbol} />
      </div>
    </div>
  );
}

function QuoteHeader({
  symbol,
  detail,
  detailError,
  onRetry,
}: {
  symbol: string;
  detail: StockDetail | undefined;
  detailError: unknown;
  onRetry: () => void;
}) {
  const t = useTranslations("stock");
  const tc = useTranslations("common");
  const locale = useLocale();
  const timeZone = useTimeZone();
  // Polls every 30 s; react-query pauses the interval while the tab is hidden.
  const quote = useQuery({
    queryKey: ["quote", symbol],
    queryFn: () => api<QuoteResponse>(`stocks/${seg(symbol)}/quote`),
    refetchInterval: QUOTE_REFRESH_MS,
    refetchIntervalInBackground: false,
  });
  const profile = detail?.profile;
  const q = quote.data;

  return (
    <Card aria-labelledby="stock-name">
      <div className="flex flex-wrap items-start gap-4">
        <Logo url={profile?.logo_url ?? null} name={profile?.name ?? symbol} />
        <div className="min-w-0 flex-1">
          <h1 id="stock-name" className="text-2xl font-semibold tracking-tight text-balance text-slate-900 sm:text-3xl dark:text-white">
            {profile?.name ?? symbol}
          </h1>
          <p className="mt-0.5 text-sm text-slate-600 dark:text-slate-400">
            <span className="tabular font-semibold text-brand-700 dark:text-brand-300">{symbol}</span>
            {profile?.exchange && <> · {profile.exchange}</>}
          </p>
        </div>
        <div className="w-full text-left sm:w-auto sm:text-right">
          {quote.isPending ? (
            <div className="space-y-2">
              <Skeleton className="h-8 w-36 sm:ml-auto" />
              <Skeleton className="h-4 w-28 sm:ml-auto" />
            </div>
          ) : quote.isError ? (
            <ErrorBox error={quote.error} onRetry={() => void quote.refetch()} />
          ) : q ? (
            <>
              <div className="flex items-center gap-2 sm:justify-end">
                <Price value={q.price} className="text-4xl font-semibold text-slate-900 sm:text-5xl dark:text-white" />
                <DelayedBadge />
              </div>
              <PriceChange change={q.change} pct={q.change_pct} className="mt-1 text-lg" />
              <p className="mt-1 text-xs text-slate-600 dark:text-slate-400">
                {tc("asOf", { time: formatDateTime(q.ts ?? q.as_of, locale, timeZone) })}
              </p>
              {/* Screen readers hear each refreshed price once. */}
              <p className="sr-only" aria-live="polite" aria-atomic="true">
                {t("priceUpdated", {
                  symbol,
                  price: formatPrice(q.price, locale),
                  change: `${formatChange(q.change, locale)} (${formatPercent(q.change_pct, locale)})`,
                })}
              </p>
            </>
          ) : null}
        </div>
      </div>
      {q && (
        <div className="mt-5 grid items-end gap-x-8 gap-y-4 border-t border-(--panel-line) pt-4 sm:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]">
          <DayRange quote={q} />
          <dl className="grid grid-cols-2 gap-4 sm:grid-cols-3">
            <Stat label={t("dayRange")}>{`${formatPrice(q.low, locale)} – ${formatPrice(q.high, locale)}`}</Stat>
            <Stat label={t("open")}>{formatPrice(q.open, locale)}</Stat>
            <Stat label={t("prevClose")}>{formatPrice(q.prev_close, locale)}</Stat>
          </dl>
        </div>
      )}
      <div className="mt-3 space-y-1">
        <StaleNote stale={q?.stale} />
        {detailError !== null && <ErrorBox error={detailError} onRetry={onRetry} />}
        <Disclaimer />
      </div>
    </Card>
  );
}

function Logo({ url, name }: { url: string | null; name: string }) {
  const t = useTranslations("stock");
  const [broken, setBroken] = useState(false);
  // Only hosts allowed by our CSP; anything else gets the placeholder.
  const allowed = url !== null && IMAGE_HOSTS.some((host) => url.startsWith(`${host}/`));
  if (!allowed || broken) {
    return (
      <div className="flex size-14 shrink-0 items-center justify-center cell text-slate-600 dark:text-slate-400" aria-hidden>
        <Building2 className="size-7" />
      </div>
    );
  }
  return (
    // eslint-disable-next-line @next/next/no-img-element
    <img
      src={url}
      alt={t("logoAlt", { name })}
      width={56}
      height={56}
      referrerPolicy="no-referrer"
      onError={() => setBroken(true)}
      className="size-14 shrink-0 rounded-xl bg-white object-contain p-1 ring-1 ring-slate-200 dark:ring-slate-700"
    />
  );
}

function ChartCard({ symbol }: { symbol: string }) {
  const t = useTranslations("stock");
  const [range, setRange] = useState<ChartRange>("1Y");
  const [indicators, setIndicators] = useState<Indicator[]>([]);
  const candles = useQuery({
    queryKey: ["candles", symbol, range],
    queryFn: () => api<CandlesResponse>(`stocks/${seg(symbol)}/candles`, { query: { range } }),
    placeholderData: keepPreviousData,
    staleTime: 30 * 60_000,
  });
  return (
    <Card aria-labelledby="chart-title">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
        <h2 id="chart-title" className="text-base font-semibold">
          {t("chartTitle")}
        </h2>
        <Segments label={t("range")} value={range} options={CHART_RANGES.map((r) => [r, r] as const)} onChange={setRange} />
      </div>
      {candles.isPending ? (
        <Skeleton className="h-72 w-full sm:h-96" />
      ) : candles.isError ? (
        <ErrorBox error={candles.error} onRetry={() => void candles.refetch()} />
      ) : candles.data.candles.length === 0 ? (
        <EmptyState title={t("noCandles")} />
      ) : (
        <div className={cx(candles.isFetching && "opacity-60 transition-opacity")}>
          <StockChart candles={candles.data.candles} symbol={symbol} range={range} indicators={indicators} />
        </div>
      )}
      <div className="mt-3">
        <IndicatorToggles active={indicators} onToggle={(indicator) => setIndicators((cur) => toggled(cur, indicator))} />
      </div>
      <div className="mt-2 space-y-1">
        <StaleNote stale={candles.data?.stale} />
        <Disclaimer />
      </div>
    </Card>
  );
}

function MetricsCard({ detail, loading }: { detail: StockDetail | undefined; loading: boolean }) {
  const t = useTranslations("stock");
  const locale = useLocale();
  const m = detail?.metrics;
  const rows: Array<[string, string]> = [
    [t("marketCap"), formatCompact(detail?.profile.market_cap, locale, "USD")],
    [t("pe"), formatNumber(m?.pe, locale)],
    [t("eps"), formatPrice(m?.eps, locale)],
    [t("dividendYield"), m?.dividend_yield != null ? formatPercent(m.dividend_yield, locale, { signed: false }) : "—"],
    [t("week52"), m ? `${formatPrice(m.week52_low, locale)} – ${formatPrice(m.week52_high, locale)}` : "—"],
    [t("beta"), formatNumber(m?.beta, locale)],
  ];
  return (
    <Card aria-labelledby="metrics-title">
      <CardTitle id="metrics-title">{t("metrics")}</CardTitle>
      {loading ? (
        <div className="grid grid-cols-2 gap-3">
          {rows.map(([label]) => (
            <Skeleton key={label} className="h-10" />
          ))}
        </div>
      ) : (
        <dl className="grid grid-cols-2 gap-x-4 gap-y-3 text-sm">
          {rows.map(([label, value]) => (
            <Stat key={label} label={label}>{value}</Stat>
          ))}
        </dl>
      )}
      <Disclaimer className="mt-3" />
    </Card>
  );
}

function ProfileCard({ detail, loading }: { detail: StockDetail | undefined; loading: boolean }) {
  const t = useTranslations("stock");
  const locale = useLocale();
  const p = detail?.profile;
  const website = p?.website && /^https?:\/\//i.test(p.website) ? p.website : null;
  return (
    <Card aria-labelledby="profile-title">
      <CardTitle id="profile-title">{t("profile")}</CardTitle>
      {loading ? (
        <div className="space-y-3">
          <Skeleton className="h-5 w-2/3" />
          <Skeleton className="h-5 w-1/2" />
          <Skeleton className="h-5 w-3/4" />
        </div>
      ) : p ? (
        <dl className="grid grid-cols-2 gap-x-4 gap-y-3 text-sm">
          <Stat plain label={t("industry")}>{p.industry ?? "—"}</Stat>
          <Stat plain label={t("country")}>{p.country ?? "—"}</Stat>
          <Stat plain label={t("exchange")}>{p.exchange ?? "—"}</Stat>
          <Stat plain label={t("ipo")}>{p.ipo_date ? formatDate(p.ipo_date, locale, "UTC") : "—"}</Stat>
          <div className="col-span-2">
            <dt className="text-xs text-slate-600 dark:text-slate-400">{t("website")}</dt>
            <dd>
              {website ? (
                <a
                  href={website}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-flex items-center gap-1 break-all font-medium text-brand-700 hover:underline dark:text-brand-100"
                >
                  {website.replace(/^https?:\/\//i, "").replace(/\/$/, "")}
                  <ExternalLink className="size-3.5 shrink-0" aria-hidden />
                </a>
              ) : (
                "—"
              )}
            </dd>
          </div>
        </dl>
      ) : null}
    </Card>
  );
}
