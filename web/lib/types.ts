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
  earnings_reminders?: boolean;
  /** Telegram reminder the evening before a held or watched stock goes ex-dividend (opt-in). */
  dividend_reminders?: boolean;
  email_verified_at: string | null;
  created_at: string;
  /** Present (true) only for the superadmin. */
  is_superadmin?: boolean;
  /** The virtual-money simulator is enabled for this user (PAPER_TRADING_ENABLED). */
  paper_trading?: boolean;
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
  dividend_per_share?: number | null;
  dividend_growth_5y?: number | null;
  payout_ratio?: number | null;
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

export interface HeatmapItem {
  symbol: string;
  name: string;
  sector: string;
  market_cap: number;
  quote: Quote | null;
  stale?: boolean;
}

export interface Heatmap {
  items: HeatmapItem[];
  gainers: HeatmapItem[];
  losers: HeatmapItem[];
  stale: boolean;
  as_of: string;
}

export interface NewsItem {
  id: number;
  headline: string;
  summary: string | null;
  source: string | null;
  url: string;
  published_at: string;
  related: string | null;
}

export interface NewsResponse {
  symbol: string | null;
  items: NewsItem[];
  stale: boolean;
  as_of: string;
}

export interface EarningsEvent {
  symbol: string;
  date: string;
  hour: "bmo" | "amc" | "dmh" | null;
  quarter: number | null;
  year: number | null;
  eps_estimate: number | null;
  eps_actual: number | null;
  revenue_estimate: number | null;
  revenue_actual: number | null;
  name?: string | null;
}

export interface UpcomingEarnings {
  items: EarningsEvent[];
  stale: boolean;
  as_of: string;
}

export interface SymbolEarnings {
  symbol: string;
  next: EarningsEvent | null;
  recent: EarningsEvent[];
  stale: boolean;
  as_of: string;
}

/** Dividends: amounts per share in `currency` (USD), yields and growth in percent (1.5 = 1.5%). */
export type DividendKind = "regular" | "special" | "capital_gain";

export interface DividendEvent {
  ex_date: string;
  pay_date: string | null;
  record_date: string | null;
  declaration_date: string | null;
  amount: number;
  currency: string;
  /** Payments a year (1, 2, 4, 12; 0 one-time) or null. */
  frequency: number | null;
  kind: DividendKind;
}

export interface DividendSummary {
  pays_dividend: boolean;
  annual_dividend: number | null;
  frequency: number | null;
  ttm_dividend: number | null;
  last_ex_date: string | null;
  last_amount: number | null;
  next_ex_date: string | null;
  next_pay_date: string | null;
  next_amount: number | null;
  growth_1y: number | null;
  source: "massive" | "finnhub" | null;
}

export interface SymbolDividends {
  symbol: string;
  summary: DividendSummary;
  price: number | null;
  dividend_yield: number | null;
  growth_5y: number | null;
  payout_ratio: number | null;
  history: DividendEvent[];
  cached: boolean;
  stale: boolean;
  as_of: string;
}

export interface HoldingDividend {
  symbol: string;
  name: string;
  qty: number;
  avg_cost: number;
  price: number | null;
  market_value: number | null;
  cost_basis: number;
  status: "ok" | "no_dividend" | "pending";
  annual_dividend: number | null;
  annual_income: number | null;
  yield_on_price: number | null;
  yield_on_cost: number | null;
  frequency: number | null;
  next_ex_date: string | null;
  next_pay_date: string | null;
  next_amount: number | null;
  source: "massive" | "finnhub" | null;
}

export interface PortfolioDividends {
  holdings: HoldingDividend[];
  totals: {
    annual_income: number;
    monthly_income: number;
    market_value: number;
    cost_basis: number;
    portfolio_yield: number | null;
    yield_on_cost: number | null;
    paying: number;
  };
  pending: number;
  paper_trading: boolean;
  stale: boolean;
  as_of: string;
}

export interface UpcomingDividend {
  symbol: string;
  name: string;
  /** The ex-date while it is ahead, else the pay date. */
  date: string;
  ex_date: string;
  pay_date: string | null;
  amount: number;
  currency: string;
  frequency: number | null;
  kind: DividendKind;
  shares: number | null;
  expected_amount: number | null;
  in_portfolio: boolean;
  in_watchlist: boolean;
}

