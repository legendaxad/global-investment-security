"""Market data service and endpoints: caching, coalescing, fallback, limits, candles, scripts."""

import asyncio
from datetime import UTC, date, datetime, timedelta

import fakeredis
import httpx
import pytest
import respx
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models import PriceCandle, Stock
from app.providers.registry import build_providers
from app.scripts.load_us_stocks import load_us_stocks
from app.services import candles as candle_store
from app.services.market_data import DISCLAIMER, MarketDataService
from tests.conftest import FINNHUB, MASSIVE, add_stock

API = "/api/v1"
QUOTE_JSON = {"c": 190.5, "d": 1.5, "dp": 0.79, "h": 191.0, "l": 188.0, "o": 189.0, "pc": 189.0, "t": 1765000000}
PROFILE_JSON = {
    "name": "Apple Inc", "exchange": "NASDAQ NMS - GLOBAL MARKET", "currency": "USD", "country": "US",
    "finnhubIndustry": "Technology", "marketCapitalization": 2950000.0, "logo": "https://logo/aapl.png",
    "weburl": "https://www.apple.com/", "ipo": "1980-12-12",
}
METRICS_JSON = {"metric": {"peTTM": 31.2, "epsTTM": 6.1, "currentDividendYieldTTM": 0.5,
                           "52WeekHigh": 260.1, "52WeekLow": 164.08, "beta": 1.2}}


def quote_route(respx_mock: respx.MockRouter, symbol: str = "AAPL", **kwargs: object) -> respx.Route:
    return respx_mock.get(f"{FINNHUB}/quote", params={"symbol": symbol}).mock(**kwargs)  # type: ignore[arg-type]


def bar(day: date, close: float = 100.0) -> dict[str, float | int]:
    """A Massive daily bar, using the new 9 PM ET (previous evening) timestamp."""
    t = datetime(day.year, day.month, day.day, 2, tzinfo=UTC)
    return {"o": close - 1, "h": close + 1, "l": close - 2, "c": close, "v": 1000, "t": int(t.timestamp() * 1000)}


def weekdays(start: date, end: date) -> list[date]:
    days, d = [], start
    while d <= end:
        if d.weekday() < 5:
            days.append(d)
        d += timedelta(days=1)
    return days


# --- auth and validation ----------------------------------------------------------


@pytest.mark.parametrize(
    "path",
    ["/stocks/search?q=apple", "/stocks/AAPL", "/stocks/AAPL/quote", "/stocks/AAPL/candles?range=1M", "/market/overview"],
)
async def test_market_endpoints_require_auth(client: AsyncClient, path: str) -> None:
    resp = await client.get(API + path)
    assert resp.status_code == 401


async def test_symbol_is_uppercased_and_validated(
    client: AsyncClient, auth_headers: dict[str, str], respx_mock: respx.MockRouter
) -> None:
    route = quote_route(respx_mock, return_value=httpx.Response(200, json=QUOTE_JSON))
    resp = await client.get(f"{API}/stocks/aapl/quote", headers=auth_headers)
    assert resp.status_code == 200
    assert resp.json()["symbol"] == "AAPL"
    assert route.calls.last.request.url.params["symbol"] == "AAPL"

    for bad in ("AAPL;DROP", "AAPL%27--", "A" * 17):
        resp = await client.get(f"{API}/stocks/{bad}/quote", headers=auth_headers)
        assert resp.status_code == 422, bad
    assert route.call_count == 1


# --- quotes: response shape, cache, coalescing, stale fallback ----------------------


async def test_quote_response_and_cache_hit(
    client: AsyncClient, auth_headers: dict[str, str], respx_mock: respx.MockRouter
) -> None:
    route = quote_route(respx_mock, return_value=httpx.Response(200, json=QUOTE_JSON))
    first = (await client.get(f"{API}/stocks/AAPL/quote", headers=auth_headers)).json()
    second = (await client.get(f"{API}/stocks/AAPL/quote", headers=auth_headers)).json()

    assert route.call_count == 1
    assert first["price"] == 190.5 and first["change_pct"] == 0.79 and first["source"] == "finnhub"
    assert first["cached"] is False and second["cached"] is True
    assert first["stale"] is False and first["as_of"] == second["as_of"]
    assert first["disclaimer"] == DISCLAIMER


