"""Finnhub client (free plan): quote, search, profile2, metrics, news and the US symbol list.

/stock/candle is premium on the free plan, so candles come from Massive instead. So are
/stock/dividend and /stock/dividend2 (HTTP 403): dividend dates come from Massive, and only
the annual totals, yield, growth and payout ratio from /stock/metric.
"""

from datetime import UTC, date, datetime
from typing import Any

import httpx

from app.core.provider_limiter import ProviderLimiter
from app.providers.base import (
    CompanyProfile,
    EarningsEvent,
    KeyMetrics,
    ListedSymbol,
    NewsItem,
    Quote,
    SymbolMatch,
)
from app.providers.errors import ProviderError, SymbolNotFound
from app.providers.http import ProviderHttp

NAME = "finnhub"


def _num(value: Any) -> float | None:
    """Return a float, or None for missing / non-numeric values."""
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _first(data: dict[str, Any], *keys: str) -> float | None:
    """Return the first numeric value found among keys."""
    for key in keys:
        value = _num(data.get(key))
        if value is not None:
            return value
    return None


def _parse_date(value: Any) -> date | None:
    try:
        return date.fromisoformat(value) if value else None
    except (TypeError, ValueError):
        return None


def parse_quote(symbol: str, data: dict[str, Any]) -> Quote:
    """Normalise /quote. Finnhub returns all zeros for unknown symbols."""
    price = _num(data.get("c"))
    if not price:
        raise SymbolNotFound(symbol)
    ts = data.get("t")
    return Quote(
        symbol=symbol,
        price=price,
        change=_num(data.get("d")),
        change_pct=_num(data.get("dp")),
        high=_num(data.get("h")),
        low=_num(data.get("l")),
        open=_num(data.get("o")),
        prev_close=_num(data.get("pc")),
        ts=datetime.fromtimestamp(ts, UTC) if ts else None,
        delayed=True,
        source=NAME,
    )


def parse_profile(symbol: str, data: dict[str, Any]) -> CompanyProfile:
    """Normalise /stock/profile2. marketCapitalization is in millions; convert it."""
    if not data or not data.get("name"):
        raise SymbolNotFound(symbol)
    cap_millions = _num(data.get("marketCapitalization"))
    return CompanyProfile(
        symbol=symbol,
        name=data["name"],
        exchange=data.get("exchange") or None,
        currency=data.get("currency") or None,
        country=data.get("country") or None,
        industry=data.get("finnhubIndustry") or None,
        market_cap=cap_millions * 1_000_000 if cap_millions is not None else None,
        logo_url=data.get("logo") or None,
        website=data.get("weburl") or None,
        ipo_date=_parse_date(data.get("ipo")),
    )


def parse_metrics(data: dict[str, Any]) -> KeyMetrics:
    """Normalise /stock/metric?metric=all. Missing values become None (common for ETFs)."""
    m = data.get("metric") or {}
    return KeyMetrics(
        pe=_first(m, "peTTM", "peBasicExclExtraTTM", "peExclExtraTTM"),
        eps=_first(m, "epsTTM", "epsBasicExclExtraItemsTTM", "epsExclExtraItemsTTM"),
        dividend_yield=_first(m, "currentDividendYieldTTM", "dividendYieldIndicatedAnnual"),
        dividend_per_share=_first(m, "dividendIndicatedAnnual", "dividendPerShareAnnual", "dividendPerShareTTM"),
        dividend_growth_5y=_first(m, "dividendGrowthRate5Y"),
        payout_ratio=_first(m, "payoutRatioTTM", "payoutRatioAnnual"),
        week52_high=_first(m, "52WeekHigh"),
        week52_low=_first(m, "52WeekLow"),
        beta=_first(m, "beta"),
    )


MAX_HEADLINE = 300
MAX_SUMMARY = 600


def parse_news(data: Any) -> list[NewsItem]:
    """Normalise /news and /company-news, newest first. Items without an http(s) URL,
    a headline or a timestamp are dropped; duplicates (same id) are kept once."""
    if not isinstance(data, list):
        raise ProviderError(NAME, "unexpected news format")
    items: dict[int, NewsItem] = {}
    for raw in data:
        if not isinstance(raw, dict):
            continue
        url = raw.get("url")
        headline = (raw.get("headline") or "").strip()
        ts, news_id = raw.get("datetime"), raw.get("id")
        if not (isinstance(url, str) and url.startswith(("https://", "http://"))) or not headline:
            continue
        if not isinstance(ts, (int, float)) or isinstance(ts, bool) or ts <= 0 or not isinstance(news_id, int):
            continue
        summary = (raw.get("summary") or "").strip()
        items[news_id] = NewsItem(
            id=news_id,
            headline=headline[:MAX_HEADLINE],
            summary=summary[:MAX_SUMMARY] or None,
            source=(raw.get("source") or "").strip()[:100] or None,
            url=url[:1000],
            published_at=datetime.fromtimestamp(ts, UTC),
            related=(raw.get("related") or "").strip()[:100] or None,
        )
    return sorted(items.values(), key=lambda n: n.published_at, reverse=True)


