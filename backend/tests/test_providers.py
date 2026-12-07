"""Provider clients, normalisation, retries, the limiter and log redaction. HTTP is mocked."""

import logging
from datetime import UTC, date, datetime

import fakeredis
import httpx
import pytest
import respx

from app.core.config import settings
from app.core.provider_limiter import ProviderLimiter
from app.providers.errors import ProviderError, ProviderRateLimited, SymbolNotFound
from app.providers.finnhub import FinnhubProvider, parse_metrics, parse_profile, parse_quote
from app.providers.http import get_http_client, redact
from app.providers.massive import MassiveProvider, parse_aggregates, trading_date
from tests.conftest import FINNHUB, MASSIVE

FINNHUB_KEY = "test-finnhub-key-S3CRET-1234"
MASSIVE_KEY = "test-massive-key-S3CRET-5678"


@pytest.fixture
def limiter(redis: fakeredis.FakeAsyncRedis) -> ProviderLimiter:
    return ProviderLimiter(redis, {"finnhub": 50, "massive": 4})


@pytest.fixture
def finnhub(limiter: ProviderLimiter) -> FinnhubProvider:
    return FinnhubProvider(FINNHUB_KEY, get_http_client("finnhub", FINNHUB), limiter, max_wait=0, backoff=0)


@pytest.fixture
def massive(limiter: ProviderLimiter) -> MassiveProvider:
    return MassiveProvider(MASSIVE_KEY, get_http_client("massive", MASSIVE), limiter, max_wait=0, backoff=0)


# --- Finnhub normalisation ----------------------------------------------------


def test_parse_quote() -> None:
    q = parse_quote("AAPL", {"c": 190.5, "d": 1.5, "dp": 0.79, "h": 191, "l": 188, "o": 189, "pc": 189, "t": 1765000000})
    assert q.price == 190.5 and q.change == 1.5 and q.change_pct == 0.79
    assert q.prev_close == 189 and q.source == "finnhub" and q.delayed is True
    assert q.ts == datetime.fromtimestamp(1765000000, UTC)


def test_parse_empty_quote_is_not_found() -> None:
    with pytest.raises(SymbolNotFound):
        parse_quote("NOPE", {"c": 0, "d": None, "dp": None, "h": 0, "l": 0, "o": 0, "pc": 0, "t": 0})


def test_parse_profile_converts_market_cap_from_millions() -> None:
    p = parse_profile(
        "AAPL",
        {
            "name": "Apple Inc", "exchange": "NASDAQ NMS - GLOBAL MARKET", "currency": "USD",
            "country": "US", "finnhubIndustry": "Technology", "marketCapitalization": 2950000.5,
            "logo": "https://logo/aapl.png", "weburl": "https://www.apple.com/", "ipo": "1980-12-12",
        },
    )
    assert p.market_cap == pytest.approx(2_950_000_500_000)
    assert p.industry == "Technology" and p.ipo_date == date(1980, 12, 12)
    assert p.logo_url == "https://logo/aapl.png" and p.website == "https://www.apple.com/"
    with pytest.raises(SymbolNotFound):
        parse_profile("NOPE", {})


def test_parse_metrics() -> None:
    m = parse_metrics(
        {"metric": {"peTTM": 31.2, "epsTTM": 6.1, "currentDividendYieldTTM": 0.5,
                    "52WeekHigh": 260.1, "52WeekLow": 164.08, "beta": 1.2}}
    )
    assert (m.pe, m.eps, m.dividend_yield, m.week52_high, m.week52_low, m.beta) == (31.2, 6.1, 0.5, 260.1, 164.08, 1.2)
    # Fallback keys, and empty metrics for ETFs
    assert parse_metrics({"metric": {"peBasicExclExtraTTM": 20}}).pe == 20
    assert parse_metrics({"metric": {}}).pe is None


async def test_finnhub_sends_key_in_header_only(respx_mock: respx.MockRouter, finnhub: FinnhubProvider) -> None:
    route = respx_mock.get(f"{FINNHUB}/quote").mock(return_value=httpx.Response(200, json={"c": 10, "t": 1}))
    await finnhub.get_quote("AAPL")
    request = route.calls.last.request
    assert request.headers["X-Finnhub-Token"] == FINNHUB_KEY
    assert FINNHUB_KEY not in str(request.url)
    assert request.url.params["symbol"] == "AAPL"


# --- Massive ------------------------------------------------------------------


def test_massive_trading_date_handles_both_timestamp_conventions() -> None:
    # 2025-01-02 00:00 America/New_York (old convention) = 05:00 UTC
    assert trading_date(int(datetime(2025, 1, 2, 5, tzinfo=UTC).timestamp() * 1000)) == date(2025, 1, 2)
    # 9 PM ET the evening before (new convention, EST) = 02:00 UTC on the trading date
    assert trading_date(int(datetime(2026, 12, 8, 2, tzinfo=UTC).timestamp() * 1000)) == date(2026, 12, 8)
    # Summer (EDT): midnight ET = 04:00 UTC, 9 PM ET the day before = 01:00 UTC
    assert trading_date(int(datetime(2026, 7, 1, 4, tzinfo=UTC).timestamp() * 1000)) == date(2026, 7, 1)
    assert trading_date(int(datetime(2026, 7, 1, 1, tzinfo=UTC).timestamp() * 1000)) == date(2026, 7, 1)