async def test_empty_quote_is_404(client: AsyncClient, auth_headers: dict[str, str], respx_mock: respx.MockRouter) -> None:
    route = quote_route(respx_mock, "ZZZZ", return_value=httpx.Response(200, json={"c": 0, "d": None, "dp": None, "h": 0, "l": 0, "o": 0, "pc": 0, "t": 0}))
    resp = await client.get(f"{API}/stocks/ZZZZ/quote", headers=auth_headers)
    assert resp.status_code == 404
    assert resp.json() == {"detail": "Symbol not found", "code": "symbol_not_found"}
    # "Not found" is cached briefly so junk symbols don't burn the quota.
    assert (await client.get(f"{API}/stocks/ZZZZ/quote", headers=auth_headers)).status_code == 404
    assert route.call_count == 1


async def test_coalescing_ten_concurrent_misses_one_call(
    respx_mock: respx.MockRouter, redis: fakeredis.FakeAsyncRedis, db: AsyncSession
) -> None:
    route = quote_route(respx_mock, return_value=httpx.Response(200, json=QUOTE_JSON))
    service = MarketDataService(redis, db, build_providers(redis))
    results = await asyncio.gather(*(service.get_quote("AAPL") for _ in range(10)))
    assert route.call_count == 1
    assert all(r.value.price == 190.5 for r in results)
    assert sum(not r.cached for r in results) == 1


async def test_stale_fallback_after_cache_expired(
    client: AsyncClient, auth_headers: dict[str, str], respx_mock: respx.MockRouter, redis: fakeredis.FakeAsyncRedis
) -> None:
    quote_route(respx_mock, side_effect=[httpx.Response(200, json=QUOTE_JSON)] + [httpx.Response(500)] * 3)
    fresh = await client.get(f"{API}/stocks/AAPL/quote", headers=auth_headers)
    assert fresh.json()["stale"] is False

    await redis.delete("md:v1:quote:AAPL")  # the 30s TTL ran out; the 24h copy is still there
    assert await redis.exists("md:v1:lkg:quote:AAPL")
    resp = await client.get(f"{API}/stocks/AAPL/quote", headers=auth_headers)
    assert resp.status_code == 200
    body = resp.json()
    assert body["stale"] is True and body["price"] == 190.5
    assert body["as_of"] == fresh.json()["as_of"]


async def test_provider_failure_without_cache_is_503_without_leaking(
    client: AsyncClient, auth_headers: dict[str, str], respx_mock: respx.MockRouter
) -> None:
    quote_route(respx_mock, return_value=httpx.Response(403, text="secret provider details"))
    resp = await client.get(f"{API}/stocks/AAPL/quote", headers=auth_headers)
    assert resp.status_code == 503
    assert resp.json() == {"detail": "Market data provider unavailable"}
    assert "secret" not in resp.text and "S3CRET" not in resp.text


# --- limits -------------------------------------------------------------------------


async def test_provider_limit_gives_503_with_retry_after(
    client: AsyncClient, auth_headers: dict[str, str], respx_mock: respx.MockRouter, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "FINNHUB_CALLS_PER_MINUTE", 1)
    respx_mock.get(f"{FINNHUB}/quote").mock(return_value=httpx.Response(200, json=QUOTE_JSON))
    assert (await client.get(f"{API}/stocks/AAPL/quote", headers=auth_headers)).status_code == 200
    resp = await client.get(f"{API}/stocks/MSFT/quote", headers=auth_headers)
    assert resp.status_code == 503
    assert 1 <= int(resp.headers["Retry-After"]) <= 60
    assert "S3CRET" not in resp.text


async def test_provider_429_without_cache_is_503(
    client: AsyncClient, auth_headers: dict[str, str], respx_mock: respx.MockRouter
) -> None:
    quote_route(respx_mock, return_value=httpx.Response(429, headers={"Retry-After": "30"}))
    resp = await client.get(f"{API}/stocks/AAPL/quote", headers=auth_headers)
    assert resp.status_code == 503 and resp.headers["Retry-After"] == "30"


async def test_per_user_rate_limit(
    client: AsyncClient, auth_headers: dict[str, str], respx_mock: respx.MockRouter, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "MARKET_REQUESTS_PER_MINUTE", 2)
    quote_route(respx_mock, return_value=httpx.Response(200, json=QUOTE_JSON))
    for _ in range(2):
        assert (await client.get(f"{API}/stocks/AAPL/quote", headers=auth_headers)).status_code == 200
    resp = await client.get(f"{API}/stocks/AAPL/quote", headers=auth_headers)
    assert resp.status_code == 429
    assert 1 <= int(resp.headers["Retry-After"]) <= 60


