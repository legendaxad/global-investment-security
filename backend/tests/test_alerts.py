"""Alert endpoints (CRUD, validation, limits, IDOR) and the check_alerts worker logic."""

import asyncio
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import fakeredis
import httpx
import pytest
import respx
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models import Alert, AlertCondition, Notification, NotificationChannel, NotificationStatus, Stock, User
from app.providers.base import Quote
from app.providers.errors import ProviderError
from app.services.alerts import build_message, check_alerts, market_quote_fetcher, run_check_alerts
from app.services.market_data import Fetched
from tests.conftest import FINNHUB, auth_for

API = "/api/v1/alerts"
NOW = datetime(2026, 12, 7, 15, 0, tzinfo=UTC)
QUOTE = {"c": 190.5, "d": 1.5, "dp": 0.79, "h": 191.0, "l": 188.0, "o": 189.0, "pc": 189.0, "t": 1765000000}


def body(symbol: str = "AAPL", condition: str = "price_above", threshold: float | str = 200, **extra: object) -> dict:
    return {"symbol": symbol, "condition": condition, "threshold": threshold, **extra}


# ============================================================================ API


async def test_requires_auth(client: AsyncClient) -> None:
    assert (await client.get(API)).status_code == 401
    assert (await client.post(API, json=body())).status_code == 401


async def test_alert_crud(
    client: AsyncClient, auth_headers: dict[str, str], stocks: dict[str, Stock], respx_mock: respx.MockRouter
) -> None:
    respx_mock.get(f"{FINNHUB}/quote").mock(return_value=httpx.Response(200, json=QUOTE))
    resp = await client.post(API, json=body("aapl", "price_above", 200), headers=auth_headers)
    assert resp.status_code == 201, resp.text
    alert = resp.json()
    assert alert["symbol"] == "AAPL" and alert["threshold"] == 200
    assert alert["channel"] == "telegram" and alert["cooldown_minutes"] == 60 and alert["is_active"] is True

    listed = (await client.get(API, headers=auth_headers)).json()
    assert listed["items"][0]["current_price"] == 190.5 and "disclaimer" in listed

    resp = await client.patch(f"{API}/{alert['id']}", json={"threshold": 210.5, "cooldown_minutes": 30}, headers=auth_headers)
    assert resp.status_code == 200 and resp.json()["threshold"] == 210.5 and resp.json()["cooldown_minutes"] == 30

    await client.patch(f"{API}/{alert['id']}", json={"is_active": False}, headers=auth_headers)
    assert (await client.get(f"{API}?active=true", headers=auth_headers)).json()["items"] == []
    assert len((await client.get(f"{API}?active=false", headers=auth_headers)).json()["items"]) == 1

    assert (await client.delete(f"{API}/{alert['id']}", headers=auth_headers)).status_code == 204
    assert (await client.delete(f"{API}/{alert['id']}", headers=auth_headers)).status_code == 404


@pytest.mark.parametrize(
    "payload",
    [
        body(threshold=0),
        body(threshold=-5),
        body(threshold=0.001),
        body(threshold=1_000_001),
        body(condition="pct_change_up", threshold=0.05),
        body(condition="pct_change_down", threshold=60),
        body(condition="buy_now", threshold=10),
        body(cooldown_minutes=4),
        body(cooldown_minutes=1441),
        body(channel="sms"),
        body(symbol="AAPL;DROP"),
    ],
)
async def test_alert_validation_422(
    client: AsyncClient, auth_headers: dict[str, str], stocks: dict[str, Stock], payload: dict
) -> None:
    resp = await client.post(API, json=payload, headers=auth_headers)
    assert resp.status_code == 422, payload


async def test_alert_boundary_values_accepted(
    client: AsyncClient, auth_headers: dict[str, str], stocks: dict[str, Stock]
) -> None:
    for payload in (body(threshold=0.01), body(threshold=1_000_000), body(condition="pct_change_up", threshold=0.1), body(condition="pct_change_down", threshold=50)):
        assert (await client.post(API, json=payload, headers=auth_headers)).status_code == 201, payload


async def test_patch_threshold_validated_against_condition(
    client: AsyncClient, auth_headers: dict[str, str], stocks: dict[str, Stock]
) -> None:
    alert = (await client.post(API, json=body(condition="pct_change_up", threshold=5), headers=auth_headers)).json()
    resp = await client.patch(f"{API}/{alert['id']}", json={"threshold": 75}, headers=auth_headers)
    assert resp.status_code == 422


async def test_unknown_symbol_404(client: AsyncClient, auth_headers: dict[str, str], stocks: dict[str, Stock]) -> None:
    assert (await client.post(API, json=body("NOPE"), headers=auth_headers)).status_code == 404


