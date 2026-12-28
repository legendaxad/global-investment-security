"""Typed views of the backend's internal API responses (only the fields the bot uses)."""

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel

Condition = Literal["price_above", "price_below", "pct_change_up", "pct_change_down"]


class Quote(BaseModel):
    symbol: str
    price: float
    change: float | None = None
    change_pct: float | None = None
    high: float | None = None
    low: float | None = None
    prev_close: float | None = None
    ts: datetime | None = None
    delayed: bool = True
    stale: bool = False
    as_of: datetime | None = None


class MarketItem(BaseModel):
    symbol: str
    label: str
    quote: Quote | None = None
    stale: bool = False


class Overview(BaseModel):
    items: list[MarketItem]
    stale: bool = False
    as_of: datetime | None = None


class WatchlistItem(BaseModel):
    symbol: str
    name: str
    exchange: str
    quote: Quote | None = None
    stale: bool = False


class Watchlist(BaseModel):
    id: str
    name: str
    items: list[WatchlistItem]


class Alert(BaseModel):
    id: str
    symbol: str
    condition: Condition
    threshold: float
    is_active: bool
    current_price: float | None = None


class LinkedUser(BaseModel):
    display_name: str
    language: str
    timezone: str
    announcements_enabled: bool = True


class AddedStock(BaseModel):
    symbol: str
    name: str


# --- screens ------------------------------------------------------------------------------------


class Features(BaseModel):
    """What to offer this user. The backend decides again on every call."""

    assistant: bool = False
    paper_trading: bool = False


class MarketHours(BaseModel):
    is_open: bool
    closes_at: datetime | None = None
    next_open: datetime | None = None


class Home(BaseModel):
    display_name: str
    market: MarketHours
    overview: list[MarketItem] = []
    stale: bool = False
    as_of: datetime | None = None
    watchlist_count: int
    active_alerts: int
    features: Features


class SymbolMatch(BaseModel):
    symbol: str
    name: str
    type: str | None = None
    exchange: str | None = None


class StockCard(BaseModel):
    quote: Quote
    name: str
    exchange: str | None = None
    industry: str | None = None
    market_cap: float | None = None
    pe: float | None = None
    dividend_yield: float | None = None
    week52_high: float | None = None
    week52_low: float | None = None
    closes: list[float] = []
    in_watchlist: bool = False
    active_alerts: int = 0
    held_qty: int = 0
    features: Features


class Mover(BaseModel):
    symbol: str
    name: str
    price: float
    change_pct: float | None = None


class Movers(BaseModel):
    gainers: list[Mover]
    losers: list[Mover]
    universe: int
    stale: bool = False
    as_of: datetime | None = None


class NewsItem(BaseModel):
    headline: str
    source: str | None = None
    url: str
    published_at: datetime


class CalendarEvent(BaseModel):
    kind: Literal["earnings", "ex_dividend", "dividend_pay"]
    date: date
    symbol: str
    name: str
    hour: str | None = None
    eps_estimate: float | None = None
    amount: float | None = None
    currency: str | None = None


class CalendarView(BaseModel):
    items: list[CalendarEvent]
    more: int = 0
    days: int
    incomplete: bool = False


class ActivityEntry(BaseModel):
    icon: str
    title: str
    text: str
    status: str
    created_at: datetime


class Activity(BaseModel):
    items: list[ActivityEntry]
    alerts_active: int
    alerts_paused: int
    messages_total: int
    orders_filled: int
    orders_pending: int
    features: Features


class BotSettings(BaseModel):
    display_name: str
    language: str
    timezone: str
    announcements: bool
    earnings_reminders: bool
    dividend_reminders: bool


class AssistantReply(BaseModel):
    reply: str
    remaining_today: int
    stopped: str = "done"


# --- superadmin (only the superadmin's telegram_id gets these) -------------------------------


class AdminState(BaseModel):
    unlocked: bool
    seconds_left: int
    locked_seconds: int
    method: Literal["totp", "password"]


class AdminInvite(BaseModel):
    id: str
    prefix: str | None = None
    note: str | None = None
    status: str
    expires_at: datetime | None = None
    code: str | None = None  # only right after creation
    link: str | None = None


class AccessRequestView(BaseModel):
    id: str
    name: str
    email: str
    reason: str
    telegram_username: str | None = None
    has_account: bool = False


class ApprovedRequest(BaseModel):
    request: AccessRequestView
    invite: AdminInvite


# --- the superadmin's dashboard (v1.1.1). No password hashes, secrets or Telegram ids. --------


class AdminUser(BaseModel):
    id: str
    email: str
    display_name: str
    created_at: datetime
    last_login_at: datetime | None = None
    is_2fa_enabled: bool
    telegram_linked: bool
    role: str
    is_active: bool


class AdminUserDetail(AdminUser):
    language: str
    timezone: str
    announcements_enabled: bool
    active_sessions: int
    alerts: int
    watchlists: int


class UsersPage(BaseModel):
    items: list[AdminUser]
    total: int
    page: int
    pages: int


AdminAction = Literal["disable", "enable", "revoke", "reset", "broadcast"]


class Prepared(BaseModel):
    token: str
    action: AdminAction
    expires_in: int
    email: str | None = None
    display_name: str | None = None
    is_active: bool | None = None
    recipients: int | None = None
    text: str | None = None


class Confirmed(BaseModel):
    action: AdminAction
    user: AdminUserDetail | None = None
    sessions_revoked: int | None = None
    link: str | None = None
    expires_at: datetime | None = None
    recipients: int | None = None


class AuditItem(BaseModel):
    id: int
    event: str
    created_at: datetime
    email: str | None = None
    ip: str | None = None


class Stats(BaseModel):
    text: str


# --- paper trading (virtual money only, v1.2.0) -----------------------------------------------

Side = Literal["buy", "sell"]
OrderStatus = Literal["pending", "filled", "rejected", "cancelled", "expired"]


class PaperOrder(BaseModel):
    id: int
    symbol: str
    side: Side
    qty: int
    status: OrderStatus
    est_price: float
    fill_price: float | None = None
    amount: float | None = None
    fee: float | None = None
    realized_pnl: float | None = None
    reject_reason: str | None = None
    submitted_at: datetime
    fill_after: datetime
    closed_at: datetime | None = None


class PaperPosition(BaseModel):
    symbol: str
    qty: int
    reserved_qty: int = 0
    avg_cost: float
    price: float | None = None
    price_stale: bool = False
    market_value: float
    unrealized_pnl: float | None = None
    unrealized_pnl_pct: float | None = None


class PaperPortfolio(BaseModel):
    starting_cash: float
    cash: float
    reserved_cash: float
    available_cash: float
    positions_value: float
    equity: float
    realized_pnl: float
    unrealized_pnl: float
    total_pnl: float
    total_pnl_pct: float
    positions: list[PaperPosition]
    pending_orders: list[PaperOrder]
    market: MarketHours
    resets_left: int


class PaperEstimate(BaseModel):
    symbol: str
    name: str
    side: Side
    qty: int
    quote_price: float
    price: float
    amount: float
    fee: float
    total: float
    reserve: float
    quote_stale: bool = False
    fill_after: datetime
    market_open: bool


class PaperPrepared(BaseModel):
    token: str
    expires_in: int
    estimate: PaperEstimate | None = None
    resets_left: int | None = None


class PaperConfirmed(BaseModel):
    action: Literal["order", "reset"]
    order: PaperOrder | None = None


class ForgotLink(BaseModel):
    link: str
    minutes: int