def test_parse_massive_aggregates() -> None:
    data = {
        "ticker": "AAPL", "status": "OK", "resultsCount": 2, "adjusted": True,
        "results": [
            {"o": 74.06, "h": 75.15, "l": 73.7975, "c": 75.0875, "v": 135647456, "vw": 74.6, "n": 1, "t": 1577941200000},
            {"o": 74.2875, "h": 75.145, "l": 74.125, "c": 74.3575, "v": 146535512.0, "t": 1578027600000},
            {"o": "bad"},  # malformed bars are skipped
        ],
    }
    candles = parse_aggregates(data)
    assert [c.ts for c in candles] == [datetime(2020, 1, 2, tzinfo=UTC), datetime(2020, 1, 3, tzinfo=UTC)]
    assert candles[0].open == 74.06 and candles[0].close == 75.0875 and candles[0].volume == 135647456
    assert parse_aggregates({"status": "OK", "resultsCount": 0}) == []
    with pytest.raises(ProviderError):
        parse_aggregates({"status": "ERROR", "error": "bad"})


async def test_massive_request_shape(respx_mock: respx.MockRouter, massive: MassiveProvider) -> None:
    route = respx_mock.get(f"{MASSIVE}/v2/aggs/ticker/AAPL/range/1/day/2025-01-01/2025-01-31").mock(
        return_value=httpx.Response(200, json={"status": "OK", "results": []})
    )
    assert await massive.get_daily_candles("AAPL", date(2025, 1, 1), date(2025, 1, 31)) == []
    request = route.calls.last.request
    assert request.headers["Authorization"] == f"Bearer {MASSIVE_KEY}"
    assert MASSIVE_KEY not in str(request.url)
    assert request.url.params["adjusted"] == "true" and request.url.params["sort"] == "asc"


# --- retries and error mapping --------------------------------------------------


async def test_retries_on_5xx_then_succeeds(respx_mock: respx.MockRouter, finnhub: FinnhubProvider) -> None:
    route = respx_mock.get(f"{FINNHUB}/quote").mock(
        side_effect=[httpx.Response(502), httpx.Response(503), httpx.Response(200, json={"c": 5, "t": 1})]
    )
    assert (await finnhub.get_quote("AAPL")).price == 5
    assert route.call_count == 3


async def test_retries_on_timeout_and_gives_up(respx_mock: respx.MockRouter, finnhub: FinnhubProvider) -> None:
    route = respx_mock.get(f"{FINNHUB}/quote").mock(side_effect=httpx.ReadTimeout("timed out"))
    with pytest.raises(ProviderError):
        await finnhub.get_quote("AAPL")
    assert route.call_count == 3  # 1 try + 2 retries


async def test_no_retry_on_4xx(respx_mock: respx.MockRouter, finnhub: FinnhubProvider) -> None:
    route = respx_mock.get(f"{FINNHUB}/stock/profile2").mock(return_value=httpx.Response(403, text="premium only"))
    with pytest.raises(ProviderError):
        await finnhub.get_profile("AAPL")
    assert route.call_count == 1


async def test_429_maps_to_rate_limited(respx_mock: respx.MockRouter, finnhub: FinnhubProvider) -> None:
    route = respx_mock.get(f"{FINNHUB}/quote").mock(return_value=httpx.Response(429, headers={"Retry-After": "17"}))
    with pytest.raises(ProviderRateLimited) as info:
        await finnhub.get_quote("AAPL")
    assert info.value.retry_after == 17
    assert route.call_count == 1


# --- limiter --------------------------------------------------------------------


async def test_limiter_blocks_over_limit(redis: fakeredis.FakeAsyncRedis) -> None:
    limiter = ProviderLimiter(redis, {"massive": 4})
    for _ in range(4):
        assert await limiter.try_acquire("massive") == 0
    wait_ms = await limiter.try_acquire("massive")
    assert 0 < wait_ms <= 60_000
    with pytest.raises(ProviderRateLimited) as info:
        await limiter.acquire("massive", max_wait=0)
    assert 1 <= info.value.retry_after <= 60
    # A rejected attempt does not use up a slot.
    assert await redis.zcard("provider_limit:massive") == 4


async def test_limiter_is_shared_between_instances(redis: fakeredis.FakeAsyncRedis) -> None:
    """Two limiter objects (think: two app processes) share one budget via Redis."""
    a, b = ProviderLimiter(redis, {"finnhub": 2}), ProviderLimiter(redis, {"finnhub": 2})
    assert await a.try_acquire("finnhub") == 0
    assert await b.try_acquire("finnhub") == 0
    assert await a.try_acquire("finnhub") > 0
    assert await b.try_acquire("finnhub") > 0