async def test_active_alert_limit(client: AsyncClient, auth_headers: dict[str, str], stocks: dict[str, Stock]) -> None:
    ids = []
    for i in range(20):
        resp = await client.post(API, json=body(threshold=100 + i), headers=auth_headers)
        assert resp.status_code == 201
        ids.append(resp.json()["id"])
    assert (await client.post(API, json=body(threshold=500), headers=auth_headers)).status_code == 409

    # Deactivating one frees a slot; re-activating it while full is refused.
    await client.patch(f"{API}/{ids[0]}", json={"is_active": False}, headers=auth_headers)
    assert (await client.post(API, json=body(threshold=500), headers=auth_headers)).status_code == 201
    assert (await client.patch(f"{API}/{ids[0]}", json={"is_active": True}, headers=auth_headers)).status_code == 409


async def test_idor_other_users_alert_is_404(
    client: AsyncClient, auth_headers: dict[str, str], stocks: dict[str, Stock], respx_mock: respx.MockRouter
) -> None:
    respx_mock.get(f"{FINNHUB}/quote").mock(return_value=httpx.Response(200, json=QUOTE))
    alert = (await client.post(API, json=body(), headers=auth_headers)).json()
    bob = await auth_for(client, "bob@example.com")
    assert (await client.patch(f"{API}/{alert['id']}", json={"threshold": 1}, headers=bob)).status_code == 404
    assert (await client.delete(f"{API}/{alert['id']}", headers=bob)).status_code == 404
    assert (await client.get(API, headers=bob)).json()["items"] == []
    mine = (await client.get(API, headers=auth_headers)).json()["items"]
    assert mine[0]["threshold"] == 200  # unchanged


# ============================================================================ check_alerts


async def make_user(db: AsyncSession, email: str = "worker@example.com") -> User:
    user = User(email=email, password_hash="x", display_name="W")
    db.add(user)
    await db.commit()
    return user


async def make_alert(
    db: AsyncSession, user: User, stock: Stock, condition: AlertCondition, threshold: str, **extra: object
) -> Alert:
    alert = Alert(user_id=user.id, stock_id=stock.id, condition=condition, threshold=Decimal(threshold), **extra)
    db.add(alert)
    await db.commit()
    return alert


def fetcher(quotes: dict[str, Quote | Exception], *, stale: bool = False, delay: float = 0.0):
    """A fake quote fetcher: returns a fixed quote (or raises) per symbol, and counts calls."""
    calls: list[str] = []

    async def fetch(symbol: str) -> Fetched[Quote]:
        calls.append(symbol)
        if delay:
            await asyncio.sleep(delay)
        value = quotes[symbol]
        if isinstance(value, Exception):
            raise value
        return Fetched(value, cached=False, stale=stale, as_of=NOW)

    fetch.calls = calls  # type: ignore[attr-defined]
    return fetch


def quote(symbol: str, price: float, change_pct: float | None, ts: datetime = NOW) -> Quote:
    return Quote(symbol=symbol, price=price, change_pct=change_pct, ts=ts, source="test")


async def notifications(db: AsyncSession) -> list[Notification]:
    db.expire_all()
    return list(await db.scalars(select(Notification).order_by(Notification.id)))


async def test_conditions_trigger_at_boundaries(
    session_factory: async_sessionmaker[AsyncSession], db: AsyncSession, stocks: dict[str, Stock]
) -> None:
    user = await make_user(db)
    aapl, msft = stocks["AAPL"], stocks["MSFT"]
    expected = {
        (await make_alert(db, user, aapl, AlertCondition.price_above, "200")).id: True,
        (await make_alert(db, user, aapl, AlertCondition.price_above, "200.01")).id: False,
        (await make_alert(db, user, aapl, AlertCondition.price_below, "200")).id: True,
        (await make_alert(db, user, aapl, AlertCondition.price_below, "199.99")).id: False,
        (await make_alert(db, user, aapl, AlertCondition.pct_change_up, "2.5")).id: True,
        (await make_alert(db, user, aapl, AlertCondition.pct_change_up, "2.6")).id: False,
        (await make_alert(db, user, msft, AlertCondition.pct_change_down, "2.5")).id: True,
        (await make_alert(db, user, msft, AlertCondition.pct_change_down, "2.6")).id: False,
        (await make_alert(db, user, msft, AlertCondition.pct_change_up, "0.1")).id: False,  # falling stock
    }
    fetch = fetcher({"AAPL": quote("AAPL", 200.0, 2.5), "MSFT": quote("MSFT", 400.0, -2.5)})

    summary = await check_alerts(session_factory, fetch, now=NOW)
    fired = {n.alert_id for n in await notifications(db)}
    assert fired == {aid for aid, should in expected.items() if should}
    assert summary.symbols_checked == 2 and summary.alerts_evaluated == 9 and summary.triggered == 4
    assert sorted(fetch.calls) == ["AAPL", "MSFT"]  # type: ignore[attr-defined]