async def test_not_configured_is_503(
    client: AsyncClient, auth_headers: dict[str, str], monkeypatch: pytest.MonkeyPatch, exchanges: dict[str, int], db: AsyncSession
) -> None:
    monkeypatch.setattr(settings, "FINNHUB_API_KEY", None)
    monkeypatch.setattr(settings, "MASSIVE_API_KEY", None)
    await add_stock(db, exchanges["NASDAQ"], "AAPL", "Apple Inc")
    for path in ("/stocks/AAPL/quote", "/stocks/AAPL", "/market/overview", "/stocks/AAPL/candles?range=1M"):
        resp = await client.get(API + path, headers=auth_headers)
        assert resp.status_code == 503, path
        assert resp.json() == {"detail": "Market data provider not configured"}
    # Search still works from our own table.
    resp = await client.get(f"{API}/stocks/search?q=apple", headers=auth_headers)
    assert resp.status_code == 200 and resp.json()["results"][0]["symbol"] == "AAPL"


# --- profile + metrics ---------------------------------------------------------------


async def test_stock_detail_and_db_update(
    client: AsyncClient, auth_headers: dict[str, str], respx_mock: respx.MockRouter, exchanges: dict[str, int], db: AsyncSession
) -> None:
    await add_stock(db, exchanges["NASDAQ"], "AAPL", "APPLE INC")
    profile = respx_mock.get(f"{FINNHUB}/stock/profile2").mock(return_value=httpx.Response(200, json=PROFILE_JSON))
    metrics = respx_mock.get(f"{FINNHUB}/stock/metric").mock(return_value=httpx.Response(200, json=METRICS_JSON))

    first = await client.get(f"{API}/stocks/AAPL", headers=auth_headers)
    assert first.status_code == 200
    body = first.json()
    assert body["profile"]["market_cap"] == 2_950_000_000_000
    assert body["metrics"]["pe"] == 31.2
    assert body["cached"] is False and body["disclaimer"] == DISCLAIMER

    second = (await client.get(f"{API}/stocks/AAPL", headers=auth_headers)).json()
    assert second["cached"] is True
    assert profile.call_count == 1 and metrics.call_count == 1

    db.expire_all()
    stock = await db.scalar(select(Stock).where(Stock.symbol == "AAPL"))
    assert stock is not None
    assert stock.name == "Apple Inc" and stock.industry == "Technology"
    assert stock.logo_url == "https://logo/aapl.png" and int(stock.market_cap or 0) == 2_950_000_000_000


async def test_stock_detail_unknown_symbol_404(
    client: AsyncClient, auth_headers: dict[str, str], respx_mock: respx.MockRouter
) -> None:
    respx_mock.get(f"{FINNHUB}/stock/profile2").mock(return_value=httpx.Response(200, json={}))
    respx_mock.get(f"{FINNHUB}/stock/metric").mock(return_value=httpx.Response(200, json={"metric": {}}))
    assert (await client.get(f"{API}/stocks/NOPE", headers=auth_headers)).status_code == 404


# --- search ------------------------------------------------------------------------------


async def test_search_db_first_exact_symbol_first(
    client: AsyncClient, auth_headers: dict[str, str], respx_mock: respx.MockRouter, exchanges: dict[str, int], db: AsyncSession
) -> None:
    for sym, name in [("AAPL", "Apple Inc"), ("APLE", "Apple Hospitality REIT"), ("APP", "AppLovin Corp"), ("PAPL", "Pineapple Inc")]:
        await add_stock(db, exchanges["NASDAQ"], sym, name)
    remote = respx_mock.get(f"{FINNHUB}/search")

    body = (await client.get(f"{API}/stocks/search?q=apple", headers=auth_headers)).json()
    assert [r["symbol"] for r in body["results"]] == ["AAPL", "APLE", "PAPL"]
    assert body["results"][0]["exchange"] == "NASDAQ" and body["disclaimer"] == DISCLAIMER
    assert remote.call_count == 0  # 3 local results: no Finnhub call

    body = (await client.get(f"{API}/stocks/search?q=app", headers=auth_headers)).json()
    assert body["results"][0]["symbol"] == "APP"  # exact symbol match first


