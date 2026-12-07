"""Massive (formerly Polygon.io) client: daily aggregate bars for chart history.

Endpoint: GET {MASSIVE_BASE_URL}/v2/aggs/ticker/{ticker}/range/1/day/{from}/{to}
          ?adjusted=true&sort=asc&limit=50000
The key is sent as "Authorization: Bearer <key>", not as ?apiKey=, so URLs never contain it.
"""

from datetime import UTC, date, datetime, timedelta
from typing import Any

import httpx

from app.core.provider_limiter import ProviderLimiter
from app.providers.base import Candle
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


class MassiveProvider:
    """Async Massive client. Implements CandleProvider."""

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
