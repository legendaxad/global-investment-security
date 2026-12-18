/** Locale-aware number and date formatting. Every function accepts null and returns "—". */
import { intlLocale } from "./locales";

export const DASH = "—";

type Num = number | null | undefined;

function nf(locale: string, options: Intl.NumberFormatOptions): Intl.NumberFormat {
  return new Intl.NumberFormat(intlLocale(locale), options);
}

/** $1,234.50 / 1 234,50 $ ... (4 decimals below 1). */
export function formatPrice(value: Num, locale: string, currency = "USD"): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return DASH;
  const digits = Math.abs(value) < 1 && value !== 0 ? 4 : 2;
  return nf(locale, { style: "currency", currency, minimumFractionDigits: digits, maximumFractionDigits: digits }).format(value);
}

/** +1.25 / -0.98 / 0.00 */
export function formatChange(value: Num, locale: string): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return DASH;
  return nf(locale, { minimumFractionDigits: 2, maximumFractionDigits: 2, signDisplay: "exceptZero" }).format(value);
}

/** Percent given as a number of percent: 1.25 -> +1.25% */
export function formatPercent(value: Num, locale: string, { signed = true, digits = 2 } = {}): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return DASH;
  return nf(locale, {
    style: "percent",
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
    signDisplay: signed ? "exceptZero" : "auto",
  }).format(value / 100);
}

/** 3.2T / 450.5B / 12.3K, or $5.03T with a currency (locale-specific compact notation). */
export function formatCompact(value: Num, locale: string, currency?: string): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return DASH;
  return nf(locale, {
    notation: "compact",
    maximumFractionDigits: 2,
    ...(currency ? { style: "currency" as const, currency } : {}),
  }).format(value);
}

export function formatNumber(value: Num, locale: string, digits = 2): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return DASH;
  return nf(locale, { minimumFractionDigits: digits, maximumFractionDigits: digits }).format(value);
}

function safeZone(timeZone: string | null | undefined): string {
  if (!timeZone) return "UTC";
  try {
    new Intl.DateTimeFormat("en-US", { timeZone });
    return timeZone;
  } catch {
    return "UTC";
  }
}

/** "Dec 5, 2026, 6:00 AM GMT+9" in the user's time zone (UTC if unknown). */
export function formatDateTime(iso: string | null | undefined, locale: string, timeZone?: string | null): string {
  if (!iso) return DASH;
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return DASH;
  return new Intl.DateTimeFormat(intlLocale(locale), {
    dateStyle: "medium",
    timeStyle: "short",
    timeZone: safeZone(timeZone),
  }).format(date) + ` (${zoneLabel(date, locale, safeZone(timeZone))})`;
}

function zoneLabel(date: Date, locale: string, timeZone: string): string {
  const part = new Intl.DateTimeFormat(intlLocale(locale), { timeZone, timeZoneName: "short" })
    .formatToParts(date)
    .find((p) => p.type === "timeZoneName");
  return part?.value ?? timeZone;
}

export function formatDate(iso: string | null | undefined, locale: string, timeZone?: string | null): string {
  if (!iso) return DASH;
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return DASH;
  return new Intl.DateTimeFormat(intlLocale(locale), { dateStyle: "medium", timeZone: safeZone(timeZone) }).format(date);
}

export type Direction = "up" | "down" | "flat";

export function direction(value: Num): Direction {
  if (value === null || value === undefined || !Number.isFinite(value) || value === 0) return "flat";
  return value > 0 ? "up" : "down";
}

/** "5 minutes ago", "3 hours ago", "2 days ago" (older than a week: the date). */
export function formatRelative(iso: string | null | undefined, locale: string, now: Date = new Date(), timeZone?: string | null): string {
  if (!iso) return DASH;
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return DASH;
  const seconds = Math.round((date.getTime() - now.getTime()) / 1000);
  const abs = Math.abs(seconds);
  if (abs >= 7 * 86400) return formatDate(iso, locale, timeZone);
  const rtf = new Intl.RelativeTimeFormat(intlLocale(locale), { numeric: "auto" });
  if (abs < 60) return rtf.format(0, "minute");
  if (abs < 3600) return rtf.format(Math.round(seconds / 60), "minute");
  if (abs < 86400) return rtf.format(Math.round(seconds / 3600), "hour");
  return rtf.format(Math.round(seconds / 86400), "day");
}