async def test_provider_stops_when_limiter_is_full(
    respx_mock: respx.MockRouter, redis: fakeredis.FakeAsyncRedis
) -> None:
    limiter = ProviderLimiter(redis, {"finnhub": 1})
    provider = FinnhubProvider(FINNHUB_KEY, get_http_client("finnhub", FINNHUB), limiter, max_wait=0)
    route = respx_mock.get(f"{FINNHUB}/quote").mock(return_value=httpx.Response(200, json={"c": 1, "t": 1}))
    await provider.get_quote("AAPL")
    with pytest.raises(ProviderRateLimited):
        await provider.get_quote("MSFT")
    assert route.call_count == 1


# --- keys never logged ----------------------------------------------------------


def test_redact() -> None:
    assert redact(f"https://x/y?apiKey={MASSIVE_KEY}&a=1") == "https://x/y?apiKey=***&a=1"
    assert redact(f"failed for {FINNHUB_KEY}", FINNHUB_KEY) == "failed for ***"
    assert redact("https://x/y?token=abc") == "https://x/y?token=***"


async def test_api_keys_never_logged(
    respx_mock: respx.MockRouter,
    finnhub: FinnhubProvider,
    massive: MassiveProvider,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)  # every logger, including httpx and httpcore
    respx_mock.get(f"{FINNHUB}/quote").mock(
        side_effect=[httpx.Response(500), httpx.ConnectTimeout(f"timeout token={FINNHUB_KEY}"), httpx.Response(200, json={"c": 1, "t": 1})]
    )
    respx_mock.get(f"{FINNHUB}/stock/profile2").mock(return_value=httpx.Response(401, text=f"bad key {FINNHUB_KEY}"))
    respx_mock.get(url__regex=rf"{MASSIVE}/v2/aggs/.*").mock(
        side_effect=[httpx.Response(503), httpx.Response(403, json={"status": "NOT_AUTHORIZED"})]
    )

    await finnhub.get_quote("AAPL")
    with pytest.raises(ProviderError):
        await finnhub.get_profile("AAPL")
    with pytest.raises(ProviderError):
        await massive.get_daily_candles("AAPL", date(2025, 1, 1), date(2025, 1, 31))

    assert caplog.records, "expected provider log output"
    assert FINNHUB_KEY not in caplog.text
    assert MASSIVE_KEY not in caplog.text
    assert settings.FINNHUB_API_KEY is not None
    assert settings.FINNHUB_API_KEY.get_secret_value() not in caplog.text


# --- redirects (Finnhub serves big files from a signed static URL) ------------------------

SIGNED = "https://static2.finnhub.io/file/privatedatany2/exchange/USf.json?Authorization=3_SIGNED_TOKEN_abc"


async def test_symbol_list_follows_signed_redirect_without_key(
    respx_mock: respx.MockRouter, finnhub: FinnhubProvider, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    respx_mock.get(f"{FINNHUB}/stock/symbol").mock(
        return_value=httpx.Response(302, headers={"Location": SIGNED}, text=f'<a href="{SIGNED}">Found</a>.')
    )
    static = respx_mock.get(url__startswith="https://static2.finnhub.io/").mock(
        return_value=httpx.Response(200, json=[{"symbol": "AAPL", "description": "APPLE INC", "type": "Common Stock", "mic": "XNAS"}])
    )
    listed = await finnhub.list_symbols("US")
    assert [s.symbol for s in listed] == ["AAPL"]
    followed = static.calls.last.request
    assert "X-Finnhub-Token" not in followed.headers  # our key is never sent to the file host
    assert "3_SIGNED_TOKEN_abc" not in caplog.text and FINNHUB_KEY not in caplog.text


@pytest.mark.parametrize(
    "location",
    ["https://evil.example.com/USf.json", "http://static2.finnhub.io/USf.json", "https://finnhub.io.evil.com/x"],
)
async def test_redirect_to_other_hosts_is_refused(
    respx_mock: respx.MockRouter, finnhub: FinnhubProvider, location: str
) -> None:
    respx_mock.get(f"{FINNHUB}/stock/symbol").mock(return_value=httpx.Response(302, headers={"Location": location}))
    other = respx_mock.get(url__regex=r".*USf\.json|.*/x$").mock(return_value=httpx.Response(200, json=[]))
    with pytest.raises(ProviderError):
        await finnhub.list_symbols("US")
    assert other.call_count == 0


async def test_massive_does_not_follow_redirects(respx_mock: respx.MockRouter, massive: MassiveProvider) -> None:
    respx_mock.get(url__regex=rf"{MASSIVE}/v2/aggs/.*").mock(
        return_value=httpx.Response(301, headers={"Location": "https://api.massive.com/elsewhere"})
    )
    with pytest.raises(ProviderError):
        await massive.get_daily_candles("AAPL", date(2025, 1, 1), date(2025, 1, 31))


def test_redact_signed_authorization_param() -> None:
    assert "SIGNED" not in redact(SIGNED)
