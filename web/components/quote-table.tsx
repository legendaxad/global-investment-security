"use client";

import Link from "next/link";
import { useTranslations } from "next-intl";
import type { ReactNode } from "react";

import type { Quote } from "@/lib/types";

import { DayRange, Price, PriceChange } from "./market";

export interface QuoteRow {
  symbol: string;
  name: string;
  quote: Quote | null;
  actions?: ReactNode;
}

/** A compact, phone-friendly list of symbols with price and daily change. */
export function QuoteList({ rows, caption }: { rows: QuoteRow[]; caption: string }) {
  const t = useTranslations("common");
  return (
    <ul aria-label={caption} className="divide-y divide-(--panel-line)">
      {rows.map((row) => (
        <li key={row.symbol} className="row-link flex items-center gap-3 px-2 py-2.5">
          <Link href={`/stocks/${encodeURIComponent(row.symbol)}`} className="group min-w-0 flex-1">
            <span className="block font-semibold text-slate-900 group-hover:text-brand-700 dark:text-white dark:group-hover:text-brand-100">
              {row.symbol}
            </span>
            <span className="block truncate text-xs text-slate-600 dark:text-slate-400">{row.name}</span>
          </Link>
          {row.quote && <DayRange quote={row.quote} className="hidden w-40 shrink-0 md:block lg:w-48" />}
          <div className="min-w-24 text-right">
            {row.quote ? (
              <>
                <Price value={row.quote.price} className="block font-semibold" />
                <PriceChange pct={row.quote.change_pct} showAbsolute={false} className="text-xs" />
              </>
            ) : (
              <span className="text-sm text-slate-600 dark:text-slate-400">{t("noPrice")}</span>
            )}
          </div>
          {row.actions && <div className="flex shrink-0 items-center gap-1">{row.actions}</div>}
        </li>
      ))}
    </ul>
  );
}
