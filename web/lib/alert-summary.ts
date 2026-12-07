import { formatPercent, formatPrice } from "./format";
import type { Alert } from "./types";

type T = (key: string, values: Record<string, string>) => string;

/** "AAPL at or above $200.00" in the user's language (`t` = the "alerts.summary" namespace). */
export function alertSummary(alert: Pick<Alert, "symbol" | "condition" | "threshold">, t: T, locale: string): string {
  const pct = alert.condition === "pct_change_up" || alert.condition === "pct_change_down";
  const value = pct ? formatPercent(alert.threshold, locale, { signed: false, digits: 1 }) : formatPrice(alert.threshold, locale);
  return t(alert.condition, { symbol: alert.symbol, value });
}