export interface UpcomingDividends {
  items: UpcomingDividend[];
  days: number;
  expected_total: number;
  pending: number;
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

/* ---- Paper trading (virtual money only) ---- */

export type PaperSide = "buy" | "sell";
export type PaperOrderStatus = "pending" | "filled" | "rejected" | "cancelled" | "expired";
export const PAPER_ORDER_STATUSES: readonly PaperOrderStatus[] = ["pending", "filled", "rejected", "cancelled", "expired"];

export interface PaperPosition {
  symbol: string;
  name: string;
  qty: number;
  reserved_qty: number;
  avg_cost: number;
  cost_basis: number;
  price: number | null;
  price_as_of: string | null;
  price_stale: boolean;
  market_value: number;
  unrealized_pnl: number | null;
  unrealized_pnl_pct: number | null;
  realized_pnl: number;
  industry?: string | null;
}

export interface LeaderboardEntry {
  rank: number;
  nickname: string;
  return_pct: number;
  positions: number;
  since: string;
}

export interface Leaderboard {
  entries: LeaderboardEntry[];
  me: LeaderboardEntry | null;
  nickname: string | null;
  players: number;
  as_of: string;
}

export interface PaperOrder {
  id: number;
  symbol: string;
  name: string;
  side: PaperSide;
  qty: number;
  status: PaperOrderStatus;
  est_price: number;
  reserved_amount: number;
  fill_price: number | null;
  amount: number | null;
  fee: number | null;
  realized_pnl: number | null;
  reject_reason: string | null;
  client_order_id: string | null;
  submitted_at: string;
  fill_after: string;
  expires_at: string;
  closed_at: string | null;
}

export interface PaperMarketStatus {
  is_open: boolean;
  closes_at: string | null;
  next_open: string | null;
}

export interface PaperRules {
  starting_cash: number;
  fill_delay_minutes: number;
  fee_rate: number;
  fee_min: number;
  slippage_bps: number;
  reserve_buffer: number;
  max_positions: number;
  max_pending_orders: number;
  max_orders_per_day: number;
  max_qty: number;
  resets_per_30_days: number;
  order_expiry_trading_days: number;
}

export interface PaperPortfolio {
  id: string;
  created_at: string;
  starting_cash: number;
  cash: number;
  reserved_cash: number;
  available_cash: number;
  positions_value: number;
  equity: number;
  realized_pnl: number;
  unrealized_pnl: number;
  total_pnl: number;
  total_pnl_pct: number;
  positions: PaperPosition[];
  pending_orders: PaperOrder[];
  market: PaperMarketStatus;
  resets_left: number;
  next_reset_at: string | null;
  rules: PaperRules;
  notice: string;
}

export interface PaperEstimate {
  symbol: string;
  name: string;
  side: PaperSide;
  qty: number;
  quote_price: number;
  price: number;
  amount: number;
  fee: number;
  total: number;
  reserve: number;
  quote_as_of: string;
  quote_stale: boolean;
  fill_after: string;
  market_open: boolean;
  notice: string;
}

export interface PaperOrdersPage {
  items: PaperOrder[];
  next_cursor: number | null;
  notice: string;
}

// --- AI market assistant ------------------------------------------------------

export interface AssistantStatus {
  enabled: boolean;
  daily_limit: number;
  remaining_today: number;
  max_message_chars: number;
  disclaimer: string;
}

export interface ChatTurn {
  role: "user" | "assistant";
  content: string;
}

export interface AssistantReply {
  reply: string;
  tools_used: string[];
  remaining_today: number;
  stopped: "done" | "refused" | "too_long" | "tool_limit";
  disclaimer: string;
}

// --- Community ----------------------------------------------------------------

export interface MyCommunityProfile {
  /** null until a profile is set up. */
  nickname: string | null;
  bio: string | null;
  is_public: boolean;
  show_performance: boolean;
  show_rank: boolean;
  watchlists: { id: string; name: string; is_public: boolean }[];
  suggested_nickname: string | null;
}

export interface CommunityProfile {
  nickname: string;
  bio: string | null;
  joined: string;
  followers: number;
  following: number;
  is_me: boolean;
  is_public: boolean;
  followed_by_me: boolean;
  /** null: not shared. */
  performance: { return_pct: number; positions: number; since: string } | null;
  rank: number | null;
  watchlists: { name: string; symbols: string[] }[];
}

export interface CommunityPost {
  id: number;
  parent_id: number | null;
  symbol: string;
  body: string;
  created_at: string;
  author: { nickname: string; is_public: boolean };
  mine: boolean;
  comments: number;
}

export interface CommunityPostsPage {
  items: CommunityPost[];
  next_cursor: number | null;
}
