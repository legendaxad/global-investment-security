"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useLocale, useTranslations } from "next-intl";

import { DayRange, DelayedBadge, Disclaimer, Price, PriceChange, StaleNote } from "@/components/market";
import { Card, CardTitle, ErrorBox, Skeleton } from "@/components/ui";
import { api, seg } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import { useTimeZone } from "@/lib/hooks";
import type { Overview, OverviewItem } from "@/lib/types";

/** The three index funds with their delayed prices. */
export function MarketOverview({ className }: { className?: string }) {
  const t = useTranslations("dashboard");
  const tc = useTranslations("common");
  const locale = useLocale();
  const timeZone = useTimeZone();
  const q = useQuery({ queryKey: ["market"], queryFn: () => api<Overview>("market/overview"), refetchInterval: 60_000 });
  return (
    <Card aria-labelledby="market-title" className={className}>
      <CardTitle id="market-title" action={<DelayedBadge />}>
        {t("market")}
      </CardTitle>
      {q.isPending ? (
        <div className="grid gap-3 sm:grid-cols-3">
          {[0, 1, 2].map((i) => (
            <Skeleton key={i} className="h-36" />
          ))}
        </div>
      ) : q.isError ? (
        <ErrorBox error={q.error} onRetry={() => void q.refetch()} />
      ) : (
        <>
          <ul className="stagger grid gap-3 sm:grid-cols-3" aria-live="polite">
            {q.data.items.map((item) => (
              <li key={item.symbol}>
                <IndexTile item={item} />
              </li>
            ))}
          </ul>
          <div className="mt-3 space-y-1">
            <p className="text-xs text-slate-600 dark:text-slate-400">{tc("asOf", { time: formatDateTime(q.data.as_of, locale, timeZone) })}</p>
            <StaleNote stale={q.data.stale} />
            <Disclaimer />
          </div>
        </>
      )}
    </Card>
  );
}

function IndexTile({ item }: { item: OverviewItem }) {
  const tc = useTranslations("common");
  return (
    <Link href={`/stocks/${seg(item.symbol)}`} className="cell block h-full p-4" data-testid={`overview-${item.symbol}`}>
      <p className="text-sm text-slate-600 dark:text-slate-400">{item.label}</p>
      {item.quote ? (
        <>
          <Price value={item.quote.price} className="mt-1 block text-3xl font-semibold text-slate-900 dark:text-white" />
          <PriceChange change={item.quote.change} pct={item.quote.change_pct} className="mt-0.5 text-sm" />
          <DayRange quote={item.quote} className="mt-4" />
        </>
      ) : (
        <p className="mt-1 text-slate-600 dark:text-slate-400">{tc("noPrice")}</p>
      )}
    </Link>
  );
}
