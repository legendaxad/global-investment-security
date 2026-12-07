"""Watchlist endpoints: CRUD, limits, quotes per item, reordering and IDOR protection."""

import httpx
import pytest
import respx
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Stock
from tests.conftest import FINNHUB, add_stock, auth_for

API = "/api/v1/watchlists"
QUOTE = {"c": 190.5, "d": 1.5, "dp": 0.79, "h": 191.0, "l": 188.0, "o": 189.0, "pc": 189.0, "t": 1765000000}


async def create(client: AsyncClient, headers: dict[str, str], name: str = "Tech") -> dict:
    resp = await client.post(API, json={"name": name}, headers=headers)
    assert resp.status_code == 201, resp.text
    return resp.json()


async def test_requires_auth(client: AsyncClient) -> None:
    assert (await client.get(API)).status_code == 401
    assert (await client.post(API, json={"name": "x"})).status_code == 401


async def test_default_watchlist_created_on_first_get(client: AsyncClient, auth_headers: dict[str, str]) -> None:
    body = (await client.get(API, headers=auth_headers)).json()
    assert [w["name"] for w in body["items"]] == ["My Watchlist"]
    again = (await client.get(API, headers=auth_headers)).json()
    assert len(again["items"]) == 1  # not created twice


async def test_crud(client: AsyncClient, auth_headers: dict[str, str], stocks: dict[str, Stock]) -> None:
    first = await create(client, auth_headers, "Tech")
    second = await create(client, auth_headers, "Dividends")
    assert second["sort_order"] == first["sort_order"] + 1

    resp = await client.patch(f"{API}/{first['id']}", json={"name": "Big Tech", "sort_order": 5}, headers=auth_headers)
    assert resp.status_code == 200 and resp.json()["name"] == "Big Tech"

    await client.post(f"{API}/{first['id']}/items", json={"symbol": "aapl"}, headers=auth_headers)
    listed = (await client.get(API, headers=auth_headers)).json()["items"]
    assert [w["name"] for w in listed] == ["Dividends", "Big Tech"]  # ordered by sort_order
    assert {w["name"]: w["item_count"] for w in listed} == {"Dividends": 0, "Big Tech": 1}

    assert (await client.delete(f"{API}/{first['id']}", headers=auth_headers)).status_code == 204
    assert (await client.get(f"{API}/{first['id']}", headers=auth_headers)).status_code == 404


async def test_max_watchlists(client: AsyncClient, auth_headers: dict[str, str]) -> None:
    for i in range(10):
        await create(client, auth_headers, f"List {i}")
    resp = await client.post(API, json={"name": "One too many"}, headers=auth_headers)
    assert resp.status_code == 409


async def test_items_add_duplicate_unknown_and_remove(
    client: AsyncClient, auth_headers: dict[str, str], stocks: dict[str, Stock]
) -> None:
    wl = await create(client, auth_headers)
    resp = await client.post(f"{API}/{wl['id']}/items", json={"symbol": "AAPL"}, headers=auth_headers)
    assert resp.status_code == 201 and resp.json() == {"symbol": "AAPL", "name": "Apple Inc"}
    assert (await client.post(f"{API}/{wl['id']}/items", json={"symbol": "aapl"}, headers=auth_headers)).status_code == 409
    assert (await client.post(f"{API}/{wl['id']}/items", json={"symbol": "NOPE"}, headers=auth_headers)).status_code == 404
    assert (await client.post(f"{API}/{wl['id']}/items", json={"symbol": "AAPL;DROP"}, headers=auth_headers)).status_code == 422

    assert (await client.delete(f"{API}/{wl['id']}/items/aapl", headers=auth_headers)).status_code == 204
    assert (await client.delete(f"{API}/{wl['id']}/items/AAPL", headers=auth_headers)).status_code == 404


async def test_max_items(
    client: AsyncClient, auth_headers: dict[str, str], db: AsyncSession, exchanges: dict[str, int]
) -> None:
    for i in range(51):
        await add_stock(db, exchanges["NASDAQ"], f"T{i:03d}", f"Test {i}")
    wl = await create(client, auth_headers)
    for i in range(50):
        resp = await client.post(f"{API}/{wl['id']}/items", json={"symbol": f"T{i:03d}"}, headers=auth_headers)
        assert resp.status_code == 201, (i, resp.text)
    resp = await client.post(f"{API}/{wl['id']}/items", json={"symbol": "T050"}, headers=auth_headers)
    assert resp.status_code == 409


