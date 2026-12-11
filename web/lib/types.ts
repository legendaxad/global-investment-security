/** Backend payloads (FastAPI /api/v1), as the BFF passes them through. */
import type { Locale } from "./locales";

export type AlertCondition = "price_above" | "price_below" | "pct_change_up" | "pct_change_down";
export const ALERT_CONDITIONS: readonly AlertCondition[] = ["price_above", "price_below", "pct_change_up", "pct_change_down"];
export type NotificationStatus = "queued" | "sent" | "failed" | "expired";

export interface User {
  id: string;
  email: string;
  display_name: string;
  language: Locale;
  timezone: string;
  is_2fa_enabled: boolean;
  telegram_linked: boolean;
  /** Announcements from the site on Telegram (bot: /notify_off, /notify_on). */
  announcements_enabled?: boolean;
  email_verified_at: string | null;
  created_at: string;
  /** Present (true) only for the superadmin. */
  is_superadmin?: boolean;
}

export interface Quote {
  symbol: string;
  price: number;
  change: number | null;
  change_pct: number | null;
  high: number | null;
  low: number | null;
  open: number | null;
  prev_close: number | null;
  ts: string | null;
  delayed?: boolean;
  source: string;
}

export interface QuoteResponse extends Quote {
  cached: boolean;
  stale: boolean;
  as_of: string;
}

export interface CompanyProfile {
  symbol: string;
  name: string;
  exchange: string | null;
  currency: string | null;
  country: string | null;
  industry: string | null;
  market_cap: number | null;
  logo_url: string | null;
  website: string | null;
  ipo_date: string | null;
}

export interface KeyMetrics {
  pe: number | null;
  eps: number | null;
  dividend_yield: number | null;
  week52_high: number | null;
  week52_low: number | null;
  beta: number | null;
}

export interface StockDetail {
  symbol: string;
  profile: CompanyProfile;
  metrics: KeyMetrics | null;
  stale: boolean;
  as_of: string;
}

export interface Candle {
  ts: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
}

export type ChartRange = "1M" | "3M" | "6M" | "1Y" | "2Y";
export const CHART_RANGES: readonly ChartRange[] = ["1M", "3M", "6M", "1Y", "2Y"];

export interface CandlesResponse {
  symbol: string;
  range: ChartRange;
  candles: Candle[];
  stale: boolean;
  as_of: string;
}

export interface SymbolMatch {
  symbol: string;
  name: string;
  type: string | null;
  exchange: string | null;
}

export interface OverviewItem {
  symbol: string;
  label: string;
  quote: Quote | null;
  stale?: boolean;
}

export interface Overview {
  items: OverviewItem[];
  stale: boolean;
  as_of: string;
}

export interface Watchlist {
  id: string;
  name: string;
  sort_order: number;
  item_count: number;
  created_at: string;
}

export interface WatchlistItem {
  symbol: string;
  name: string;
  exchange: string;
  sort_order: number;
  quote: Quote | null;
  stale?: boolean;
}

export interface WatchlistDetail extends Watchlist {
  items: WatchlistItem[];
}

export interface Alert {
  id: string;
  symbol: string;
  condition: AlertCondition;
  threshold: number;
  channel: "telegram" | "push" | "email";
  cooldown_minutes: number;
  is_active: boolean;
  last_triggered_at: string | null;
  created_at: string;
  current_price: number | null;
}

export interface Notification {
  id: number;
  alert_id: string | null;
  channel: "telegram" | "push" | "email";
  message: string;
  data: Record<string, unknown> | null;
  status: NotificationStatus;
  created_at: string;
  sent_at: string | null;
  read_at: string | null;
}

export interface NotificationsPage {
  items: Notification[];
  next_cursor: string | null;
}

export interface LinkCode {
  code: string;
  expires_in: number;
  deep_link: string | null;
}
