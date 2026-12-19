"""Massive (formerly Polygon.io) client: daily aggregate bars for chart history, and cash dividends.

Endpoints: GET {MASSIVE_BASE_URL}/v2/aggs/ticker/{ticker}/range/1/day/{from}/{to}
               ?adjusted=true&sort=asc&limit=50000
           GET {MASSIVE_BASE_URL}/v3/reference/dividends?ticker={ticker}&ex_dividend_date.gte={since}
The key is sent as "Authorization: Bearer <key>", not as ?apiKey=, so URLs never contain it.
"""

from datetime import UTC, date, datetime, timedelta
from typing import Any

import httpx

from app.core.provider_limiter import ProviderLimiter
from app.providers.base import Candle, DividendEvent
from app.providers.errors import ProviderError
from app.providers.http import ProviderHttp, logger

NAME = "massive"
OK_STATUSES = {"OK", "DELAYED"}


def trading_date(epoch_ms: int) -> date:
    """Return the trading date of a daily bar from its start timestamp.

    Massive's daily bars used to start at 00:00 America/New_York on the trading date. From
    December 2026 they start at 21:00 ET on the evening *before* (when the overnight session
    opens). Both fall within 12 hours before 12:00 UTC of the trading date, so adding 12
    hours and taking the UTC date gives the right day under either rule, without time-zone data.
    """
    return (datetime.fromtimestamp(epoch_ms / 1000, UTC) + timedelta(hours=12)).date()


def day_start_utc(day: date) -> datetime:
    """The canonical ts for a daily candle: the trading date at 00:00 UTC."""
    return datetime(day.year, day.month, day.day, tzinfo=UTC)


def parse_aggregates(data: dict[str, Any]) -> list[Candle]:
    """Turn an aggregates response into daily candles, oldest first, one per date."""
    status = data.get("status")
    if status not in OK_STATUSES:
        raise ProviderError(NAME, f"unexpected status {status!r}")
    by_day: dict[date, Candle] = {}
    for bar in data.get("results") or []:
        try:
            day = trading_date(int(bar["t"]))
            by_day[day] = Candle(
                ts=day_start_utc(day),
                open=float(bar["o"]),
                high=float(bar["h"]),
                low=float(bar["l"]),
                close=float(bar["c"]),
                volume=int(bar.get("v") or 0),
            )
        except (KeyError, TypeError, ValueError):
            continue  # skip malformed bars rather than fail the whole series
    return [by_day[d] for d in sorted(by_day)]


# Massive's dividend_type: CD regular cash, SC special cash, LT/ST long/short-term capital gains.
DIVIDEND_KINDS = {"CD": "regular", "SC": "special", "LT": "capital_gain", "ST": "capital_gain"}
DIVIDEND_FREQUENCIES = {0, 1, 2, 4, 12, 24, 52}
DIVIDEND_PAGE_LIMIT = 1000


def _day(value: Any) -> date | None:
    try:
        return date.fromisoformat(value) if isinstance(value, str) and value else None
    except ValueError:
        return None


def parse_dividends(data: Any) -> list[DividendEvent]:
    """Turn a /v3/reference/dividends response into events, newest ex-date first.

    Rows without an ex-date or a positive amount are skipped, and so is a repeat of the same
    ex-date and kind (Massive sometimes lists a correction next to the original).
    """
    if not isinstance(data, dict) or data.get("status") not in OK_STATUSES:
        raise ProviderError(NAME, "unexpected dividends response")
    seen: dict[tuple[date, str], DividendEvent] = {}
    for row in data.get("results") or []:
        if not isinstance(row, dict):
            continue
        ex_date = _day(row.get("ex_dividend_date"))
        amount = row.get("cash_amount")
        if ex_date is None or isinstance(amount, bool) or not isinstance(amount, (int, float)) or amount <= 0:
            continue
        frequency = row.get("frequency")
        currency = row.get("currency")
        event = DividendEvent(
            ex_date=ex_date,
            pay_date=_day(row.get("pay_date")),
            record_date=_day(row.get("record_date")),
            declaration_date=_day(row.get("declaration_date")),
            amount=float(amount),
            currency=currency if isinstance(currency, str) and len(currency) == 3 else "USD",
            frequency=frequency if isinstance(frequency, int) and frequency in DIVIDEND_FREQUENCIES else None,
            kind=DIVIDEND_KINDS.get(str(row.get("dividend_type")), "regular"),
        )
        seen.setdefault((ex_date, event.kind), event)
    return sorted(seen.values(), key=lambda e: e.ex_date, reverse=True)


class MassiveProvider:
    """Async Massive client. Implements CandleProvider and DividendProvider."""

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
        self.http = ProviderHttp(
            NAME,
            client,
            limiter,
            auth_headers={"Authorization": f"Bearer {api_key}"},
            secret=api_key,
            max_wait=max_wait,
            retries=retries,
            backoff=backoff,
        )

    async def aclose(self) -> None:
        """The HTTP client is shared and closed at app shutdown."""

    async def get_daily_candles(self, symbol: str, start: date, end: date) -> list[Candle]:
        """Daily split-adjusted bars from start to end (both inclusive)."""
        path = f"/v2/aggs/ticker/{symbol}/range/1/day/{start.isoformat()}/{end.isoformat()}"
        data = await self.http.get_json(
            path, {"adjusted": "true", "sort": "asc", "limit": 50000}, symbol=symbol
        )
        if not isinstance(data, dict):
            raise ProviderError(NAME, "unexpected response format")
        if data.get("next_url"):
            # ~250 bars a year, so one page covers our 2-year range; note it if not.
            logger.warning("massive aggregates for %s were paginated; extra pages ignored", symbol)
        return parse_aggregates(data)

    async def get_dividends(self, symbol: str, since: date) -> list[DividendEvent]:
        """Cash dividends with an ex-date on or after `since` (declared future ones included),
        newest first. A symbol that never paid gives an empty list, not an error."""
        data = await self.http.get_json(
            "/v3/reference/dividends",
            {
                "ticker": symbol,
                "ex_dividend_date.gte": since.isoformat(),
                "order": "desc",
                "sort": "ex_dividend_date",
                "limit": DIVIDEND_PAGE_LIMIT,
            },
            symbol=symbol,
        )
        if isinstance(data, dict) and data.get("next_url"):
            logger.warning("massive dividends for %s were paginated; extra pages ignored", symbol)
        return parse_dividends(data)