async def test_notification_row_and_message(
    session_factory: async_sessionmaker[AsyncSession], db: AsyncSession, stocks: dict[str, Stock]
) -> None:
    user = await make_user(db)
    user_id = user.id
    await make_alert(db, user, stocks["AAPL"], AlertCondition.price_above, "200", channel=NotificationChannel.push)
    await check_alerts(session_factory, fetcher({"AAPL": quote("AAPL", 201.3, 1.2)}), now=NOW)

    [n] = await notifications(db)
    assert n.message == "AAPL is $201.30, above your alert at $200.00 (+1.2% today). Delayed data. Not financial advice."
    # The facts are stored too, so the text can be rendered in the user's language later.
    assert n.data == {"v": 1, "symbol": "AAPL", "condition": "price_above", "threshold": "200.0000", "price": 201.3, "change_pct": 1.2}
    assert n.status == NotificationStatus.queued and n.channel == NotificationChannel.push and n.user_id == user_id


@pytest.mark.parametrize(
    ("condition", "threshold", "price", "pct", "text"),
    [
        (AlertCondition.price_below, "150", 149.5, -0.4, "AAPL is $149.50, below your alert at $150.00 (-0.4% today)."),
        (AlertCondition.pct_change_up, "3", 210.0, 3.2, "AAPL is up 3.2% today (at $210.00), past your +3.0% alert."),
        (AlertCondition.pct_change_down, "3", 190.0, -4.25, "AAPL is down 4.2% today (at $190.00), past your -3.0% alert."),
    ],
)
def test_messages_include_disclaimer(condition: AlertCondition, threshold: str, price: float, pct: float, text: str) -> None:
    message = build_message("AAPL", condition, Decimal(threshold), quote("AAPL", price, pct))
    assert message == f"{text} Delayed data. Not financial advice."


async def test_cooldown_prevents_second_trigger(
    session_factory: async_sessionmaker[AsyncSession], db: AsyncSession, stocks: dict[str, Stock]
) -> None:
    user = await make_user(db)
    await make_alert(db, user, stocks["AAPL"], AlertCondition.price_above, "100", cooldown_minutes=60)

    await check_alerts(session_factory, fetcher({"AAPL": quote("AAPL", 150, 1)}), now=NOW)
    later = NOW + timedelta(minutes=30)
    summary = await check_alerts(session_factory, fetcher({"AAPL": quote("AAPL", 151, 1, ts=later)}), now=later)
    assert summary.skipped_cooldown == 1 and summary.triggered == 0
    assert len(await notifications(db)) == 1

    # After the cooldown, with new data, it fires again.
    after = NOW + timedelta(minutes=61)
    summary = await check_alerts(session_factory, fetcher({"AAPL": quote("AAPL", 152, 1, ts=after)}), now=after)
    assert summary.triggered == 1 and len(await notifications(db)) == 2


async def test_no_repeat_when_quote_has_not_changed(
    session_factory: async_sessionmaker[AsyncSession], db: AsyncSession, stocks: dict[str, Stock]
) -> None:
    """After the close the quote's ts stops moving; don't re-alert every cooldown all night."""
    user = await make_user(db)
    await make_alert(db, user, stocks["AAPL"], AlertCondition.price_above, "100", cooldown_minutes=5)
    closing = quote("AAPL", 150, 1, ts=NOW - timedelta(minutes=1))
    await check_alerts(session_factory, fetcher({"AAPL": closing}), now=NOW)
    summary = await check_alerts(session_factory, fetcher({"AAPL": closing}), now=NOW + timedelta(hours=3))
    assert summary.skipped_no_new_data == 1 and len(await notifications(db)) == 1


async def test_stale_quotes_are_skipped(
    session_factory: async_sessionmaker[AsyncSession], db: AsyncSession, stocks: dict[str, Stock]
) -> None:
    user = await make_user(db)
    await make_alert(db, user, stocks["AAPL"], AlertCondition.price_above, "100")
    summary = await check_alerts(session_factory, fetcher({"AAPL": quote("AAPL", 150, 1)}, stale=True), now=NOW)
    assert summary.skipped_stale == 1 and summary.triggered == 0
    assert await notifications(db) == []


