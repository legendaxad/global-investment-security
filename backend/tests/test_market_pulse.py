"""Dashboard heatmap, top movers and news (market-wide and per company)."""

from decimal import Decimal

import fakeredis
import httpx
import respx
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.providers.base import Quote
from app.providers.finnhub import parse_news
from app.services.heatmap_universe import HEATMAP_STOCKS
from app.services.market_data import DISCLAIMER, HeatmapItem, pick_movers
from tests.conftest import FINNHUB, add_stock

API = "/api/v1"
SYMBOLS = [s.symbol for s in HEATMAP_STOCKS]


def quote_for(pct: float) -> dict[str, float | int]:
    return {"c": 100.0 + pct, "d": pct, "dp": pct, "h": 101.0, "l": 99.0, "o": 100.0, "pc": 100.0, "t": 1765000000}


def mock_quotes(respx_mock: respx.MockRouter, fail: set[str] = frozenset()) -> respx.Route:  # type: ignore[assignment]
    """Each symbol moves by (its index - 10) %, so the order of movers is known."""

    def respond(request: httpx.Request) -> httpx.Response:
        symbol = request.url.params["symbol"]
        if symbol in fail:
            return httpx.Response(500)
        return httpx.Response(200, json=quote_for(float(SYMBOLS.index(symbol) - 10)))

    return respx_mock.get(f"{FINNHUB}/quote").mock(side_effect=respond)


def news(n: int, ts: int, url: str = "https://example.com/a", **extra: object) -> dict[str, object]:
    return {"id": n, "headline": f"Headline {n}", "summary": "Sum", "source": "Reuters",
            "url": url, "datetime": ts, "related": "AAPL", "image": "", "category": "company", **extra}


# --- movers ------------------------------------------------------------------------------


def _item(symbol: str, pct: float | None) -> HeatmapItem:
    quote = None if pct is None else Quote(symbol=symbol, price=1, change_pct=pct, source="t")
    return HeatmapItem(symbol=symbol, name=symbol, sector="X", market_cap=1, quote=quote)


def test_pick_movers_orders_and_excludes_flat_and_missing() -> None:
    items = [_item("A", 2.0), _item("B", -3.0), _item("C", 0.0), _item("D", None), _item("E", 5.0), _item("F", -0.5)]
    gainers, losers = pick_movers(items, count=5)
    assert [i.symbol for i in gainers] == ["E", "A"]
    assert [i.symbol for i in losers] == ["B", "F"]


# --- heatmap endpoint ----------------------------------------------------------------------


async def test_heatmap_requires_auth(client: AsyncClient) -> None:
    assert (await client.get(f"{API}/market/heatmap")).status_code == 401


async def test_heatmap_tiles_movers_and_cache(
    client: AsyncClient, auth_headers: dict[str, str], respx_mock: respx.MockRouter, db: AsyncSession,
    exchanges: dict[str, int],
) -> None:
    stock = await add_stock(db, exchanges["NASDAQ"], "AAPL", "Apple Inc")
    stock.market_cap = Decimal("1234000000000")
    await db.commit()
    route = mock_quotes(respx_mock)

    body = (await client.get(f"{API}/market/heatmap", headers=auth_headers)).json()
    assert [i["symbol"] for i in body["items"]] == SYMBOLS
    by_symbol = {i["symbol"]: i for i in body["items"]}
    assert by_symbol["AAPL"]["market_cap"] == 1.234e12  # from the stocks table
    assert by_symbol["NVDA"]["market_cap"] == 4300e9  # the built-in approximation
    assert [g["symbol"] for g in body["gainers"]] == SYMBOLS[::-1][:5]
    assert [g["symbol"] for g in body["losers"]] == SYMBOLS[:5]
    assert body["disclaimer"] == DISCLAIMER and body["cached"] is False and body["stale"] is False

    again = (await client.get(f"{API}/market/heatmap", headers=auth_headers)).json()
    assert again["cached"] is True
    assert route.call_count == len(SYMBOLS)


async def test_heatmap_partial_failure_leaves_grey_tile_and_is_cached_briefly(
    client: AsyncClient, auth_headers: dict[str, str], respx_mock: respx.MockRouter, redis: fakeredis.FakeAsyncRedis
) -> None:
    mock_quotes(respx_mock, fail={"TSLA"})
    body = (await client.get(f"{API}/market/heatmap", headers=auth_headers)).json()
    tsla = next(i for i in body["items"] if i["symbol"] == "TSLA")
    assert tsla["quote"] is None
    assert all(g["symbol"] != "TSLA" for g in body["gainers"] + body["losers"])
    again = (await client.get(f"{API}/market/heatmap", headers=auth_headers)).json()
    assert again["cached"] is True  # cached, so a bad symbol cannot burn the provider budget
    assert 0 < await redis.ttl("md:v1:heatmap:us") <= 60


async def test_heatmap_all_failed_is_503(
    client: AsyncClient, auth_headers: dict[str, str], respx_mock: respx.MockRouter
) -> None:
    respx_mock.get(f"{FINNHUB}/quote").mock(return_value=httpx.Response(500))
    resp = await client.get(f"{API}/market/heatmap", headers=auth_headers)
    assert resp.status_code == 503


# --- news --------------------------------------------------------------------------------


def test_parse_news_drops_unsafe_and_incomplete_items_newest_first() -> None:
    items = parse_news([
        news(1, 1765000000),
        news(2, 1765000100),
        news(3, 1765000200, url="javascript:alert(1)"),
        news(4, 1765000300, headline=""),
        news(5, 0),
        news(2, 1765000100),  # duplicate id
        "junk",
    ])
    assert [i.id for i in items] == [2, 1]
    assert items[0].source == "Reuters" and items[0].related == "AAPL"


async def test_market_news_endpoint_and_cache(
    client: AsyncClient, auth_headers: dict[str, str], respx_mock: respx.MockRouter
) -> None:
    route = respx_mock.get(f"{FINNHUB}/news", params={"category": "general"}).mock(
        return_value=httpx.Response(200, json=[news(n, 1765000000 + n) for n in range(30)])
    )
    body = (await client.get(f"{API}/market/news", headers=auth_headers)).json()
    assert len(body["items"]) == 20 and body["items"][0]["id"] == 29
    assert body["symbol"] is None and body["disclaimer"] == DISCLAIMER
    await client.get(f"{API}/market/news", headers=auth_headers)
    assert route.call_count == 1


async def test_company_news_endpoint(
    client: AsyncClient, auth_headers: dict[str, str], respx_mock: respx.MockRouter
) -> None:
    route = respx_mock.get(f"{FINNHUB}/company-news").mock(
        return_value=httpx.Response(200, json=[news(n, 1765000000 + n) for n in range(15)])
    )
    body = (await client.get(f"{API}/stocks/aapl/news", headers=auth_headers)).json()
    assert body["symbol"] == "AAPL" and len(body["items"]) == 10
    params = route.calls.last.request.url.params
    assert params["symbol"] == "AAPL" and params["from"] < params["to"]


async def test_news_provider_failure_without_cache_is_503(
    client: AsyncClient, auth_headers: dict[str, str], respx_mock: respx.MockRouter
) -> None:
    respx_mock.get(f"{FINNHUB}/news").mock(return_value=httpx.Response(500))
    resp = await client.get(f"{API}/market/news", headers=auth_headers)
    assert resp.status_code == 503
    assert "S3CRET" not in resp.text
