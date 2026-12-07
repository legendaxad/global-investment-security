"use client";

import { ArrowDownRight, ArrowUpRight, Clock, Minus } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";

import { direction, formatChange, formatPercent, formatPrice } from "@/lib/format";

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

export function Price({ value, className }: { value: number | null | undefined; className?: string }) {
  const locale = useLocale();
  return <span className={cx("tabular", className)}>{formatPrice(value, locale)}</span>;
}

export function DelayedBadge() {
  const t = useTranslations("common");
  return (
    <span
      title={t("delayedTitle")}
      className="inline-flex items-center gap-1 rounded-full bg-amber-100 px-2 py-0.5 text-xs font-medium text-amber-900 dark:bg-amber-900/40 dark:text-amber-200"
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
  return <p className={cx("text-xs text-slate-500 dark:text-slate-400", className)}>{t("disclaimer")}</p>;
}

export function StaleNote({ stale }: { stale?: boolean }) {
  const t = useTranslations("common");
  if (!stale) return null;
  return <p className="text-xs text-amber-700 dark:text-amber-300">{t("stale")}</p>;
}
