"""Response schemas for market data endpoints. Every one carries the disclaimer."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel

from app.providers.base import Candle, CompanyProfile, EarningsEvent, KeyMetrics, NewsItem, Quote, SymbolMatch
from app.services.market_data import DISCLAIMER, Fetched, Heatmap, HeatmapItem, OverviewItem


class MarketResponse(BaseModel):
    """Base for market responses."""

    disclaimer: str = DISCLAIMER


class Freshness(BaseModel):
    """Where the data came from."""

    cached: bool
    stale: bool
    as_of: datetime


class SearchResponse(MarketResponse):
    query: str
    results: list[SymbolMatch]


class QuoteResponse(Quote, Freshness, MarketResponse):
    """Quote fields plus cached / stale / as_of."""

    @classmethod
    def from_fetched(cls, fetched: "Fetched[Quote]") -> "QuoteResponse":
        return cls(**fetched.value.model_dump(), cached=fetched.cached, stale=fetched.stale, as_of=fetched.as_of)


class StockDetailResponse(Freshness, MarketResponse):
    symbol: str
    profile: CompanyProfile
    metrics: KeyMetrics | None


class CandlesResponse(Freshness, MarketResponse):
    symbol: str
    range: Literal["1M", "3M", "6M", "1Y", "2Y"]
    interval: Literal["1d"]
    candles: list[Candle]


class OverviewResponse(Freshness, MarketResponse):
    items: list[OverviewItem]

    @classmethod
    def from_fetched(cls, fetched: "Fetched[list[OverviewItem]]") -> "OverviewResponse":
        return cls(items=fetched.value, cached=fetched.cached, stale=fetched.stale, as_of=fetched.as_of)


class HeatmapResponse(Freshness, MarketResponse):
    items: list[HeatmapItem]
    gainers: list[HeatmapItem]
    losers: list[HeatmapItem]

    @classmethod
    def from_fetched(cls, fetched: "Fetched[Heatmap]") -> "HeatmapResponse":
        h = fetched.value
        return cls(
            items=h.items, gainers=h.gainers, losers=h.losers,
            cached=fetched.cached, stale=fetched.stale, as_of=fetched.as_of,
        )


class NewsResponse(Freshness, MarketResponse):
    """Headlines link to the publisher. symbol is None for general market news."""

    symbol: str | None = None
    items: list[NewsItem]

    @classmethod
    def from_fetched(cls, fetched: "Fetched[list[NewsItem]]", symbol: str | None = None) -> "NewsResponse":
        return cls(symbol=symbol, items=fetched.value, cached=fetched.cached, stale=fetched.stale, as_of=fetched.as_of)


class SymbolEarningsResponse(Freshness, MarketResponse):
    """next: the first event today or later; recent: earlier ones, newest first."""

    symbol: str
    next: EarningsEvent | None
    recent: list[EarningsEvent]
