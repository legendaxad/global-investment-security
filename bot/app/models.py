"""Typed views of the backend's internal API responses (only the fields the bot uses)."""

from datetime import datetime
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


class AddedStock(BaseModel):
    symbol: str
    name: str