async def test_one_failing_symbol_does_not_stop_the_run(
    session_factory: async_sessionmaker[AsyncSession], db: AsyncSession, stocks: dict[str, Stock]
) -> None:
    user = await make_user(db)
    await make_alert(db, user, stocks["AAPL"], AlertCondition.price_above, "100")
    msft_alert_id = (await make_alert(db, user, stocks["MSFT"], AlertCondition.price_above, "100")).id
    fetch = fetcher({"AAPL": ProviderError("finnhub", "HTTP 500"), "MSFT": quote("MSFT", 400, 1)})
    summary = await check_alerts(session_factory, fetch, now=NOW)
    assert summary.errors == 1 and summary.error_symbols == ["AAPL"] and summary.triggered == 1
    assert [n.alert_id for n in await notifications(db)] == [msft_alert_id]


async def test_hundred_alerts_one_symbol_one_provider_call(
    session_factory: async_sessionmaker[AsyncSession],
    db: AsyncSession,
    redis: fakeredis.FakeAsyncRedis,
    stocks: dict[str, Stock],
    respx_mock: respx.MockRouter,
) -> None:
    route = respx_mock.get(f"{FINNHUB}/quote").mock(return_value=httpx.Response(200, json={**QUOTE, "c": 250}))
    for i in range(10):
        user = await make_user(db, f"u{i}@example.com")
        for j in range(10):
            await make_alert(db, user, stocks["AAPL"], AlertCondition.price_above, str(100 + j))

    summary = await check_alerts(session_factory, market_quote_fetcher(redis, session_factory))
    assert route.call_count == 1
    assert summary.symbols_checked == 1 and summary.alerts_evaluated == 100 and summary.triggered == 100
    assert len(await notifications(db)) == 100


async def test_overlapping_run_is_skipped(
    session_factory: async_sessionmaker[AsyncSession],
    db: AsyncSession,
    redis: fakeredis.FakeAsyncRedis,
    stocks: dict[str, Stock],
) -> None:
    user = await make_user(db)
    await make_alert(db, user, stocks["AAPL"], AlertCondition.price_above, "100")
    slow = fetcher({"AAPL": quote("AAPL", 150, 1)}, delay=0.2)

    first, second = await asyncio.gather(
        run_check_alerts(session_factory, redis, slow, min_interval=0),
        run_check_alerts(session_factory, redis, slow, min_interval=0),
    )
    results = [first, second]
    assert results.count(None) == 1
    assert next(r for r in results if r is not None).triggered == 1
    assert len(await notifications(db)) == 1
    assert not await redis.exists("lock:check_alerts")  # released afterwards
    # The next run (no overlap) proceeds normally.
    assert await run_check_alerts(session_factory, redis, slow, min_interval=0) is not None


async def test_catch_up_burst_is_skipped(
    session_factory: async_sessionmaker[AsyncSession],
    db: AsyncSession,
    redis: fakeredis.FakeAsyncRedis,
    stocks: dict[str, Stock],
) -> None:
    """After a pause arq fires missed cron runs back to back; only the first one works."""
    fetch = fetcher({"AAPL": quote("AAPL", 150, 1)})
    results = [await run_check_alerts(session_factory, redis, fetch, min_interval=30) for _ in range(5)]
    assert results[0] is not None and results[1:] == [None] * 4
    assert not await redis.exists("lock:check_alerts")


async def test_second_worker_with_same_data_does_not_fire_again(
    session_factory: async_sessionmaker[AsyncSession], db: AsyncSession, stocks: dict[str, Stock]
) -> None:
    """Without the run lock, a second worker re-checks the cooldown inside its own
    transaction and does not fire again. (Truly concurrent workers are also kept apart by
    FOR UPDATE SKIP LOCKED on PostgreSQL; SQLite in tests cannot run them in parallel.)"""
    user = await make_user(db)
    await make_alert(db, user, stocks["AAPL"], AlertCondition.price_above, "100")
    fetch = fetcher({"AAPL": quote("AAPL", 150, 1)})
    first = await check_alerts(session_factory, fetch, now=NOW)
    second = await check_alerts(session_factory, fetch, now=NOW)
    assert (first.triggered, second.triggered, second.skipped_cooldown) == (1, 0, 1)
    assert len(await notifications(db)) == 1


@pytest.mark.parametrize("language", ["en", "uz", "ko", "ru"])
@pytest.mark.parametrize("condition", list(AlertCondition))
def test_every_language_renders_every_condition(language: str, condition: AlertCondition) -> None:
    from app.services.alert_messages import TEMPLATES, AlertData, render_alert

    for change_pct in (2.5, -2.5, None):
        text = render_alert(AlertData(symbol="AAPL", condition=condition, threshold=Decimal("2"), price=10.5, change_pct=change_pct), language)
        assert text.startswith("AAPL") and "$10.50" in text
        assert text.endswith(TEMPLATES[language]["disclaimer"])
    assert set(TEMPLATES[language]) == set(TEMPLATES["en"])
