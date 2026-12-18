"""Earnings: provider parsing, per-stock and watchlist endpoints, the evening-before reminder."""

from datetime import UTC, date, datetime, timedelta

import fakeredis
import httpx
import respx
from httpx import AsyncClient
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Notification, User
from app.models.base import utcnow
from app.models.features import NotificationChannel, NotificationStatus
from app.providers.finnhub import parse_earnings
from app.providers.registry import build_providers
from app.services import earnings
from app.services.earnings_messages import render_earnings
from app.services.market_calendar import calendar
from app.services.market_data import MarketDataService
from app.services.telegram_sender import render
from tests.conftest import FINNHUB, add_stock

API = "/api/v1"


def row(symbol: str, day: date, hour: str = "amc", **extra: object) -> dict[str, object]:
    return {"symbol": symbol, "date": day.isoformat(), "hour": hour, "quarter": 4, "year": 2026,
            "epsEstimate": 1.5, "epsActual": None, "revenueEstimate": 1e9, "revenueActual": None, **extra}


def test_parse_earnings_skips_bad_rows_and_sorts() -> None:
    d = date(2027, 1, 28)
    events = parse_earnings({"earningsCalendar": [
        row("msft", d), row("AAPL", d, hour="weird"), row("", d), {"symbol": "X", "date": "nope"},
        row("NVDA", d - timedelta(days=1), quarter=9), "junk",
    ]})
    assert [(e.symbol, e.date) for e in events] == [("NVDA", d - timedelta(days=1)), ("AAPL", d), ("MSFT", d)]
    assert events[1].hour is None and events[0].quarter is None and events[2].eps_estimate == 1.5


async def test_stock_earnings_next_and_recent(
    client: AsyncClient, auth_headers: dict[str, str], respx_mock: respx.MockRouter
) -> None:
    today = utcnow().date()
    route = respx_mock.get(f"{FINNHUB}/calendar/earnings").mock(return_value=httpx.Response(200, json={"earningsCalendar": [
        row("AAPL", today + timedelta(days=30)), row("AAPL", today + timedelta(days=120)),
        row("AAPL", today - timedelta(days=60), epsActual=1.7), row("AAPL", today - timedelta(days=150)),
    ]}))
    body = (await client.get(f"{API}/stocks/AAPL/earnings", headers=auth_headers)).json()
    assert body["next"]["date"] == (today + timedelta(days=30)).isoformat()
    assert [e["date"] for e in body["recent"]] == [(today - timedelta(days=60)).isoformat(), (today - timedelta(days=150)).isoformat()]
    assert route.calls.last.request.url.params["symbol"] == "AAPL"
    await client.get(f"{API}/stocks/AAPL/earnings", headers=auth_headers)
    assert route.call_count == 1


async def _watch(client: AsyncClient, headers: dict[str, str], symbols: list[str], respx_mock: respx.MockRouter) -> None:
    respx_mock.get(f"{FINNHUB}/quote").mock(return_value=httpx.Response(200, json={"c": 1, "d": 0, "dp": 0, "t": 1}))
    wl = (await client.post(f"{API}/watchlists", json={"name": "Main"}, headers=headers)).json()
    for s in symbols:
        resp = await client.post(f"{API}/watchlists/{wl['id']}/items", json={"symbol": s}, headers=headers)
        assert resp.status_code == 201, resp.text


async def test_upcoming_only_watchlist_symbols(
    client: AsyncClient, auth_headers: dict[str, str], respx_mock: respx.MockRouter, db: AsyncSession,
    exchanges: dict[str, int],
) -> None:
    empty = (await client.get(f"{API}/earnings/upcoming", headers=auth_headers)).json()
    assert empty["items"] == []  # no watchlist: no provider call (nothing is mocked yet)

    await add_stock(db, exchanges["NASDAQ"], "AAPL", "Apple Inc")
    await add_stock(db, exchanges["NASDAQ"], "MSFT", "Microsoft Corp")
    await _watch(client, auth_headers, ["AAPL"], respx_mock)
    today = utcnow().date()
    respx_mock.get(f"{FINNHUB}/calendar/earnings").mock(return_value=httpx.Response(200, json={"earningsCalendar": [
        row("AAPL", today + timedelta(days=3)), row("MSFT", today + timedelta(days=2)), row("ZZZZ", today),
    ]}))
    body = (await client.get(f"{API}/earnings/upcoming", headers=auth_headers)).json()
    assert [(e["symbol"], e["name"]) for e in body["items"]] == [("AAPL", "Apple Inc")]


