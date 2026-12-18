import { formatDate } from "./format";

type T = (key: string, values?: Record<string, string | number>) => string;

export function isEarningsNotification(data: unknown): boolean {
  return !!data && typeof data === "object" && (data as Record<string, unknown>).type === "earnings";
}

/** "bmo" -> "before the open", etc.; anything else -> "time not announced". */
export function hourText(hour: unknown, t: T): string {
  return hour === "bmo" || hour === "amc" || hour === "dmh" ? t(hour) : t("hourUnknown");
}

/** The in-app text of an earnings reminder (the Telegram text is rendered by the backend). */
export function earningsText(data: unknown, t: T, locale: string): string {
  const d = (data ?? {}) as { date?: unknown; items?: unknown };
  const date = typeof d.date === "string" ? formatDate(`${d.date}T12:00:00Z`, locale, "UTC") : "?";
  const items = Array.isArray(d.items) ? d.items : [];
  const lines = items
    .filter((i): i is { symbol?: unknown; hour?: unknown } => !!i && typeof i === "object")
    .map((i) => `${String(i.symbol ?? "?").slice(0, 16)}: ${hourText(i.hour, t)}`);
  return [t("reminder", { date }), ...lines].join("\n");
}
