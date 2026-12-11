/**
 * Alert notification text in the user's language, from the structured `data` the backend
 * stores (symbol, condition, threshold, price, change_pct). Falls back to the stored
 * `message` when data is missing or not usable (older rows).
 */
import { formatPercent, formatPrice } from "./format";
import type { AlertCondition } from "./types";
import { ALERT_CONDITIONS } from "./types";

export type Translate = (key: string, values?: Record<string, string>) => string;

export interface AlertData {
  symbol: string;
  condition: AlertCondition;
  threshold: number;
  price: number;
  change_pct: number | null;
}

function toNumber(value: unknown): number | null {
  if (typeof value === "number" && Number.isFinite(value)) return value;
  if (typeof value === "string" && value.trim() !== "" && Number.isFinite(Number(value))) return Number(value);
  return null;
}

export function parseAlertData(data: unknown): AlertData | null {
  if (!data || typeof data !== "object") return null;
  const d = data as Record<string, unknown>;
  const threshold = toNumber(d.threshold);
  const price = toNumber(d.price);
  const change = d.change_pct === null || d.change_pct === undefined ? null : toNumber(d.change_pct);
  if (
    typeof d.symbol !== "string" ||
    !d.symbol ||
    !(ALERT_CONDITIONS as readonly unknown[]).includes(d.condition) ||
    threshold === null ||
    price === null ||
    (d.change_pct !== null && d.change_pct !== undefined && change === null)
  ) {
    return null;
  }
  return { symbol: d.symbol, condition: d.condition as AlertCondition, threshold, price, change_pct: change };
}

/** `t` is next-intl's translator for the "alertText" namespace. */
export function alertText(
  notification: { message: string; data: unknown },
  t: Translate,
  locale: string,
): string {
  const data = parseAlertData(notification.data);
  if (!data) return notification.message;
  const pct = data.condition === "pct_change_up" || data.condition === "pct_change_down";
  const values = {
    symbol: data.symbol,
    price: formatPrice(data.price, locale),
    threshold: pct ? formatPercent(data.threshold, locale, { signed: false, digits: 1 }) : formatPrice(data.threshold, locale),
    pct: formatPercent(Math.abs(data.change_pct ?? 0), locale, { signed: false, digits: 1 }),
    change: data.change_pct === null ? "" : t("change", { changePct: formatPercent(data.change_pct, locale, { digits: 1 }) }),
  };
  return `${t(data.condition, values)} ${t("disclaimer")}`;
}

/** The text of an admin announcement (/broadcast), or null when `data` isn't one. */
export function announcementText(data: unknown): string | null {
  if (!data || typeof data !== "object") return null;
  const d = data as Record<string, unknown>;
  return d.type === "announcement" && typeof d.text === "string" && d.text.trim() ? d.text : null;
}
