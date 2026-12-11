/**
 * Paper-trading notification text (order filled / rejected / expired) in the user's language,
 * from Notification.data {type: "paper_fill", ...}. Every text ends with the "virtual money
 * only" footer. Pure, so it is unit tested; `t` is next-intl's translator for "paperText".
 */
import { formatPrice } from "./format";
import type { Translate } from "./alert-text";

export interface PaperFillData {
  symbol: string;
  side: "buy" | "sell";
  qty: number;
  status: "filled" | "rejected" | "expired";
  price: number | null;
  amount: number | null;
  fee: number | null;
  realized_pnl: number | null;
  reason: string | null;
}

const REASONS = ["insufficient_cash", "insufficient_shares", "position_limit"];

function num(value: unknown): number | null {
  if (typeof value === "number" && Number.isFinite(value)) return value;
  if (typeof value === "string" && value.trim() !== "" && Number.isFinite(Number(value))) return Number(value);
  return null;
}

export function parsePaperData(data: unknown): PaperFillData | null {
  if (!data || typeof data !== "object") return null;
  const d = data as Record<string, unknown>;
  const qty = num(d.qty);
  if (
    d.type !== "paper_fill" ||
    typeof d.symbol !== "string" ||
    !d.symbol ||
    (d.side !== "buy" && d.side !== "sell") ||
    (d.status !== "filled" && d.status !== "rejected" && d.status !== "expired") ||
    qty === null
  ) {
    return null;
  }
  const filled = d.status === "filled";
  const price = num(d.price);
  const amount = num(d.amount);
  const fee = num(d.fee);
  if (filled && (price === null || amount === null || fee === null)) return null;
  return {
    symbol: d.symbol,
    side: d.side,
    qty,
    status: d.status,
    price,
    amount,
    fee,
    realized_pnl: num(d.realized_pnl),
    reason: typeof d.reason === "string" ? d.reason : null,
  };
}

export function isPaperNotification(data: unknown): boolean {
  return !!data && typeof data === "object" && (data as Record<string, unknown>).type === "paper_fill";
}

function signedMoney(value: number, locale: string): string {
  const text = formatPrice(Math.abs(value), locale);
  return value > 0 ? `+${text}` : value < 0 ? `−${text}` : text;
}

/** The notification text, or the stored `message` when data is missing or not usable. */
export function paperText(notification: { message: string; data: unknown }, t: Translate, locale: string): string {
  const d = parsePaperData(notification.data);
  if (!d) return notification.message;
  const qty = String(d.qty);
  let body: string;
  if (d.status === "filled") {
    body = t("filled", {
      action: t(d.side),
      qty,
      symbol: d.symbol,
      price: formatPrice(d.price ?? 0, locale),
      amount: formatPrice(d.amount ?? 0, locale),
      fee: formatPrice(d.fee ?? 0, locale),
    });
    if (d.side === "sell" && d.realized_pnl !== null) body += t("pnl", { pnl: signedMoney(d.realized_pnl, locale) });
  } else {
    const values = { side: t(`side_${d.side}`), qty, symbol: d.symbol };
    body =
      d.status === "expired"
        ? t("expired", values)
        : t("rejected", { ...values, reason: t(d.reason && REASONS.includes(d.reason) ? d.reason : "other") });
  }
  return `${t("title")}: ${body} ${t("footer")}`;
}

/** A random id for one order ticket: a retried POST returns the same order (idempotency). */
export function newClientOrderId(): string {
  const bytes = new Uint8Array(12);
  crypto.getRandomValues(bytes);
  return `web-${Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("")}`;
}