EARNINGS_HOURS = {"bmo", "amc", "dmh"}


def parse_earnings(data: Any) -> list[EarningsEvent]:
    """Normalise /calendar/earnings, sorted by date then symbol. Bad rows are skipped."""
    rows = _as_dict(data).get("earningsCalendar") or []
    events: list[EarningsEvent] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        day, symbol = _parse_date(row.get("date")), (row.get("symbol") or "").strip().upper()
        if day is None or not symbol or len(symbol) > 16:
            continue
        hour = row.get("hour") if row.get("hour") in EARNINGS_HOURS else None
        quarter, year = row.get("quarter"), row.get("year")
        events.append(
            EarningsEvent(
                symbol=symbol,
                date=day,
                hour=hour,
                quarter=quarter if isinstance(quarter, int) and 1 <= quarter <= 4 else None,
                year=year if isinstance(year, int) else None,
                eps_estimate=_num(row.get("epsEstimate")),
                eps_actual=_num(row.get("epsActual")),
                revenue_estimate=_num(row.get("revenueEstimate")),
                revenue_actual=_num(row.get("revenueActual")),
            )
        )
    return sorted(events, key=lambda e: (e.date, e.symbol))


class FinnhubProvider:
    """Async Finnhub client. Implements QuoteProvider, NewsProvider and SymbolListProvider."""

    name = NAME

    def __init__(
        self,
        api_key: str,
        client: httpx.AsyncClient,
        limiter: ProviderLimiter,
        *,
        max_wait: float = 5.0,
        retries: int = 2,
        backoff: float = 0.5,
    ) -> None:
        # The key travels in a header, never in the URL, so it cannot end up in URL logs.
        self.http = ProviderHttp(
            NAME,
            client,
            limiter,
            auth_headers={"X-Finnhub-Token": api_key},
            # Large files (e.g. /stock/symbol?exchange=US) redirect to a signed URL on
            # static*.finnhub.io; that one hop is followed without our key.
            redirect_hosts=("finnhub.io",),
            secret=api_key,
            max_wait=max_wait,
            retries=retries,
            backoff=backoff,
        )

    async def aclose(self) -> None:
        """The HTTP client is shared and closed at app shutdown."""

    async def get_quote(self, symbol: str) -> Quote:
        data = await self.http.get_json("/quote", {"symbol": symbol}, symbol=symbol)
        return parse_quote(symbol, _as_dict(data))

    async def search(self, query: str) -> list[SymbolMatch]:
        data = _as_dict(await self.http.get_json("/search", {"q": query, "exchange": "US"}))
        matches: list[SymbolMatch] = []
        for item in data.get("result") or []:
            symbol = item.get("symbol") or item.get("displaySymbol")
            if not symbol:
                continue
            matches.append(
                SymbolMatch(
                    symbol=symbol,
                    name=item.get("description") or symbol,
                    type=item.get("type") or None,
                    exchange=None,
                )
            )
        return matches

    async def get_profile(self, symbol: str) -> CompanyProfile:
        data = await self.http.get_json("/stock/profile2", {"symbol": symbol}, symbol=symbol)
        return parse_profile(symbol, _as_dict(data))

    async def get_metrics(self, symbol: str) -> KeyMetrics:
        data = await self.http.get_json("/stock/metric", {"symbol": symbol, "metric": "all"}, symbol=symbol)
        return parse_metrics(_as_dict(data))

    async def get_market_news(self) -> list[NewsItem]:
        return parse_news(await self.http.get_json("/news", {"category": "general"}))

    async def get_company_news(self, symbol: str, start: date, end: date) -> list[NewsItem]:
        data = await self.http.get_json(
            "/company-news",
            {"symbol": symbol, "from": start.isoformat(), "to": end.isoformat()},
            symbol=symbol,
        )
        return parse_news(data)

    async def get_earnings_calendar(self, start: date, end: date, symbol: str | None = None) -> list[EarningsEvent]:
        params = {"from": start.isoformat(), "to": end.isoformat()}
        if symbol:
            params["symbol"] = symbol
        return parse_earnings(await self.http.get_json("/calendar/earnings", params, symbol=symbol))

    async def list_symbols(self, exchange: str) -> list[ListedSymbol]:
        data = await self.http.get_json("/stock/symbol", {"exchange": exchange})
        if not isinstance(data, list):
            raise ProviderError(NAME, "unexpected symbol list format")
        return [
            ListedSymbol(
                symbol=item.get("symbol") or "",
                name=item.get("description") or "",
                type=item.get("type") or None,
                mic=item.get("mic") or None,
                currency=item.get("currency") or None,
            )
            for item in data
            if item.get("symbol")
        ]


def _as_dict(data: Any) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise ProviderError(NAME, "unexpected response format")
    return data
