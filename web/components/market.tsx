"use client";

import { ArrowDownRight, ArrowUpRight, Clock, Minus } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useState } from "react";

import { direction, formatChange, formatPercent, formatPrice } from "@/lib/format";
import type { Quote } from "@/lib/types";

import { cx } from "./ui";

const TONE = {
  up: "text-up dark:text-up-dark",
  down: "text-down dark:text-down-dark",
  flat: "text-slate-600 dark:text-slate-400",
};

/** Change with an arrow icon and words for screen readers: colour is never the only cue. */
export function PriceChange({
  change,
  pct,
  className,
  showAbsolute = true,
}: {
  change?: number | null;
  pct: number | null | undefined;
  className?: string;
  showAbsolute?: boolean;
}) {
  const t = useTranslations("common");
  const locale = useLocale();
  const dir = direction(pct ?? change);
  const Icon = dir === "up" ? ArrowUpRight : dir === "down" ? ArrowDownRight : Minus;
  const words = { up: t("up"), down: t("down"), flat: t("unchanged") }[dir];
  return (
    <span className={cx("tabular inline-flex items-center gap-1 font-medium", TONE[dir], className)}>
      <Icon className="size-4 shrink-0" aria-hidden />
      <span className="sr-only">{words} </span>
      {showAbsolute && change !== undefined && <span>{formatChange(change, locale)}</span>}
      <span>{showAbsolute && change !== undefined ? `(${formatPercent(pct, locale)})` : formatPercent(pct, locale)}</span>
    </span>
  );
}

/** A price. When a refresh changes it, it lights up green or red for a moment. */
export function Price({ value, className }: { value: number | null | undefined; className?: string }) {
  const locale = useLocale();
  const [seen, setSeen] = useState({ value, move: 0, count: 0 });
  if (seen.value !== value) {
    const move = typeof seen.value === "number" && typeof value === "number" ? Math.sign(value - seen.value) : 0;
    setSeen({ value, move, count: seen.count + 1 });
  }
  return (
    <span className={cx("tabular", className)}>
      <span key={seen.count} className={seen.move > 0 ? "tick-up" : seen.move < 0 ? "tick-down" : undefined}>
        {formatPrice(value, locale)}
      </span>
    </span>
  );
}

/** Where the last price sits between the day's low and high. Draws nothing when either is missing. */
export function DayRange({ quote, className }: { quote: Pick<Quote, "price" | "low" | "high">; className?: string }) {
  const t = useTranslations("stock");
  const locale = useLocale();
  const { price, low, high } = quote;
  if (low === null || high === null || high <= low) return null;
  const at = Math.min(100, Math.max(0, ((price - low) / (high - low)) * 100));
  return (
    <div className={className}>
      <span className="sr-only">
        {t("dayRange")}: {formatPrice(low, locale)} – {formatPrice(high, locale)}
      </span>
      <div aria-hidden>
        <div className="relative h-1 rounded-full bg-slate-500/25">
          <div className="absolute inset-y-0 left-0 rounded-full bg-gradient-to-r from-brand-700 to-brand-500" style={{ width: `${at}%` }} />
          <div
            className="absolute top-1/2 h-3 w-1 -translate-x-1/2 -translate-y-1/2 rounded-sm bg-slate-900 transition-[left] duration-700 dark:bg-white"
            style={{ left: `${at}%` }}
          />
        </div>
        <div className="tabular mt-1.5 flex justify-between text-[11px] text-slate-600 dark:text-slate-400">
          <span>{formatPrice(low, locale)}</span>
          <span>{formatPrice(high, locale)}</span>
        </div>
      </div>
    </div>
  );
}

export function DelayedBadge() {
  const t = useTranslations("common");
  return (
    <span
      title={t("delayedTitle")}
      className="inline-flex items-center gap-1 rounded-full whitespace-nowrap border border-amber-500/40 bg-amber-500/12 px-2 py-0.5 text-xs font-medium text-amber-900 dark:text-amber-200"
    >
      <Clock className="size-3" aria-hidden />
      {t("delayed")}
      <span className="sr-only">: {t("delayedTitle")}</span>
    </span>
  );
}

/** The disclaimer shown under every price and chart. */
export function Disclaimer({ className }: { className?: string }) {
  const t = useTranslations("common");
  return <p className={cx("text-xs text-slate-600 dark:text-slate-400", className)}>{t("disclaimer")}</p>;
}

export function StaleNote({ stale }: { stale?: boolean }) {
  const t = useTranslations("common");
  if (!stale) return null;
  return <p className="text-xs text-amber-700 dark:text-amber-300">{t("stale")}</p>;
}