async def test_search_merges_finnhub_when_few_local(
    client: AsyncClient, auth_headers: dict[str, str], respx_mock: respx.MockRouter, exchanges: dict[str, int], db: AsyncSession
) -> None:
    await add_stock(db, exchanges["NASDAQ"], "TSLA", "Tesla Inc")
    await add_stock(db, exchanges["NASDAQ"], "TSLL", "Direxion Daily TSLA Bull 2X Shares")
    remote = respx_mock.get(f"{FINNHUB}/search").mock(
        return_value=httpx.Response(200, json={"count": 3, "result": [
            {"symbol": "TSLA", "description": "TESLA INC", "type": "Common Stock", "displaySymbol": "TSLA"},
            {"symbol": "TSLL", "description": "DIREXION TSLA BULL 2X", "type": "ETP", "displaySymbol": "TSLL"},
            {"symbol": "BAD;SYM", "description": "junk", "type": "", "displaySymbol": "BAD;SYM"},
        ]})
    )
    body = (await client.get(f"{API}/stocks/search?q=tesla", headers=auth_headers)).json()
    assert [r["symbol"] for r in body["results"]] == ["TSLA", "TSLL"]
    # Remote hits are described from our table: our name and exchange, never null.
    assert body["results"][1] == {**body["results"][1], "name": "Direxion Daily TSLA Bull 2X Shares", "exchange": "NASDAQ"}
    await client.get(f"{API}/stocks/search?q=Tesla", headers=auth_headers)
    assert remote.call_count == 1  # cached (key is case-insensitive)


async def test_search_drops_finnhub_hits_not_in_stocks_table(
    client: AsyncClient, auth_headers: dict[str, str], respx_mock: respx.MockRouter, exchanges: dict[str, int], db: AsyncSession
) -> None:
    """Live regression: OTC hits (APRU, AAPI, GAPJ) came back with exchange null."""
    await add_stock(db, exchanges["NASDAQ"], "GOOGL", "Alphabet Inc")
    gone = await add_stock(db, exchanges["NYSE"], "OLDX", "Google Old Listing")
    gone.is_active = False
    await db.commit()
    respx_mock.get(f"{FINNHUB}/search").mock(
        return_value=httpx.Response(200, json={"count": 4, "result": [
            {"symbol": "GOOGL", "description": "ALPHABET INC-CL A", "type": "Common Stock"},
            {"symbol": "GOOG", "description": "ALPHABET INC-CL C", "type": "Common Stock"},  # not loaded
            {"symbol": "GOOGLX", "description": "Google OTC thing", "type": "Common Stock"},  # OTC
            {"symbol": "OLDX", "description": "Google Old Listing", "type": "Common Stock"},  # inactive
        ]})
    )
    body = (await client.get(f"{API}/stocks/search?q=google", headers=auth_headers)).json()
    assert body["results"] == [{"symbol": "GOOGL", "name": "Alphabet Inc", "type": "Common Stock", "exchange": "NASDAQ"}]


# --- overview ---------------------------------------------------------------------------


async def test_market_overview(client: AsyncClient, auth_headers: dict[str, str], respx_mock: respx.MockRouter) -> None:
    route = respx_mock.get(f"{FINNHUB}/quote").mock(return_value=httpx.Response(200, json=QUOTE_JSON))
    body = (await client.get(f"{API}/market/overview", headers=auth_headers)).json()
    assert [i["symbol"] for i in body["items"]] == ["SPY", "QQQ", "DIA"]
    assert all(i["quote"]["price"] == 190.5 for i in body["items"])
    assert body["disclaimer"] == DISCLAIMER and body["cached"] is False
    again = (await client.get(f"{API}/market/overview", headers=auth_headers)).json()
    assert again["cached"] is True
    assert route.call_count == 3


# --- candles ----------------------------------------------------------------------------


