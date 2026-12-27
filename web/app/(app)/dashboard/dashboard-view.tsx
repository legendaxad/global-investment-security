"use client";

import { useQuery } from "@tanstack/react-query";
import { Bell, List, Search } from "lucide-react";
import Link from "next/link";
import { useTranslations } from "next-intl";

import { EarningsCalendarCard } from "@/components/earnings";
import { Disclaimer } from "@/components/market";
import { MarketOverview } from "@/components/market-overview";
import { MarketHeatmap, NewsCard, TopMovers } from "@/components/market-pulse";
import { MoversTicker } from "@/components/movers-ticker";
import { NotificationItem } from "@/components/notification-item";
import { PaperOverview } from "@/components/paper-overview";
import { QuoteList } from "@/components/quote-table";
import { Card, CardTitle, EmptyState, ErrorBox, LoadingRows, PageTitle, linkClass } from "@/components/ui";
import { api, seg } from "@/lib/api";
import { useMe, useTimeZone } from "@/lib/hooks";
import type { NotificationsPage, Watchlist, WatchlistDetail } from "@/lib/types";

export function DashboardView() {
  const t = useTranslations("dashboard");
  const { data: me } = useMe();
  const ts = useTranslations("search");
  return (
    <>
      <PageTitle
        action={
          <Link href="/search" className="field flex min-h-11 w-full items-center gap-2.5 px-3.5 text-sm text-slate-600 sm:w-72 dark:text-slate-400" aria-label={t("quickSearch")}>
            <Search className="size-4" aria-hidden />
            <span aria-hidden>{ts("placeholder")}</span>
          </Link>
        }
      >
        {me ? t("greeting", { name: me.display_name }) : t("title")}
      </PageTitle>
      <div className="stagger space-y-5">
        <MoversTicker />
        <MarketOverview />
        <div className="grid items-start gap-5 lg:grid-cols-3">
          <div className="min-w-0 space-y-5 lg:col-span-2">
            <MarketHeatmap />
            <DefaultWatchlist />
            <NewsCard limit={8} />
          </div>
          <div className="min-w-0 space-y-5">
            {me?.paper_trading && <PaperOverview />}
            <TopMovers />
            <LatestNotifications />
            <EarningsCalendarCard />
          </div>
        </div>
      </div>
    </>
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
    <Card aria-labelledby="wl-title">
      <CardTitle
        id="wl-title"
        action={
          <Link href="/watchlists" className={linkClass}>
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
          <Link href="/notifications" className={linkClass}>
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
        <ul className="divide-y divide-(--panel-line)">
          {q.data.items.map((n) => (
            <NotificationItem key={n.id} n={n} timeZone={timeZone} />
          ))}
        </ul>
      )}
    </Card>
  );
}
