"""Responses of the bot's screen routes (/internal/telegram: home, stock card, calendar, ...)."""

from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.models.user import Language
from app.schemas.auth import Timezone
from app.schemas.market import QuoteResponse
from app.schemas.paper import MarketStatus
from app.services.assistant import ChatTurn
from app.services.market_data import OverviewItem


class BotConfigOut(BaseModel):
    """Public facts the bot needs before anyone is linked."""

    site_url: str


class BotFeatures(BaseModel):
    """What is switched on for this user. The backend checks again on every call."""

    assistant: bool
    paper_trading: bool


class BotHomeOut(BaseModel):
    display_name: str
    market: MarketStatus
    overview: list[OverviewItem]
    stale: bool
    as_of: datetime | None
    watchlist_count: int
    active_alerts: int
    features: BotFeatures


class BotSearchIn(BaseModel):
    query: Annotated[str, Field(min_length=1, max_length=50)]


class BotStockOut(BaseModel):
    quote: QuoteResponse
    name: str
    exchange: str | None
    industry: str | None
    market_cap: float | None
    pe: float | None
    dividend_yield: float | None
    week52_high: float | None
    week52_low: float | None
    closes: list[float]
    in_watchlist: bool
    active_alerts: int
    held_qty: int
    features: BotFeatures


class MoverOut(BaseModel):
    symbol: str
    name: str
    price: float
    change_pct: float | None


class BotMoversOut(BaseModel):
    gainers: list[MoverOut]
    losers: list[MoverOut]
    universe: int  # how many large stocks were compared
    stale: bool
    as_of: datetime


class CalendarItem(BaseModel):
    kind: Literal["earnings", "ex_dividend", "dividend_pay"]
    date: date
    symbol: str
    name: str
    hour: str | None = None
    eps_estimate: float | None = None
    amount: float | None = None
    currency: str | None = None


class BotCalendarOut(BaseModel):
    items: list[CalendarItem]
    more: int
    days: int
    incomplete: bool  # a provider didn't answer, or dividend data is still loading


class ActivityItem(BaseModel):
    icon: str
    title: str
    text: str
    status: str
    created_at: datetime


class BotActivityOut(BaseModel):
    items: list[ActivityItem]
    alerts_active: int
    alerts_paused: int
    messages_total: int
    orders_filled: int
    orders_pending: int
    features: BotFeatures


class BotSettingsOut(BaseModel):
    display_name: str
    language: Language
    timezone: str
    announcements: bool
    earnings_reminders: bool
    dividend_reminders: bool


class BotSettingsUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    language: Language | None = None
    timezone: Timezone | None = None
    announcements: bool | None = None
    earnings_reminders: bool | None = None
    dividend_reminders: bool | None = None


class BotAskRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    message: str = Field(min_length=1, max_length=4096)
    history: Annotated[list[ChatTurn], Field(max_length=20)] = []