async def test_candles_fetch_only_missing_dates_and_no_duplicates(
    respx_mock: respx.MockRouter, redis: fakeredis.FakeAsyncRedis, db: AsyncSession, exchanges: dict[str, int]
) -> None:
    stock = await add_stock(db, exchanges["NASDAQ"], "AAPL", "Apple Inc")
    today = date(2026, 12, 7)  # Monday -> last complete trading day is Fri 2026-12-04
    start = today - timedelta(days=31)
    stored_days = weekdays(start, date(2026, 12, 1))
    await candle_store.upsert_candles(
        db,
        stock.id,
        [candle_store.Candle(ts=candle_store.day_start_utc(d), open=99, high=101, low=98, close=100, volume=1000) for d in stored_days],
    )

    # Massive returns the missing days plus one overlapping day we already have.
    route = respx_mock.get(f"{MASSIVE}/v2/aggs/ticker/AAPL/range/1/day/2026-12-02/2026-12-04").mock(
        return_value=httpx.Response(200, json={"status": "OK", "results": [bar(d, 200) for d in weekdays(date(2026, 12, 1), date(2026, 12, 4))]})
    )
    provider = build_providers(redis).candles
    series = await candle_store.get_daily_candles(db, redis, provider, "AAPL", "1M", max_history_days=730, today=today)
    assert route.call_count == 1  # only 2026-12-02..2026-12-04 was requested
    days = [c.ts.date() for c in series.candles]
    assert days == sorted(days) and days[-1] == date(2026, 12, 4)
    assert len(days) == len(set(days)) == len(stored_days) + 3

    # Second run: nothing missing, no provider call, still no duplicates.
    await candle_store.get_daily_candles(db, redis, provider, "AAPL", "1M", max_history_days=730, today=today)
    assert route.call_count == 1
    # Re-inserting the same bars changes nothing.
    assert await candle_store.upsert_candles(db, stock.id, series.candles) == 0
    total = await db.scalar(select(func.count()).select_from(PriceCandle))
    assert total == len(stored_days) + 3


async def test_candles_empty_db_fetches_full_range_once(
    respx_mock: respx.MockRouter, redis: fakeredis.FakeAsyncRedis, db: AsyncSession, exchanges: dict[str, int]
) -> None:
    await add_stock(db, exchanges["NYSE"], "KO", "Coca-Cola Co")
    today = date(2026, 12, 7)
    route = respx_mock.get(url__regex=rf"{MASSIVE}/v2/aggs/ticker/KO/range/1/day/2026-11-06/2026-12-04").mock(
        return_value=httpx.Response(200, json={"status": "OK", "results": [bar(d) for d in weekdays(date(2026, 11, 6), date(2026, 12, 4))]})
    )
    provider = build_providers(redis).candles
    for _ in range(2):
        series = await candle_store.get_daily_candles(db, redis, provider, "KO", "1M", max_history_days=730, today=today)
    assert route.call_count == 1
    assert series.candles[0].ts.date() == date(2026, 11, 6) and not series.stale


async def test_candles_endpoint_stale_from_db_when_provider_fails(
    client: AsyncClient, auth_headers: dict[str, str], respx_mock: respx.MockRouter, db: AsyncSession, exchanges: dict[str, int]
) -> None:
    stock = await add_stock(db, exchanges["NASDAQ"], "AAPL", "Apple Inc")
    old_day = candle_store.us_market_today() - timedelta(days=20)
    await candle_store.upsert_candles(
        db, stock.id, [candle_store.Candle(ts=candle_store.day_start_utc(old_day), open=1, high=2, low=0.5, close=1.5, volume=10)]
    )
    respx_mock.get(url__regex=rf"{MASSIVE}/v2/aggs/.*").mock(return_value=httpx.Response(500))
    resp = await client.get(f"{API}/stocks/AAPL/candles?range=1M", headers=auth_headers)
    assert resp.status_code == 200
    body = resp.json()
    assert body["stale"] is True and len(body["candles"]) == 1 and body["interval"] == "1d"


async def test_candles_unknown_symbol_404(client: AsyncClient, auth_headers: dict[str, str], exchanges: dict[str, int]) -> None:
    resp = await client.get(f"{API}/stocks/NOPE/candles?range=1M", headers=auth_headers)
    assert resp.status_code == 404
    bad_range = await client.get(f"{API}/stocks/AAPL/candles?range=5Y", headers=auth_headers)
    assert bad_range.status_code == 422


# --- load_us_stocks -----------------------------------------------------------------


