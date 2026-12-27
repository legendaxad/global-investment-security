"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useLocale, useTranslations } from "next-intl";

import { PriceChange } from "@/components/market";
import { PnL, paperPortfolioKey } from "@/components/paper";
import { SimulationBanner } from "@/components/simulation-banner";
import { Card, CardTitle, ErrorBox, Skeleton, Stat, linkClass } from "@/components/ui";
import { api, seg } from "@/lib/api";
import { formatPrice } from "@/lib/format";
import type { PaperPortfolio } from "@/lib/types";

const SHOWN = 4;

/** The paper portfolio in short, for the dashboard. Always marked as virtual money. */
export function PaperOverview() {
  const t = useTranslations("paper");
  const td = useTranslations("dashboard");
  const locale = useLocale();
  const q = useQuery({ queryKey: paperPortfolioKey, queryFn: () => api<PaperPortfolio>("paper/portfolio"), refetchInterval: 60_000 });
  const p = q.data;
  return (
    <Card aria-labelledby="paper-overview">
      <CardTitle
        id="paper-overview"
        action={
          <Link href="/paper" className={linkClass}>
            {td("openPaper")}
          </Link>
        }
      >
        {t("title")}
      </CardTitle>
      {q.isPending ? (
        <div className="space-y-3">
          <Skeleton className="h-12 w-3/4" />
          <Skeleton className="h-16" />
        </div>
      ) : q.isError ? (
        <ErrorBox error={q.error} onRetry={() => void q.refetch()} />
      ) : p ? (
        <>
          <p className="text-sm text-slate-600 dark:text-slate-400">{t("equity")}</p>
          <p className="tabular text-3xl font-semibold text-slate-900 dark:text-white">{formatPrice(p.equity, locale)}</p>
          <PnL value={p.total_pnl} pct={p.total_pnl_pct} className="text-sm" />
          <dl className="mt-4 grid grid-cols-2 gap-4 border-t border-(--panel-line) pt-4">
            <Stat label={t("available")}>{formatPrice(p.available_cash, locale)}</Stat>
            <Stat label={t("positionsValue")}>{formatPrice(p.positions_value, locale)}</Stat>
          </dl>
          {p.positions.length > 0 && (
            <ul className="mt-4 divide-y divide-(--panel-line) border-t border-(--panel-line)">
              {[...p.positions]
                .sort((a, b) => b.market_value - a.market_value)
                .slice(0, SHOWN)
                .map((pos) => (
                  <li key={pos.symbol}>
                    <Link href={`/stocks/${seg(pos.symbol)}`} className="row-link flex items-center justify-between gap-3 px-1 py-2 text-sm">
                      <span className="font-semibold">{pos.symbol}</span>
                      <PriceChange pct={pos.unrealized_pnl_pct} showAbsolute={false} className="text-xs" />
                    </Link>
                  </li>
                ))}
            </ul>
          )}
          <SimulationBanner compact className="mt-4" />
        </>
      ) : null}
    </Card>
  );
}
