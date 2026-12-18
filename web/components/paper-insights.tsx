"use client";

import Link from "next/link";
import { useLocale, useTranslations } from "next-intl";

import { PriceChange } from "@/components/market";
import { Card, CardTitle } from "@/components/ui";
import { seg } from "@/lib/api";
import { formatPercent, formatPrice } from "@/lib/format";
import type { PaperPortfolio, PaperPosition } from "@/lib/types";

const COLORS = ["#2563eb", "#f59e0b", "#10b981", "#db2777", "#8b5cf6", "#0ea5e9", "#ef4444", "#84cc16"];
const CASH_COLOR = "#94a3b8";
const MAX_SLICES = 6;

export interface Slice {
  key: string;
  label: string | null; // null: cash / other, translated by the caller
  kind: "industry" | "other" | "cash";
  value: number;
  pct: number;
  color: string;
}

export interface Insights {
  slices: Slice[];
  best: PaperPosition | null;
  worst: PaperPosition | null;
  largest: { position: PaperPosition; pct: number } | null;
  cashPct: number;
}

/** Allocation by industry (plus cash) as % of equity, best/worst position and the largest one. */
export function computeInsights(p: PaperPortfolio): Insights {
  const equity = p.equity > 0 ? p.equity : 1;
  const byIndustry = new Map<string, number>();
  for (const pos of p.positions) {
    const key = pos.industry?.trim() || "";
    byIndustry.set(key, (byIndustry.get(key) ?? 0) + Math.max(0, pos.market_value));
  }
  const named = [...byIndustry.entries()].filter(([k]) => k).sort((a, b) => b[1] - a[1]);
  const top = named.slice(0, MAX_SLICES - 1);
  const otherValue = named.slice(MAX_SLICES - 1).reduce((a, [, v]) => a + v, 0) + (byIndustry.get("") ?? 0);
  const slices: Slice[] = top.map(([k, v], i) => ({ key: k, label: k, kind: "industry", value: v, pct: (v / equity) * 100, color: COLORS[i % COLORS.length] ?? "#2563eb" }));
  if (otherValue > 0) slices.push({ key: "__other", label: null, kind: "other", value: otherValue, pct: (otherValue / equity) * 100, color: COLORS[top.length % COLORS.length] ?? "#64748b" });
  const cash = Math.max(0, p.cash);
  slices.push({ key: "__cash", label: null, kind: "cash", value: cash, pct: (cash / equity) * 100, color: CASH_COLOR });

  const ranked = p.positions.filter((x) => x.unrealized_pnl_pct != null).sort((a, b) => (b.unrealized_pnl_pct ?? 0) - (a.unrealized_pnl_pct ?? 0));
  const biggest = [...p.positions].sort((a, b) => b.market_value - a.market_value)[0];
  return {
    slices,
    best: ranked[0] ?? null,
    worst: ranked.length > 1 ? (ranked[ranked.length - 1] ?? null) : null,
    largest: biggest ? { position: biggest, pct: (biggest.market_value / equity) * 100 } : null,
    cashPct: (cash / equity) * 100,
  };
}

function Donut({ slices, label }: { slices: Slice[]; label: string }) {
  const r = 15.9155; // circumference 100
  const total = slices.reduce((a, s) => a + s.value, 0) || 1;
  // Each arc starts where the previous one ended, from 12 o'clock.
  const arcs = slices.map((s, i) => {
    const before = slices.slice(0, i).reduce((a, x) => a + (x.value / total) * 100, 0);
    return { s, len: (s.value / total) * 100, offset: 25 - before };
  });
  return (
    <svg viewBox="0 0 42 42" className="size-40 shrink-0" role="img" aria-label={label}>
      <circle cx="21" cy="21" r={r} fill="none" stroke="currentColor" strokeWidth="6" className="text-slate-100 dark:text-slate-800" />
      {arcs.map(({ s, len, offset }) => (
        <circle
          key={s.key}
          cx="21"
          cy="21"
          r={r}
          fill="none"
          stroke={s.color}
          strokeWidth="6"
          strokeDasharray={`${Math.max(0, len - 0.4)} ${100 - Math.max(0, len - 0.4)}`}
          strokeDashoffset={offset}
        />
      ))}
    </svg>
  );
}

