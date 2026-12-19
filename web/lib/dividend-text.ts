import { DASH, formatDate } from "./format";
import { intlLocale } from "./locales";

type T = (key: string, values?: Record<string, string | number>) => string;

export function isDividendNotification(data: unknown): boolean {
  return !!data && typeof data === "object" && (data as Record<string, unknown>).type === "dividend";
}

/** Dividend dates are calendar days: show them as such, whatever the user's time zone. */
export function dividendDay(iso: string | null | undefined, locale: string): string {
  return formatDate(iso ? `${iso}T12:00:00Z` : null, locale, "UTC");
}

/** Dividend money: $0.27, $1,234.50, and up to 4 decimals only when needed ($0.0042). */
export function formatDividend(value: number | null | undefined, locale: string, currency = "USD"): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return DASH;
  return new Intl.NumberFormat(intlLocale(locale), {
    style: "currency",
    currency,
    minimumFractionDigits: 2,
    maximumFractionDigits: Math.abs(value) < 1 ? 4 : 2,
  }).format(value);
}

/** 4 -> "Quarterly", 12 -> "Monthly", ...; unknown -> "Irregular". */
export function frequencyText(frequency: number | null | undefined, t: T): string {
  switch (frequency) {
    case 1:
      return t("freqAnnual");
    case 2:
      return t("freqSemiannual");
    case 4:
      return t("freqQuarterly");
    case 12:
      return t("freqMonthly");
    case 24:
    case 52:
      return t("freqFrequent");
    default:
      return t("freqIrregular");
  }
}

/** The in-app text of an ex-dividend reminder (the Telegram text is rendered by the backend). */
export function dividendText(data: unknown, t: T, locale: string): string {
  const d = (data ?? {}) as { date?: unknown; items?: unknown };
  const date = typeof d.date === "string" ? dividendDay(d.date, locale) : "?";
  const items = Array.isArray(d.items) ? d.items : [];
  const lines = items
    .filter((i): i is { symbol?: unknown; amount?: unknown; pay_date?: unknown } => !!i && typeof i === "object")
    .map((i) => {
      const amount = typeof i.amount === "number" ? formatDividend(i.amount, locale) : "?";
      const pay = typeof i.pay_date === "string" ? dividendDay(i.pay_date, locale) : null;
      const detail = pay ? t("reminderLine", { amount, date: pay }) : t("reminderLineNoPay", { amount });
      return `${String(i.symbol ?? "?").slice(0, 16)}: ${detail}`;
    });
  return [t("reminder", { date }), ...lines].join("\n");
}