async def test_detail_with_quotes_one_failing(
    client: AsyncClient, auth_headers: dict[str, str], stocks: dict[str, Stock], respx_mock: respx.MockRouter
) -> None:
    respx_mock.get(f"{FINNHUB}/quote", params={"symbol": "AAPL"}).mock(return_value=httpx.Response(200, json=QUOTE))
    respx_mock.get(f"{FINNHUB}/quote", params={"symbol": "MSFT"}).mock(return_value=httpx.Response(500))
    wl = await create(client, auth_headers)
    for sym in ("AAPL", "MSFT"):
        await client.post(f"{API}/{wl['id']}/items", json={"symbol": sym}, headers=auth_headers)

    resp = await client.get(f"{API}/{wl['id']}", headers=auth_headers)
    assert resp.status_code == 200
    body = resp.json()
    items = {i["symbol"]: i for i in body["items"]}
    assert items["AAPL"]["quote"]["price"] == 190.5 and items["AAPL"]["exchange"] == "NASDAQ"
    assert items["MSFT"]["quote"] is None and items["MSFT"]["name"] == "Microsoft Corp"
    assert body["item_count"] == 2 and "disclaimer" in body


async def test_reorder_items(
    client: AsyncClient, auth_headers: dict[str, str], stocks: dict[str, Stock], respx_mock: respx.MockRouter
) -> None:
    respx_mock.get(f"{FINNHUB}/quote").mock(return_value=httpx.Response(200, json=QUOTE))
    wl = await create(client, auth_headers)
    for sym in ("AAPL", "MSFT", "KO"):
        await client.post(f"{API}/{wl['id']}/items", json={"symbol": sym}, headers=auth_headers)

    resp = await client.put(f"{API}/{wl['id']}/items/order", json={"symbols": ["ko", "AAPL"]}, headers=auth_headers)
    assert resp.status_code == 204
    body = (await client.get(f"{API}/{wl['id']}", headers=auth_headers)).json()
    assert [i["symbol"] for i in body["items"]] == ["KO", "AAPL", "MSFT"]

    bad = await client.put(f"{API}/{wl['id']}/items/order", json={"symbols": ["TSLA"]}, headers=auth_headers)
    assert bad.status_code == 422
    dup = await client.put(f"{API}/{wl['id']}/items/order", json={"symbols": ["KO", "KO"]}, headers=auth_headers)
    assert dup.status_code == 422


async def test_idor_other_users_watchlist_is_404(
    client: AsyncClient, auth_headers: dict[str, str], stocks: dict[str, Stock]
) -> None:
    wl = await create(client, auth_headers, "Alice private")
    await client.post(f"{API}/{wl['id']}/items", json={"symbol": "AAPL"}, headers=auth_headers)
    bob = await auth_for(client, "bob@example.com")
    url = f"{API}/{wl['id']}"

    attempts = [
        await client.get(url, headers=bob),
        await client.patch(url, json={"name": "pwned"}, headers=bob),
        await client.delete(url, headers=bob),
        await client.post(f"{url}/items", json={"symbol": "MSFT"}, headers=bob),
        await client.delete(f"{url}/items/AAPL", headers=bob),
        await client.put(f"{url}/items/order", json={"symbols": ["AAPL"]}, headers=bob),
    ]
    for resp in attempts:
        assert resp.status_code == 404, resp.request.method
        assert resp.json() == {"detail": "Watchlist not found"}

    # Bob only sees his own (auto-created) list; Alice's list is untouched.
    bob_lists = (await client.get(API, headers=bob)).json()["items"]
    assert [w["name"] for w in bob_lists] == ["My Watchlist"]
    alice = (await client.get(API, headers=auth_headers)).json()["items"]
    assert [(w["name"], w["item_count"]) for w in alice] == [("Alice private", 1)]


@pytest.mark.parametrize("bad_id", ["not-a-uuid", "123"])
async def test_malformed_id_is_422(client: AsyncClient, auth_headers: dict[str, str], bad_id: str) -> None:
    assert (await client.get(f"{API}/{bad_id}", headers=auth_headers)).status_code == 422