async def test_load_us_stocks_is_idempotent(
    respx_mock: respx.MockRouter, redis: fakeredis.FakeAsyncRedis, db: AsyncSession, exchanges: dict[str, int]
) -> None:
    listing = [
        {"symbol": "AAPL", "description": "APPLE INC", "type": "Common Stock", "mic": "XNAS", "currency": "USD"},
        {"symbol": "KO", "description": "COCA-COLA CO", "type": "Common Stock", "mic": "XNYS", "currency": "USD"},
        {"symbol": "QQQ", "description": "INVESCO QQQ TRUST", "type": "ETP", "mic": "XNAS", "currency": "USD"},
        {"symbol": "SPY", "description": "SPDR S&P 500", "type": "ETP", "mic": "ARCX", "currency": "USD"},
        {"symbol": "DIA", "description": "SPDR DOW JONES", "type": "ETP", "mic": "ARCX", "currency": "USD"},
        {"symbol": "IMO", "description": "IMPERIAL OIL", "type": "Common Stock", "mic": "XASE", "currency": "USD"},
        {"symbol": "CBOEX", "description": "CBOE ETF", "type": "ETP", "mic": "BATS", "currency": "USD"},
        {"symbol": "OTCX", "description": "SOME OTC", "type": "Common Stock", "mic": "OOTC", "currency": "USD"},
        {"symbol": "O", "description": "REALTY INCOME CORP", "type": "REIT", "mic": "XNYS", "currency": "USD"},
        {"symbol": "TSM", "description": "TAIWAN SEMICONDUCTOR-SP ADR", "type": "ADR", "mic": "XNYS", "currency": "USD"},
        {"symbol": "ACAH.WS", "description": "WARRANT", "type": "Equity WRT", "mic": "XNYS", "currency": "USD"},
        {"symbol": "ACAH.U", "description": "UNIT", "type": "Unit", "mic": "XNYS", "currency": "USD"},
        {"symbol": "ACAH.R", "description": "RIGHT", "type": "Right", "mic": "XNAS", "currency": "USD"},
        {"symbol": "PSA-PA", "description": "PREFERRED", "type": "Preference", "mic": "XNYS", "currency": "USD"},
        {"symbol": "BAD SYM", "description": "BAD", "type": "Common Stock", "mic": "XNAS", "currency": "USD"},
    ]
    route = respx_mock.get(f"{FINNHUB}/stock/symbol", params={"exchange": "US"}).mock(
        return_value=httpx.Response(200, json=listing)
    )
    provider = build_providers(redis).symbols
    assert provider is not None

    first = await load_us_stocks(db, provider)
    assert (first.received, first.upserted, first.inserted) == (15, 8, 8)
    assert first.skipped_type == 4 and first.skipped_invalid_symbol == 1  # warrant, unit, right, preferred
    assert dict(first.skipped_exchange) == {"BATS": 1, "OOTC": 1}

    second = await load_us_stocks(db, provider)
    assert (second.upserted, second.inserted) == (8, 0)
    assert route.call_count == 2

    rows = (await db.execute(select(Stock.symbol, Stock.asset_type, Stock.exchange_id).order_by(Stock.symbol))).all()
    nyse, nasdaq = exchanges["NYSE"], exchanges["NASDAQ"]
    assert rows == [
        ("AAPL", "Common Stock", nasdaq), ("DIA", "ETP", nyse), ("IMO", "Common Stock", nyse), ("KO", "Common Stock", nyse),
        ("O", "REIT", nyse), ("QQQ", "ETP", nasdaq), ("SPY", "ETP", nyse), ("TSM", "ADR", nyse),
    ]


async def test_search_ranks_name_prefix_before_substring(
    client: AsyncClient, auth_headers: dict[str, str], exchanges: dict[str, int], db: AsyncSession
) -> None:
    """Live regression: 'MAUI LAND & PINEAPPLE' was ranked above 'APPLE INC'."""
    await add_stock(db, exchanges["NYSE"], "MLP", "MAUI LAND & PINEAPPLE CO")
    await add_stock(db, exchanges["NYSE"], "PTIV", "Pineapple Financial Inc")
    await add_stock(db, exchanges["NASDAQ"], "AAPL", "APPLE INC")
    await add_stock(db, exchanges["NYSE"], "APLE", "Apple Hospitality REIT Inc")
    body = (await client.get(f"{API}/stocks/search?q=apple", headers=auth_headers)).json()
    symbols = [r["symbol"] for r in body["results"]]
    assert symbols[:2] == ["AAPL", "APLE"]  # names starting with "apple" first
    assert set(symbols[2:]) == {"MLP", "PTIV"}  # "...pineapple..." after