async def test_reminder_queued_once_at_5pm_new_york_for_linked_opted_in_users(
    client: AsyncClient, auth_headers: dict[str, str], respx_mock: respx.MockRouter, db: AsyncSession,
    exchanges: dict[str, int], redis: fakeredis.FakeAsyncRedis,
) -> None:
    await add_stock(db, exchanges["NASDAQ"], "AAPL", "Apple Inc")
    await add_stock(db, exchanges["NASDAQ"], "MSFT", "Microsoft Corp")
    await _watch(client, auth_headers, ["AAPL", "MSFT"], respx_mock)
    await db.execute(update(User).values(telegram_id=4242))
    await db.commit()

    cal = calendar()
    # A Thursday that is a trading day, 5:10 PM in New York; the reminder is for Friday.
    thursday = date(2027, 1, 7)
    now = datetime(2027, 1, 7, 17, 10, tzinfo=cal.tz).astimezone(UTC)
    friday = thursday + timedelta(days=1)
    respx_mock.get(f"{FINNHUB}/calendar/earnings").mock(return_value=httpx.Response(200, json={"earningsCalendar": [
        row("AAPL", friday, hour="bmo"), row("MSFT", friday, hour="amc"), row("NVDA", friday),
    ]}))
    service = MarketDataService(redis, db, build_providers(redis))

    early = await earnings.queue_reminders(db, redis, service, now=now - timedelta(hours=1), cal=cal)
    assert early.due is False

    summary = await earnings.queue_reminders(db, redis, service, now=now, cal=cal)
    assert summary.target == friday and summary.queued == 1
    again = await earnings.queue_reminders(db, redis, service, now=now, cal=cal)
    assert again.queued == 0 and again.skipped == 1

    rows = (await db.execute(select(Notification))).scalars().all()
    assert len(rows) == 1 and rows[0].channel == NotificationChannel.telegram and rows[0].status == NotificationStatus.queued
    assert rows[0].data == {"type": "earnings", "v": 1, "date": "2027-01-08",
                            "items": [{"symbol": "AAPL", "hour": "bmo"}, {"symbol": "MSFT", "hour": "amc"}]}
    html = render(rows[0], "ko")
    assert "내일 실적 발표" in html and "AAPL: 장 시작 전" in html


async def test_reminder_respects_the_setting(
    client: AsyncClient, auth_headers: dict[str, str], respx_mock: respx.MockRouter, db: AsyncSession,
    exchanges: dict[str, int], redis: fakeredis.FakeAsyncRedis,
) -> None:
    await add_stock(db, exchanges["NASDAQ"], "AAPL", "Apple Inc")
    await _watch(client, auth_headers, ["AAPL"], respx_mock)
    await db.execute(update(User).values(telegram_id=4242))
    await db.commit()
    resp = await client.patch(f"{API}/users/me", json={"earnings_reminders": False}, headers=auth_headers)
    assert resp.status_code == 200 and resp.json()["earnings_reminders"] is False

    cal = calendar()
    now = datetime(2027, 1, 7, 17, 0, tzinfo=cal.tz).astimezone(UTC)
    respx_mock.get(f"{FINNHUB}/calendar/earnings").mock(return_value=httpx.Response(200, json={"earningsCalendar": [
        row("AAPL", date(2027, 1, 8))]}))
    summary = await earnings.queue_reminders(db, redis, service := MarketDataService(redis, db, build_providers(redis)), now=now, cal=cal)
    assert service is not None and summary.events == 1 and summary.queued == 0


def test_friday_reminder_is_for_monday() -> None:
    cal = calendar()
    assert earnings.next_trading_day(cal, date(2027, 1, 8)) == date(2027, 1, 11)


def test_render_earnings_handles_bad_data() -> None:
    text = render_earnings({"type": "earnings", "date": "bad", "items": [{"symbol": "AAPL", "hour": None}, "x"]}, "xx")
    assert "AAPL: time not announced" in text and "?" in text
