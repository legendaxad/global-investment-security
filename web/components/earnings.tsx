"use client";

import { useQuery } from "@tanstack/react-query";
import { CalendarClock } from "lucide-react";
import Link from "next/link";
import { useLocale, useTranslations } from "next-intl";

import { Card, CardTitle, EmptyState, ErrorBox, LoadingRows, Skeleton } from "@/components/ui";
import { api, seg } from "@/lib/api";
import { hourText } from "@/lib/earnings-text";
import { formatCompact, formatDate, formatPrice } from "@/lib/format";
import type { EarningsEvent, SymbolEarnings, UpcomingEarnings } from "@/lib/types";

/** Earnings dates are calendar days: show them as such, whatever the user's time zone. */
const day = (iso: string, locale: string) => formatDate(`${iso}T12:00:00Z`, locale, "UTC");

/** Whole days from today (UTC) to `iso`: 0 today, 1 tomorrow. */
export function daysUntil(iso: string, now: Date = new Date()): number {
  const today = Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate());
  return Math.round((Date.parse(`${iso}T00:00:00Z`) - today) / 86_400_000);
}

export function EarningsCalendarCard({ className }: { className?: string }) {
  const t = useTranslations("earnings");
  const locale = useLocale();
  const q = useQuery({ queryKey: ["earnings", "upcoming"], queryFn: () => api<UpcomingEarnings>("earnings/upcoming"), staleTime: 30 * 60_000 });
  return (
    <Card aria-labelledby="earnings-title" className={className}>
      <CardTitle id="earnings-title">{t("upcoming")}</CardTitle>
      <p className="-mt-2 mb-3 text-sm text-slate-600 dark:text-slate-400">{t("upcomingHint")}</p>
      {q.isPending ? (
        <LoadingRows rows={3} />
      ) : q.isError ? (
        <ErrorBox error={q.error} onRetry={() => void q.refetch()} />
      ) : q.data.items.length === 0 ? (
        <EmptyState icon={<CalendarClock className="size-6" />} title={t("none")} />
      ) : (
        <ul className="divide-y divide-slate-100 dark:divide-slate-800" data-testid="earnings-list">
          {q.data.items.map((e) => {
            const days = daysUntil(e.date);
            return (
              <li key={`${e.symbol}-${e.date}`}>
                <Link href={`/stocks/${seg(e.symbol)}`} className="flex items-center gap-3 rounded-md px-1 py-2 hover:bg-slate-50 dark:hover:bg-slate-800/60">
                  <span className="flex w-12 shrink-0 flex-col items-center rounded-md bg-brand-50 py-1 text-brand-700 dark:bg-brand-700/40 dark:text-brand-100">
                    <span className="text-[10px] font-semibold uppercase">{new Intl.DateTimeFormat(locale, { month: "short", timeZone: "UTC" }).format(new Date(`${e.date}T12:00:00Z`))}</span>
                    <span className="text-lg leading-none font-bold">{Number(e.date.slice(8, 10))}</span>
                  </span>
                  <span className="min-w-0 flex-1">
                    <span className="block font-semibold text-slate-900 dark:text-slate-100">{e.symbol}</span>
                    <span className="block truncate text-xs text-slate-500 dark:text-slate-400">{e.name}</span>
                  </span>
                  <span className="text-right text-xs text-slate-600 dark:text-slate-300">
                    <span className="block font-medium">{days <= 0 ? t("today") : days === 1 ? t("tomorrow") : t("inDays", { count: days })}</span>
                    <span className="block text-slate-500 dark:text-slate-400">{hourText(e.hour, (k) => t(k as never))}</span>
                  </span>
                </Link>
              </li>
            );
          })}
        </ul>
      )}
      <p className="mt-3 text-xs text-slate-500 dark:text-slate-400">{t("reminderNote")}</p>
    </Card>
  );
}

/** "Next earnings" and the last results, for the stock page. */
export function StockEarnings({ symbol }: { symbol: string }) {
  const t = useTranslations("earnings");
  const locale = useLocale();
  const q = useQuery({ queryKey: ["earnings", symbol], queryFn: () => api<SymbolEarnings>(`stocks/${seg(symbol)}/earnings`), staleTime: 60 * 60_000 });
  return (
    <Card aria-labelledby="stock-earnings-title">
      <CardTitle id="stock-earnings-title">{t("title")}</CardTitle>
      {q.isPending ? (
        <Skeleton className="h-24 w-full" />
      ) : q.isError ? (
        <ErrorBox error={q.error} onRetry={() => void q.refetch()} />
      ) : (
        <div className="space-y-4">
          <div className="flex items-center gap-3 rounded-lg bg-slate-50 p-3 dark:bg-slate-800/60" data-testid="next-earnings">
            <CalendarClock className="size-5 text-brand-600" aria-hidden />
            {q.data.next ? (
              <p className="text-sm">
                <span className="font-medium">{t("next")}: </span>
                {day(q.data.next.date, locale)} · {hourText(q.data.next.hour, (k) => t(k as never))}
                {q.data.next.eps_estimate != null && (
                  <span className="text-slate-600 dark:text-slate-400"> · {t("epsEstimate")} {formatPrice(q.data.next.eps_estimate, locale)}</span>
                )}
              </p>
            ) : (
              <p className="text-sm text-slate-600 dark:text-slate-400">{t("noNext")}</p>
            )}
          </div>
          {q.data.recent.length > 0 && (
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <caption className="sr-only">{t("recent")}</caption>
                <thead>
                  <tr className="text-left text-xs text-slate-500 dark:text-slate-400">
                    <th scope="col" className="py-1 pr-3 font-medium">{t("quarter")}</th>
                    <th scope="col" className="py-1 pr-3 text-right font-medium">{t("eps")}</th>
                    <th scope="col" className="py-1 pr-3 text-right font-medium">{t("revenue")}</th>
                    <th scope="col" className="py-1 text-right font-medium">{t("result")}</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                  {q.data.recent.map((e) => (
                    <RecentRow key={e.date} e={e} />
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}
    </Card>
  );
}

function RecentRow({ e }: { e: EarningsEvent }) {
  const t = useTranslations("earnings");
  const locale = useLocale();
  const beat = e.eps_actual != null && e.eps_estimate != null ? e.eps_actual - e.eps_estimate : null;
  return (
    <tr>
      <td className="py-2 pr-3">
        {e.quarter && e.year ? `Q${e.quarter} ${e.year}` : "—"}
        <span className="block text-xs text-slate-500 dark:text-slate-400">{day(e.date, locale)}</span>
      </td>
      <td className="tabular py-2 pr-3 text-right">
        {formatPrice(e.eps_actual, locale)}
        <span className="block text-xs text-slate-500 dark:text-slate-400">{t("est")} {formatPrice(e.eps_estimate, locale)}</span>
      </td>
      <td className="tabular py-2 pr-3 text-right">
        {formatCompact(e.revenue_actual, locale, "USD")}
        <span className="block text-xs text-slate-500 dark:text-slate-400">{t("est")} {formatCompact(e.revenue_estimate, locale, "USD")}</span>
      </td>
      <td className="py-2 text-right text-xs font-medium">
        {beat == null ? "—" : beat > 0 ? <span className="text-up dark:text-up-dark">{t("beat")}</span> : beat < 0 ? <span className="text-down dark:text-down-dark">{t("miss")}</span> : t("inline")}
      </td>
    </tr>
  );
}
