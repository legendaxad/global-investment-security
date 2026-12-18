"use client";

import { useQueries } from "@tanstack/react-query";
import { Plus, X } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useLocale, useTranslations } from "next-intl";
import { useState } from "react";

import { CompareChart, compareColor, normalise } from "@/components/compare-chart";
import { Disclaimer, PriceChange } from "@/components/market";
import { Button, Card, EmptyState, ErrorBox, PageTitle, Skeleton, cx } from "@/components/ui";
import { api, seg } from "@/lib/api";
import { CHART_RANGES, type CandlesResponse, type ChartRange } from "@/lib/types";

export const MAX_COMPARE = 4;
const SYMBOL_RE = /^[A-Z0-9.-]{1,16}$/;

/** "aapl, msft,,AAPL" -> ["AAPL", "MSFT"]: valid, unique, at most MAX_COMPARE. */
export function parseSymbols(raw: string | null): string[] {
  const out: string[] = [];
  for (const part of (raw ?? "").split(",")) {
    const s = part.trim().toUpperCase();
    if (SYMBOL_RE.test(s) && !out.includes(s)) out.push(s);
  }
  return out.slice(0, MAX_COMPARE);
}

export function CompareView() {
  const t = useTranslations("compare");
  const locale = useLocale();
  const router = useRouter();
  const pathname = usePathname();
  const params = useSearchParams();
  const symbols = parseSymbols(params.get("symbols"));
  const range = (CHART_RANGES as readonly string[]).includes(params.get("range") ?? "") ? (params.get("range") as ChartRange) : "1Y";
  const [input, setInput] = useState("");
  const [inputError, setInputError] = useState<string | null>(null);

  const update = (next: string[], nextRange: ChartRange = range) => {
    const q = new URLSearchParams();
    if (next.length) q.set("symbols", next.join(","));
    q.set("range", nextRange);
    router.replace(`${pathname}?${q.toString()}`);
  };

  const add = () => {
    const s = input.trim().toUpperCase();
    if (!SYMBOL_RE.test(s)) return setInputError(t("invalid"));
    if (symbols.includes(s)) return setInputError(t("duplicate", { symbol: s }));
    if (symbols.length >= MAX_COMPARE) return setInputError(t("max", { max: MAX_COMPARE }));
    setInput("");
    setInputError(null);
    update([...symbols, s]);
  };

  const results = useQueries({
    queries: symbols.map((s) => ({
      queryKey: ["candles", s, range],
      queryFn: () => api<CandlesResponse>(`stocks/${seg(s)}/candles`, { query: { range } }),
      staleTime: 30 * 60_000,
    })),
  });

  const series = symbols.flatMap((s, i) => {
    const data = results[i]?.data;
    return data && data.candles.length > 1 ? [{ symbol: s, color: compareColor(i), points: normalise(data.candles) }] : [];
  });

  return (
    <>
      <PageTitle>{t("title")}</PageTitle>
      <p className="-mt-3 mb-5 text-sm text-slate-600 dark:text-slate-400">{t("intro", { max: MAX_COMPARE })}</p>
      <Card aria-labelledby="compare-title" className="space-y-4">
        <h2 id="compare-title" className="sr-only">
          {t("title")}
        </h2>
        <div className="flex flex-wrap items-start justify-between gap-3">
          <form
            className="flex flex-wrap items-start gap-2"
            onSubmit={(e) => {
              e.preventDefault();
              add();
            }}
          >
            <div>
              <label htmlFor="compare-symbol" className="sr-only">
                {t("addLabel")}
              </label>
              <input
                id="compare-symbol"
                value={input}
                onChange={(e) => setInput(e.target.value)}
                placeholder={t("placeholder")}
                maxLength={16}
                autoCapitalize="characters"
                aria-invalid={inputError ? true : undefined}
                aria-describedby={inputError ? "compare-symbol-error" : undefined}
                disabled={symbols.length >= MAX_COMPARE}
                className="h-10 w-36 rounded-lg border border-slate-300 bg-white px-3 text-sm uppercase dark:border-slate-700 dark:bg-slate-950"
              />
              {inputError && (
                <p id="compare-symbol-error" className="mt-1 text-xs text-red-700 dark:text-red-300">
                  {inputError}
                </p>
              )}
            </div>
            <Button type="submit" disabled={symbols.length >= MAX_COMPARE}>
              <Plus className="size-4" aria-hidden />
              {t("add")}
            </Button>
          </form>
          <div role="radiogroup" aria-label={t("range")} className="inline-flex rounded-lg border border-slate-200 p-0.5 dark:border-slate-700">
            {CHART_RANGES.map((r) => (
              <button
                key={r}
                type="button"
                role="radio"
                aria-checked={range === r}
                onClick={() => update(symbols, r)}
                className={cx(
                  "min-h-9 min-w-11 rounded-md px-2.5 text-sm font-medium",
                  range === r ? "bg-brand-600 text-white" : "text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800",
                )}
              >
                {r}
              </button>
            ))}
          </div>
        </div>

        {symbols.length > 0 && (
          <ul className="flex flex-wrap gap-2" data-testid="compare-legend">
            {symbols.map((s, i) => {
              const r = results[i];
              const pts = r?.data ? normalise(r.data.candles) : [];
              const last = pts[pts.length - 1];
              return (
                <li key={s} className="inline-flex items-center gap-2 rounded-full border border-slate-200 py-1 pr-1 pl-3 text-sm dark:border-slate-700">
                  <span aria-hidden className="size-2.5 rounded-full" style={{ backgroundColor: compareColor(i) }} />
                  <Link href={`/stocks/${seg(s)}`} className="font-semibold hover:underline">
                    {s}
                  </Link>
                  {r?.isPending ? (
                    <Skeleton className="h-4 w-12" />
                  ) : r?.isError ? (
                    <span className="text-xs text-red-700 dark:text-red-300">{t("failed")}</span>
                  ) : last ? (
                    <PriceChange pct={last.value} showAbsolute={false} className="text-xs" />
                  ) : null}
                  <button
                    type="button"
                    onClick={() => update(symbols.filter((x) => x !== s))}
                    className="rounded-full p-1 text-slate-500 hover:bg-slate-100 hover:text-slate-900 dark:hover:bg-slate-800 dark:hover:text-white"
                    aria-label={t("remove", { symbol: s })}
                  >
                    <X className="size-3.5" aria-hidden />
                  </button>
                </li>
              );
            })}
          </ul>
        )}

        {symbols.length === 0 ? (
          <EmptyState title={t("empty")}>
            <div className="mt-2 flex flex-wrap justify-center gap-2">
              {[["AAPL", "MSFT", "GOOGL"], ["SPY", "QQQ"], ["NVDA", "AMD"]].map((set) => (
                <button
                  key={set.join()}
                  type="button"
                  onClick={() => update(set)}
                  className="rounded-full border border-slate-300 px-3 py-1 text-sm font-medium text-slate-700 hover:bg-slate-100 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-800"
                >
                  {set.join(" vs ")}
                </button>
              ))}
            </div>
          </EmptyState>
        ) : results.some((r) => r.isPending) && series.length === 0 ? (
          <Skeleton className="h-72 w-full sm:h-96" />
        ) : series.length === 0 ? (
          results.find((r) => r.isError) ? <ErrorBox error={results.find((r) => r.isError)?.error} /> : <EmptyState title={t("noData")} />
        ) : (
          <CompareChart series={series} locale={locale} label={t("chartLabel", { symbols: symbols.join(", "), range })} />
        )}
        <p className="text-xs text-slate-500 dark:text-slate-400">{t("note")}</p>
        <Disclaimer />
      </Card>
    </>
  );
}
