"""Provider-neutral DTOs and protocols.

Each provider implements only the capabilities its (free) plan supports, so the service
depends on small protocols rather than one large interface. A Korean provider (KIS) can
later implement QuoteProvider / CandleProvider for KOSPI and KOSDAQ.
"""

from datetime import date, datetime
from typing import Protocol, runtime_checkable

from pydantic import BaseModel


class Quote(BaseModel):
    """Latest price snapshot."""

    symbol: str
    price: float
    change: float | None = None
    change_pct: float | None = None
    high: float | None = None
    low: float | None = None
    open: float | None = None
    prev_close: float | None = None
    ts: datetime | None = None
    delayed: bool = True
    source: str


class SymbolMatch(BaseModel):
    """One search result."""

    symbol: str
    name: str
    type: str | None = None
    exchange: str | None = None


class CompanyProfile(BaseModel):
    """Company reference data. market_cap is a full number in `currency` (not millions)."""

    symbol: str
    name: str
    exchange: str | None = None
    currency: str | None = None
    country: str | None = None
    industry: str | None = None
    market_cap: float | None = None
    logo_url: str | None = None
    website: str | None = None
    ipo_date: date | None = None


class KeyMetrics(BaseModel):
    """Headline valuation metrics. dividend_yield, dividend_growth_5y and payout_ratio are
    percentages (1.5 = 1.5%); dividend_per_share is the indicated annual amount in USD."""

    pe: float | None = None
    eps: float | None = None
    dividend_yield: float | None = None
    dividend_per_share: float | None = None
    dividend_growth_5y: float | None = None
    payout_ratio: float | None = None
    week52_high: float | None = None
    week52_low: float | None = None
    beta: float | None = None


class Candle(BaseModel):
    """One OHLCV bar. For daily bars ts is the trading date at 00:00 UTC."""

    ts: datetime
    open: float
    high: float
    low: float
    close: float
    volume: int


class NewsItem(BaseModel):
    """One news headline. url is always http(s); related is the symbol(s) Finnhub tags it with."""

    id: int
    headline: str
    summary: str | None = None
    source: str | None = None
    url: str
    published_at: datetime
    related: str | None = None


class EarningsEvent(BaseModel):
    """One scheduled (or reported) earnings release. hour: bmo (before open), amc (after close),
    dmh (during market hours) or None if unknown. Revenue is in USD."""

    symbol: str
    date: date
    hour: str | None = None
    quarter: int | None = None
    year: int | None = None
    eps_estimate: float | None = None
    eps_actual: float | None = None
    revenue_estimate: float | None = None
    revenue_actual: float | None = None


class DividendEvent(BaseModel):
    """One cash distribution. amount is per share in `currency`. frequency is payments per
    year as declared (1, 2, 4, 12; 0 = one-time) or None if unknown. kind: regular, special
    (a one-off extra) or capital_gain (a fund's capital gains distribution)."""

    ex_date: date
    pay_date: date | None = None
    record_date: date | None = None
    declaration_date: date | None = None
    amount: float
    currency: str = "USD"
    frequency: int | None = None
    kind: str = "regular"


class ListedSymbol(BaseModel):
    """A row from an exchange symbol list."""

    symbol: str
    name: str
    type: str | None = None
    mic: str | None = None
    currency: str | None = None


@runtime_checkable
class MarketDataProvider(Protocol):
    """Anything that talks to a market data API."""

    name: str

    async def aclose(self) -> None:
        """Release resources (HTTP connections)."""
        ...


@runtime_checkable
class QuoteProvider(MarketDataProvider, Protocol):
    """Quotes, search, company profiles and metrics."""

    async def get_quote(self, symbol: str) -> Quote: ...

    async def search(self, query: str) -> list[SymbolMatch]: ...

    async def get_profile(self, symbol: str) -> CompanyProfile: ...

    async def get_metrics(self, symbol: str) -> KeyMetrics: ...


@runtime_checkable
class NewsProvider(MarketDataProvider, Protocol):
    """General market news and per-company news."""

    async def get_market_news(self) -> list[NewsItem]: ...

    async def get_company_news(self, symbol: str, start: date, end: date) -> list[NewsItem]: ...

    async def get_earnings_calendar(self, start: date, end: date, symbol: str | None = None) -> list[EarningsEvent]: ...


@runtime_checkable
class SymbolListProvider(MarketDataProvider, Protocol):
    """Lists every symbol on an exchange."""

    async def list_symbols(self, exchange: str) -> list[ListedSymbol]: ...


@runtime_checkable
class DividendProvider(MarketDataProvider, Protocol):
    """Declared and past cash dividends."""

    async def get_dividends(self, symbol: str, since: date) -> list[DividendEvent]: ...


@runtime_checkable
class CandleProvider(MarketDataProvider, Protocol):
    """Historical daily bars."""

    async def get_daily_candles(self, symbol: str, start: date, end: date) -> list[Candle]: ...
