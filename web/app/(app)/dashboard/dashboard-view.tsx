"use client";

import { useQuery } from "@tanstack/react-query";
import { Bell, List } from "lucide-react";
import Link from "next/link";
import { useLocale, useTranslations } from "next-intl";

import { DelayedBadge, Disclaimer, Price, PriceChange, StaleNote } from "@/components/market";
import { EarningsCalendarCard } from "@/components/earnings";
import { MarketHeatmap, NewsCard, TopMovers } from "@/components/market-pulse";
import { NotificationItem } from "@/components/notification-item";
import { QuoteList } from "@/components/quote-table";
import { Card, CardTitle, EmptyState, ErrorBox, LoadingRows, PageTitle, Skeleton } from "@/components/ui";
import { api, seg } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import { useMe, useTimeZone } from "@/lib/hooks";
import type { NotificationsPage, Overview, Watchlist, WatchlistDetail } from "@/lib/types";

export function DashboardView() {
  const t = useTranslations("dashboard");
  const { data: me } = useMe();
  return (
    <>
      <PageTitle>{me ? t("greeting", { name: me.display_name }) : t("title")}</PageTitle>
      <div className="grid gap-5 lg:grid-cols-3">
        <MarketOverview />
        <MarketHeatmap className="lg:col-span-2" />
        <TopMovers />
        <DefaultWatchlist />
        <LatestNotifications />
        <NewsCard className="lg:col-span-2" limit={8} />
        <EarningsCalendarCard />
      </div>
    </>
  );
}

function MarketOverview() {
  const t = useTranslations("dashboard");
  const tc = useTranslations("common");
  const locale = useLocale();
  const timeZone = useTimeZone();
  const q = useQuery({ queryKey: ["market"], queryFn: () => api<Overview>("market/overview"), refetchInterval: 60_000 });
  return (
    <Card aria-labelledby="market-title" className="lg:col-span-3">
      <CardTitle id="market-title" action={<DelayedBadge />}>
        {t("market")}
      </CardTitle>
      {q.isPending ? (
        <div className="grid gap-3 sm:grid-cols-3">
          {[0, 1, 2].map((i) => (
            <Skeleton key={i} className="h-24" />
          ))}
        </div>
      ) : q.isError ? (
        <ErrorBox error={q.error} onRetry={() => void q.refetch()} />
      ) : (
        <>
          <ul className="grid gap-3 sm:grid-cols-3" aria-live="polite">
            {q.data.items.map((item) => (
              <li key={item.symbol}>
                <Link
                  href={`/stocks/${seg(item.symbol)}`}
                  className="block rounded-lg border border-slate-200 p-4 hover:border-brand-500 dark:border-slate-800"
                  data-testid={`overview-${item.symbol}`}
                >
                  <p className="text-sm text-slate-600 dark:text-slate-400">{item.label}</p>
                  {item.quote ? (
                    <>
                      <Price value={item.quote.price} className="mt-1 block text-2xl font-semibold" />
                      <PriceChange change={item.quote.change} pct={item.quote.change_pct} className="text-sm" />
                    </>
                  ) : (
                    <p className="mt-1 text-slate-500">{tc("noPrice")}</p>
                  )}
                </Link>
              </li>
            ))}
          </ul>
          <div className="mt-3 space-y-1">
            <p className="text-xs text-slate-500 dark:text-slate-400">{tc("asOf", { time: formatDateTime(q.data.as_of, locale, timeZone) })}</p>
            <StaleNote stale={q.data.stale} />
            <Disclaimer />
          </div>
        </>
      )}
    </Card>
  );
}

function DefaultWatchlist() {
  const t = useTranslations("dashboard");
  const lists = useQuery({ queryKey: ["watchlists"], queryFn: () => api<{ items: Watchlist[] }>("watchlists") });
  const first = lists.data?.items[0];
  const detail = useQuery({
    queryKey: ["watchlist", first?.id],
    queryFn: () => api<WatchlistDetail>(`watchlists/${seg(first!.id)}`),
    enabled: Boolean(first),
    refetchInterval: 60_000,
  });
  return (
    <Card aria-labelledby="wl-title" className="lg:col-span-2">
      <CardTitle
        id="wl-title"
        action={
          <Link href="/watchlists" className="text-sm font-medium text-brand-700 hover:underline dark:text-brand-100">
            {t("viewAll")}
          </Link>
        }
      >
        {first ? first.name : t("watchlist")}
      </CardTitle>
      {lists.isPending || (first && detail.isPending) ? (
        <LoadingRows rows={4} />
      ) : lists.isError ? (
        <ErrorBox error={lists.error} onRetry={() => void lists.refetch()} />
      ) : !first ? (
        <EmptyState icon={<List className="size-6" />} title={t("noWatchlist")}>
          <Link href="/search" className="text-brand-700 underline dark:text-brand-100">
            {t("noWatchlistAction")}
          </Link>
        </EmptyState>
      ) : detail.isError ? (
        <ErrorBox error={detail.error} onRetry={() => void detail.refetch()} />
      ) : detail.data && detail.data.items.length === 0 ? (
        <EmptyState icon={<List className="size-6" />} title={t("emptyWatchlist")}>
          <Link href="/search" className="text-brand-700 underline dark:text-brand-100">
            {t("noWatchlistAction")}
          </Link>
        </EmptyState>
      ) : (
        <>
          <QuoteList caption={first.name} rows={(detail.data?.items ?? []).map((i) => ({ symbol: i.symbol, name: i.name, quote: i.quote }))} />
          <Disclaimer className="mt-2" />
        </>
      )}
    </Card>
  );
}

function LatestNotifications() {
  const t = useTranslations("dashboard");
  const timeZone = useTimeZone();
  const q = useQuery({
    queryKey: ["notifications", "latest"],
    queryFn: () => api<NotificationsPage>("notifications", { query: { limit: 5 } }),
    refetchInterval: 60_000,
  });
  return (
    <Card aria-labelledby="notif-title">
      <CardTitle
        id="notif-title"
        action={
          <Link href="/notifications" className="text-sm font-medium text-brand-700 hover:underline dark:text-brand-100">
            {t("viewAll")}
          </Link>
        }
      >
        {t("latestNotifications")}
      </CardTitle>
      {q.isPending ? (
        <LoadingRows rows={3} />
      ) : q.isError ? (
        <ErrorBox error={q.error} onRetry={() => void q.refetch()} />
      ) : q.data.items.length === 0 ? (
        <EmptyState icon={<Bell className="size-6" />} title={t("noNotifications")} />
      ) : (
        <ul className="divide-y divide-slate-200 dark:divide-slate-800">
          {q.data.items.map((n) => (
            <NotificationItem key={n.id} n={n} timeZone={timeZone} />
          ))}
        </ul>
      )}
    </Card>
  );
}
