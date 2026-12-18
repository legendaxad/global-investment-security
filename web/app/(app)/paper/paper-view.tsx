"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { FlaskConical, ListOrdered, Trophy } from "lucide-react";
import Link from "next/link";
import { useLocale, useTranslations } from "next-intl";
import { useState } from "react";

import { OrdersTable, PnL, paperPortfolioKey } from "@/components/paper";
import { PaperInsights } from "@/components/paper-insights";
import { SimulationBanner } from "@/components/simulation-banner";
import { Button, Card, CardTitle, EmptyState, ErrorBox, LoadingRows, Notice, PageTitle } from "@/components/ui";
import { ApiError, api } from "@/lib/api";
import { formatDateTime, formatPercent, formatPrice } from "@/lib/format";
import { useTimeZone } from "@/lib/hooks";
import type { PaperPortfolio } from "@/lib/types";

const REFRESH_MS = 30_000;

export function PaperView() {
  const t = useTranslations("paper");
  const tErr = useTranslations("errors");
  const timeZone = useTimeZone();
  const locale = useLocale();
  const portfolio = useQuery({
    queryKey: paperPortfolioKey,
    queryFn: () => api<PaperPortfolio>("paper/portfolio"),
    refetchInterval: REFRESH_MS,
  });

  const title = (
    <PageTitle
      action={
        <span className="flex flex-wrap gap-4">
          <Link href="/paper/leaderboard" className="inline-flex items-center gap-1.5 text-sm font-medium text-brand-700 hover:underline dark:text-brand-100">
            <Trophy className="size-4" aria-hidden />
            {t("leaderboard")}
          </Link>
          <Link href="/paper/orders" className="inline-flex items-center gap-1.5 text-sm font-medium text-brand-700 hover:underline dark:text-brand-100">
            <ListOrdered className="size-4" aria-hidden />
            {t("allOrders")}
          </Link>
        </span>
      }
    >
      {t("title")}
    </PageTitle>
  );

  if (portfolio.error instanceof ApiError && portfolio.error.code === "paper_disabled") {
    return <EmptyState icon={<FlaskConical className="size-8" />} title={tErr("paper_disabled")} />;
  }

  const p = portfolio.data;
  return (
    <div className="space-y-5">
      {title}
      <SimulationBanner />
      <p className="text-sm text-slate-600 dark:text-slate-400">{t("subtitle")}</p>
      {portfolio.isPending && <LoadingRows rows={4} />}
      {portfolio.isError && <ErrorBox error={portfolio.error} onRetry={() => void portfolio.refetch()} />}
      {p && (
        <>
          <p className="text-sm text-slate-600 dark:text-slate-400" data-testid="paper-market">
            {p.market.is_open
              ? t("marketOpen", { time: formatDateTime(p.market.closes_at, locale, timeZone) })
              : t("marketClosed", { time: formatDateTime(p.market.next_open, locale, timeZone) })}
          </p>
          <dl className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <Stat label={t("equity")} testId="paper-equity">
              {formatPrice(p.equity, locale)}
            </Stat>
            <Stat label={t("cash")} testId="paper-cash">
              {formatPrice(p.cash, locale)}
            </Stat>
            <Stat label={t("available")}>{formatPrice(p.available_cash, locale)}</Stat>
            <Stat label={t("totalPnl")}>
              <PnL value={p.total_pnl} pct={p.total_pnl_pct} />
            </Stat>
            <Stat label={t("reserved")}>{formatPrice(p.reserved_cash, locale)}</Stat>
            <Stat label={t("positionsValue")}>{formatPrice(p.positions_value, locale)}</Stat>
            <Stat label={t("realizedPnl")}>
              <PnL value={p.realized_pnl} />
            </Stat>
            <Stat label={t("unrealizedPnl")}>
              <PnL value={p.unrealized_pnl} />
            </Stat>
          </dl>
          <PaperInsights portfolio={p} />

          <Card aria-labelledby="paper-positions">
            <CardTitle id="paper-positions">{t("positions")}</CardTitle>
            {p.positions.length === 0 ? (
              <p className="text-sm text-slate-600 dark:text-slate-400">{t("noPositions")}</p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-sm" data-testid="paper-positions">
                  <thead>
                    <tr className="text-left text-xs text-slate-500 dark:text-slate-400">
                      <th className="pb-2 pr-3 font-medium">{t("qty")}</th>
                      <th className="pb-2 pr-3 font-medium">{t("avgCost")}</th>
                      <th className="pb-2 pr-3 font-medium">{t("lastPrice")}</th>
                      <th className="pb-2 pr-3 font-medium">{t("marketValue")}</th>
                      <th className="pb-2 pr-3 font-medium">{t("unrealizedPnl")}</th>
                      <th className="pb-2 font-medium">{t("realizedPnl")}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {p.positions.map((pos) => (
                      <tr key={pos.symbol} data-testid={`paper-position-${pos.symbol}`} className="border-t border-slate-100 dark:border-slate-800">
                        <td className="py-2 pr-3">
                          <Link href={`/stocks/${encodeURIComponent(pos.symbol)}`} className="font-medium text-brand-700 hover:underline dark:text-brand-100">
                            {pos.symbol}
                          </Link>{" "}
                          <span className="tabular-nums">× {pos.qty}</span>
                          <span className="block max-w-48 truncate text-xs text-slate-500 dark:text-slate-400">{pos.name}</span>
                        </td>
                        <td className="py-2 pr-3 tabular-nums">{formatPrice(pos.avg_cost, locale)}</td>
                        <td className="py-2 pr-3 tabular-nums">
                          {formatPrice(pos.price, locale)}
                          {pos.price_stale && <span className="block text-xs text-amber-700 dark:text-amber-300">{t("priceStale")}</span>}
                        </td>
                        <td className="py-2 pr-3 tabular-nums">{formatPrice(pos.market_value, locale)}</td>
                        <td className="py-2 pr-3">
                          <PnL value={pos.unrealized_pnl} />
                          {pos.unrealized_pnl_pct !== null && (
                            <span className="block text-xs text-slate-500 dark:text-slate-400">{formatPercent(pos.unrealized_pnl_pct, locale)}</span>
                          )}
                        </td>
                        <td className="py-2">
                          <PnL value={pos.realized_pnl} />
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Card>

          <Card aria-labelledby="paper-pending">
            <CardTitle id="paper-pending">{t("pendingOrders")}</CardTitle>
            {p.pending_orders.length === 0 ? (
              <p className="text-sm text-slate-600 dark:text-slate-400">{t("noPending")}</p>
            ) : (
              <OrdersTable orders={p.pending_orders} timeZone={timeZone} withCancel />
            )}
          </Card>

          <ResetCard portfolio={p} />
        </>
      )}
    </div>
  );
}

function Stat({ label, children, testId }: { label: string; children: React.ReactNode; testId?: string }) {
  return (
    <div className="rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
      <dt className="text-xs text-slate-500 dark:text-slate-400">{label}</dt>
      <dd className="mt-1 text-lg font-semibold tabular-nums text-slate-900 dark:text-white" data-testid={testId}>
        {children}
      </dd>
    </div>
  );
}

function ResetCard({ portfolio }: { portfolio: PaperPortfolio }) {
  const t = useTranslations("paper");
  const locale = useLocale();
  const queryClient = useQueryClient();
  const [confirming, setConfirming] = useState(false);
  const reset = useMutation({
    mutationFn: () => api<PaperPortfolio>("paper/portfolio/reset", { method: "POST", body: { confirm: true } }),
    onSuccess: (fresh) => {
      setConfirming(false);
      queryClient.setQueryData(paperPortfolioKey, fresh);
      void queryClient.invalidateQueries({ queryKey: ["paper"] });
    },
  });
  return (
    <Card aria-labelledby="paper-reset">
      <CardTitle id="paper-reset">{t("reset")}</CardTitle>
      <p className="text-sm text-slate-600 dark:text-slate-400">
        {t("resetText", { cash: formatPrice(portfolio.rules.starting_cash, locale), count: portfolio.resets_left })}
      </p>
      <div className="mt-3 flex flex-wrap gap-2">
        {!confirming ? (
          <Button variant="danger" disabled={portfolio.resets_left < 1} onClick={() => setConfirming(true)}>
            {t("reset")}
          </Button>
        ) : (
          <>
            <Button variant="danger" loading={reset.isPending} onClick={() => reset.mutate()}>
              {reset.isPending ? t("resetting") : t("resetConfirm")}
            </Button>
            <Button variant="secondary" onClick={() => setConfirming(false)}>
              {t("back")}
            </Button>
          </>
        )}
      </div>
      <div className="mt-3 space-y-2">
        {reset.isError && <ErrorBox error={reset.error} />}
        {reset.isSuccess && <Notice kind="success">{t("resetDone")}</Notice>}
      </div>
    </Card>
  );
}