export function PaperInsights({ portfolio }: { portfolio: PaperPortfolio }) {
  const t = useTranslations("paperInsights");
  const locale = useLocale();
  if (portfolio.positions.length === 0) return null;
  const ins = computeInsights(portfolio);
  const name = (s: Slice) => (s.kind === "cash" ? t("cash") : s.kind === "other" ? t("other") : s.label);
  return (
    <Card aria-labelledby="paper-insights">
      <CardTitle id="paper-insights">{t("title")}</CardTitle>
      <div className="grid gap-6 md:grid-cols-2">
        <div className="flex flex-wrap items-center gap-5">
          <Donut slices={ins.slices} label={t("allocationLabel")} />
          <ul className="min-w-0 flex-1 space-y-1.5 text-sm" data-testid="allocation">
            {ins.slices.map((s) => (
              <li key={s.key} className="flex items-center gap-2">
                <span aria-hidden className="size-2.5 shrink-0 rounded-full" style={{ backgroundColor: s.color }} />
                <span className="min-w-0 flex-1 truncate">{name(s)}</span>
                <span className="tabular text-slate-600 dark:text-slate-300">{formatPercent(s.pct, locale, { signed: false, digits: 1 })}</span>
              </li>
            ))}
          </ul>
        </div>
        <dl className="grid gap-3 text-sm sm:grid-cols-2">
          {ins.best && <PositionStat label={t("best")} pos={ins.best} />}
          {ins.worst && <PositionStat label={t("worst")} pos={ins.worst} />}
          {ins.largest && (
            <div className="rounded-lg border border-slate-200 p-3 dark:border-slate-800">
              <dt className="text-xs text-slate-500 dark:text-slate-400">{t("largest")}</dt>
              <dd className="mt-1">
                <Link href={`/stocks/${seg(ins.largest.position.symbol)}`} className="font-semibold hover:underline">
                  {ins.largest.position.symbol}
                </Link>{" "}
                <span className="text-slate-600 dark:text-slate-300">{t("ofPortfolio", { pct: formatPercent(ins.largest.pct, locale, { signed: false, digits: 1 }) })}</span>
                {ins.largest.pct > 25 && <p className="mt-1 text-xs text-amber-700 dark:text-amber-300">{t("concentrated")}</p>}
              </dd>
            </div>
          )}
          <div className="rounded-lg border border-slate-200 p-3 dark:border-slate-800">
            <dt className="text-xs text-slate-500 dark:text-slate-400">{t("cashShare")}</dt>
            <dd className="tabular mt-1 font-semibold">{formatPercent(ins.cashPct, locale, { signed: false, digits: 1 })}</dd>
          </div>
        </dl>
      </div>
      <p className="mt-4 text-xs text-slate-500 dark:text-slate-400">{t("note")}</p>
    </Card>
  );
}

function PositionStat({ label, pos }: { label: string; pos: PaperPosition }) {
  const locale = useLocale();
  return (
    <div className="rounded-lg border border-slate-200 p-3 dark:border-slate-800">
      <dt className="text-xs text-slate-500 dark:text-slate-400">{label}</dt>
      <dd className="mt-1">
        <Link href={`/stocks/${seg(pos.symbol)}`} className="font-semibold hover:underline">
          {pos.symbol}
        </Link>{" "}
        <PriceChange pct={pos.unrealized_pnl_pct} showAbsolute={false} className="text-sm" />
        <span className="block text-xs text-slate-500 dark:text-slate-400">{formatPrice(pos.unrealized_pnl, locale)}</span>
      </dd>
    </div>
  );
}
