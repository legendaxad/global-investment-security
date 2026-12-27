"use client";

import { useTranslations } from "next-intl";

import { INDICATORS, indicatorColor, type Indicator } from "@/components/stock-chart";
import { cx } from "@/components/ui";

/** On/off switches for the chart's indicator lines. */
export function IndicatorToggles({ active, onToggle }: { active: readonly Indicator[]; onToggle: (indicator: Indicator) => void }) {
  const t = useTranslations("stock");
  return (
    <div role="group" aria-label={t("indicators")} className="flex flex-wrap items-center gap-2">
      <span className="text-xs text-slate-600 dark:text-slate-400">{t("indicators")}:</span>
      {INDICATORS.map((ind) => {
        const on = active.includes(ind);
        return (
          <button
            key={ind}
            type="button"
            aria-pressed={on}
            onClick={() => onToggle(ind)}
            title={t(`${ind}Hint`)}
            data-testid={`ind-${ind}`}
            className={cx(
              "inline-flex min-h-9 items-center gap-2 rounded-md border px-3 text-xs font-medium transition-colors",
              on
                ? "border-brand-500/70 bg-brand-500/15 text-slate-900 dark:text-white"
                : "border-slate-500/35 text-slate-700 hover:border-brand-500/60 dark:text-slate-300",
            )}
          >
            <span
              aria-hidden
              className={cx("h-0.5 rounded-full transition-[width] duration-300", on ? "w-4" : "w-2")}
              style={{ backgroundColor: indicatorColor(ind) }}
            />
            {t(ind)}
          </button>
        );
      })}
    </div>
  );
}

/** Adds the indicator when it is off, removes it when it is on. */
export function toggled(active: readonly Indicator[], indicator: Indicator): Indicator[] {
  return active.includes(indicator) ? active.filter((i) => i !== indicator) : [...active, indicator];
}
