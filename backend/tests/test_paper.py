"""Paper trading (virtual money): calendar, money math, orders, fills, limits, reset, cleanup, bot."""

import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

import fakeredis
import httpx
import pytest
import respx
from httpx import AsyncClient
from sqlalchemy import func, inspect, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings, settings
from app.models import (
    AuditEvent,
    AuditLog,
    Notification,
    PaperCashLedger,
    PaperOrder,
    PaperOrderSide,
    PaperOrderStatus,
    PaperPortfolio,
    PaperPortfolioStatus,
    PaperPosition,
    Stock,
    User,
)
from app.providers.base import Quote
from app.providers.errors import ProviderError
from app.services import admin_report, paper
from app.services.market_calendar import Calendar
from app.services.market_data import Fetched
from app.services.paper_messages import TEMPLATES, render_paper
from tests.conftest import FINNHUB, PASSWORD, add_stock, auth_for

API = "/api/v1/paper"
BOT_SECRET = "test-bot-secret-that-is-at-least-32-chars"
# Tuesday 8 Dec 2026, 10:00 in New York (EST, UTC-5): the market is open.
NOW = datetime(2026, 12, 8, 15, 0, tzinfo=UTC)
QUOTE = {"c": 100.0, "d": 1.0, "dp": 1.0, "h": 101.0, "l": 99.0, "o": 99.5, "pc": 99.0, "t": 1765206000}


@pytest.fixture(autouse=True)
def _paper_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "PAPER_TRADING_ENABLED", "on")


@pytest.fixture
def market(respx_mock: respx.MockRouter) -> respx.Route:
    return respx_mock.get(f"{FINNHUB}/quote").mock(return_value=httpx.Response(200, json=QUOTE))


def quote(symbol: str, price: float, ts: datetime) -> Quote:
    return Quote(symbol=symbol, price=price, change=0, change_pct=0, ts=ts, source="test")


def fetcher(prices: dict[str, float | Exception], *, ts: datetime | None = None, stale: bool = False):
    calls: list[str] = []

    async def fetch(symbol: str) -> Fetched[Quote]:
        calls.append(symbol)
        value = prices[symbol]
        if isinstance(value, Exception):
            raise value
        at = ts or NOW
        return Fetched(quote(symbol, value, at), cached=False, stale=stale, as_of=at)

    fetch.calls = calls  # type: ignore[attr-defined]
    return fetch


async def user_by_email(db: AsyncSession, email: str = "alice@example.com") -> User:
    db.expire_all()
    user = await db.scalar(select(User).where(User.email == email))
    assert user is not None
    return user


async def ledger_sum(db: AsyncSession, portfolio_id: uuid.UUID) -> Decimal:
    return await db.scalar(
        select(func.coalesce(func.sum(PaperCashLedger.amount), 0)).where(PaperCashLedger.portfolio_id == portfolio_id)
    ) or Decimal(0)


async def assert_invariant(db: AsyncSession, user: User) -> PaperPortfolio:
    """cash == sum(ledger); reserved cash == sum of pending buys' reservations; reserved shares too."""
    user_id = inspect(user).identity[0]
    db.expire_all()
    portfolio = await db.scalar(
        select(PaperPortfolio).where(PaperPortfolio.user_id == user_id, PaperPortfolio.status == PaperPortfolioStatus.active)
    )
    assert portfolio is not None
    assert portfolio.cash == await ledger_sum(db, portfolio.id)
    pending = (await db.scalars(select(PaperOrder).where(PaperOrder.portfolio_id == portfolio.id,
                                                         PaperOrder.status == PaperOrderStatus.pending))).all()
    assert portfolio.reserved_cash == sum((o.reserved_amount for o in pending if o.side is PaperOrderSide.buy), Decimal(0))
    for position in (await db.scalars(select(PaperPosition).where(PaperPosition.portfolio_id == portfolio.id))).all():
        sells = sum(o.qty for o in pending if o.side is PaperOrderSide.sell and o.stock_id == position.stock_id)
        assert position.reserved_qty == sells
        assert 0 <= position.reserved_qty <= position.qty
    assert portfolio.reserved_cash <= portfolio.cash
    return portfolio


async def place(db: AsyncSession, user: User, symbol: str = "AAPL", side: str = "buy", qty: int = 10,
                price: float = 100.0, now: datetime = NOW, **kw: Any) -> paper.OrderView:
    await db.refresh(user)  # tests expire the session to read fresh rows
    view, _ = await paper.place_order(db, user, fetcher({symbol: price}), symbol=symbol, side=PaperOrderSide(side),
                                      qty=qty, now=now, **kw)
    return view


async def fill(session_factory: async_sessionmaker[AsyncSession], prices: dict[str, float | Exception],
               now: datetime, *, ts: datetime | None = None, stale: bool = False) -> paper.FillSummary:
    return await paper.fill_paper_orders(session_factory, fetcher(prices, ts=ts or now, stale=stale), now=now)


@pytest.fixture
async def alice(client: AsyncClient, auth_headers: dict[str, str], db: AsyncSession, stocks: dict[str, Stock]) -> User:
    return await user_by_email(db)


# ============================================================================ calendar


CAL = Calendar.from_settings(settings)


def ny(day: date, hour: int, minute: int = 0) -> datetime:
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=CAL.tz).astimezone(UTC)


def test_calendar_hours_weekends_holidays_and_early_closes() -> None:
    tue = date(2026, 12, 8)
    assert CAL.is_open(ny(tue, 9, 30)) and CAL.is_open(ny(tue, 15, 59))
    assert not CAL.is_open(ny(tue, 9, 29)) and not CAL.is_open(ny(tue, 16, 0))
    assert not CAL.is_open(ny(date(2026, 12, 12), 12))  # Saturday
    assert not CAL.is_open(ny(date(2026, 12, 25), 12))  # Christmas
    assert not CAL.is_open(ny(date(2026, 11, 26), 12))  # Thanksgiving
    assert CAL.is_open(ny(date(2026, 11, 27), 12, 59)) and not CAL.is_open(ny(date(2026, 11, 27), 13, 0))  # early close
    # Daylight saving: the open is 09:30 New York time on both sides of the change (UTC moves).
    assert CAL.session(date(2026, 3, 6))[0] == datetime(2026, 3, 6, 14, 30, tzinfo=UTC)  # type: ignore[index]
    assert CAL.session(date(2026, 3, 9))[0] == datetime(2026, 3, 9, 13, 30, tzinfo=UTC)  # type: ignore[index]


def test_fill_after_rules() -> None:
    delay = timedelta(minutes=15)
    tue = date(2026, 12, 8)
    assert CAL.fill_after(ny(tue, 10), delay) == ny(tue, 10, 15)  # open: + delay
    assert CAL.fill_after(ny(tue, 15, 50), delay) == ny(date(2026, 12, 9), 9, 45)  # too close to the close
    assert CAL.fill_after(ny(tue, 7), delay) == ny(tue, 9, 45)  # before the open
    assert CAL.fill_after(ny(date(2026, 12, 11), 17), delay) == ny(date(2026, 12, 14), 9, 45)  # Fri evening -> Mon
    # Friday 15 Jan 2027 after the close; Monday 18 Jan is Martin Luther King Jr. Day.
    assert CAL.fill_after(ny(date(2027, 1, 15), 16, 30), delay) == ny(date(2027, 1, 19), 9, 45)
    assert CAL.fill_after(ny(date(2026, 12, 24), 12, 50), delay) == ny(date(2026, 12, 28), 9, 45)  # early close + Xmas


def test_add_trading_days_skips_weekends_and_holidays() -> None:
    # From Tue 22 Dec 2026: Wed 23, Thu 24 (early close), [Fri 25 holiday], Mon 28, Tue 29.
    assert CAL.add_trading_days(ny(date(2026, 12, 22), 10), 4) == ny(date(2026, 12, 29), 16)
    assert CAL.add_trading_days(ny(date(2026, 12, 22), 10), 2) == ny(date(2026, 12, 24), 13)


def test_calendar_settings_are_validated() -> None:
    with pytest.raises(ValueError):
        Settings(PAPER_HOLIDAYS="2027-02-30")
    with pytest.raises(ValueError):
        Settings(PAPER_MARKET_OPEN="17:00")
    with pytest.raises(ValueError):
        Settings(PAPER_TRADING_ENABLED="maybe")
    assert Settings(PAPER_TRADING_ENABLED=" ON ").PAPER_TRADING_ENABLED == "on"
    assert Settings(PAPER_TRADING_ENABLED="").PAPER_TRADING_ENABLED == "off"
    assert Settings(PAPER_HOLIDAYS="2027-01-01, 2027-01-18").PAPER_HOLIDAYS == ["2027-01-01", "2027-01-18"]


def test_holiday_list_has_only_weekdays() -> None:
    for day in [*settings.PAPER_HOLIDAYS, *settings.PAPER_EARLY_CLOSES]:
        assert date.fromisoformat(day).weekday() < 5, day


# ============================================================================ money math


def test_fee_and_slippage() -> None:
    assert paper.fee_for(Decimal("100.00")) == Decimal("1.00")  # 0.1 % = $0.10 -> the $1 minimum
    assert paper.fee_for(Decimal("12345.67")) == Decimal("12.35")
    assert paper.execution_price(Decimal("100"), PaperOrderSide.buy) == Decimal("100.0500")
    assert paper.execution_price(Decimal("100"), PaperOrderSide.sell) == Decimal("99.9500")
    # Reserve: 10 x 100.05 x 1.05 = 1050.525, + fee 1.05 (0.1 %) = 1051.58 (rounded)
    assert paper.buy_reserve(Decimal("100"), 10) == Decimal("1051.58")


def test_fees_follow_the_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "PAPER_FEE_RATE", 0.0)
    monkeypatch.setattr(settings, "PAPER_FEE_MIN", 0.0)
    monkeypatch.setattr(settings, "PAPER_SLIPPAGE_BPS", 0.0)
    assert paper.fee_for(Decimal("500")) == Decimal("0.00")
    assert paper.execution_price(Decimal("100"), PaperOrderSide.buy) == Decimal("100.0000")


# ============================================================================ access


async def test_requires_auth(client: AsyncClient) -> None:
    assert (await client.get(f"{API}/portfolio")).status_code == 401


async def test_off_hides_everything(
    client: AsyncClient, auth_headers: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "PAPER_TRADING_ENABLED", "off")
    resp = await client.get(f"{API}/portfolio", headers=auth_headers)
    assert resp.status_code == 404 and resp.json()["code"] == "paper_disabled"
    assert (await client.get(f"{API}/status", headers=auth_headers)).json() == {"enabled": False}
    assert (await client.get("/api/v1/users/me", headers=auth_headers)).json()["paper_trading"] is False
    resp = await client.post(f"{API}/orders", headers=auth_headers, json={"symbol": "AAPL", "side": "buy", "qty": 1})
    assert resp.status_code == 404


async def test_superadmin_mode_only_opens_it_for_the_superadmin(
    client: AsyncClient, auth_headers: dict[str, str], db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "PAPER_TRADING_ENABLED", "superadmin")
    assert (await client.get(f"{API}/portfolio", headers=auth_headers)).status_code == 404
    user = await user_by_email(db)
    user.role = "superadmin"  # type: ignore[assignment]
    await db.commit()
    assert (await client.get(f"{API}/portfolio", headers=auth_headers)).status_code == 200
    assert (await client.get("/api/v1/users/me", headers=auth_headers)).json()["paper_trading"] is True


# ============================================================================ API flow


async def test_portfolio_is_created_with_virtual_cash(client: AsyncClient, auth_headers: dict[str, str], db: AsyncSession) -> None:
    body = (await client.get(f"{API}/portfolio", headers=auth_headers)).json()
    assert body["cash"] == 100_000 and body["equity"] == 100_000 and body["total_pnl"] == 0
    assert body["positions"] == [] and body["pending_orders"] == []
    assert "virtual money" in body["notice"].lower() and body["resets_left"] == 3
    assert body["rules"]["fill_delay_minutes"] == 15 and body["rules"]["max_positions"] == 30
    # Only one portfolio, however often it's read.
    await client.get(f"{API}/portfolio", headers=auth_headers)
    assert await db.scalar(select(func.count()).select_from(PaperPortfolio)) == 1
    await assert_invariant(db, await user_by_email(db))


async def test_preview_place_idempotent_and_cancel(
    client: AsyncClient, auth_headers: dict[str, str], stocks: dict[str, Stock], market: respx.Route, db: AsyncSession
) -> None:
    preview = await client.post(f"{API}/orders/preview", headers=auth_headers, json={"symbol": "aapl", "side": "buy", "qty": 10})
    assert preview.status_code == 200, preview.text
    est = preview.json()
    assert est["price"] == 100.05 and est["amount"] == 1000.5 and est["fee"] == 1.0 and est["total"] == 1001.5
    assert est["reserve"] == 1051.58 and "Simulation" in est["notice"]
    assert await db.scalar(select(func.count()).select_from(PaperOrder)) == 0  # nothing saved

    order = {"symbol": "AAPL", "side": "buy", "qty": 10, "client_order_id": "ticket-0001"}
    first = await client.post(f"{API}/orders", headers=auth_headers, json=order)
    assert first.status_code == 201, first.text
    assert first.json()["status"] == "pending" and first.json()["reserved_amount"] == 1051.58
    again = await client.post(f"{API}/orders", headers=auth_headers, json=order)
    assert again.status_code == 200 and again.json()["id"] == first.json()["id"]

    body = (await client.get(f"{API}/portfolio", headers=auth_headers)).json()
    assert body["reserved_cash"] == 1051.58 and body["available_cash"] == 100_000 - 1051.58
    assert [o["id"] for o in body["pending_orders"]] == [first.json()["id"]]
    await assert_invariant(db, await user_by_email(db))

    resp = await client.delete(f"{API}/orders/{first.json()['id']}", headers=auth_headers)
    assert resp.status_code == 200 and resp.json()["status"] == "cancelled"
    again = await client.delete(f"{API}/orders/{first.json()['id']}", headers=auth_headers)
    assert again.status_code == 409 and again.json()["code"] == "paper_order_not_pending"
    body = (await client.get(f"{API}/portfolio", headers=auth_headers)).json()
    assert body["reserved_cash"] == 0 and body["available_cash"] == 100_000
    listed = (await client.get(f"{API}/orders?status=cancelled", headers=auth_headers)).json()
    assert len(listed["items"]) == 1 and listed["next_cursor"] is None


async def test_validation(client: AsyncClient, auth_headers: dict[str, str], stocks: dict[str, Stock], market: respx.Route,
                          db: AsyncSession, exchanges: dict[str, int]) -> None:
    for bad in ({"symbol": "AAPL", "side": "buy", "qty": 0}, {"symbol": "AAPL", "side": "buy", "qty": 1.5},
                {"symbol": "AAPL", "side": "short", "qty": 1}, {"symbol": "AAPL", "side": "buy", "qty": 1, "type": "limit"},
                {"symbol": "AAPL", "side": "buy", "qty": 1, "client_order_id": "x"}):
        assert (await client.post(f"{API}/orders", headers=auth_headers, json=bad)).status_code == 422, bad
    resp = await client.post(f"{API}/orders", headers=auth_headers, json={"symbol": "NOPE", "side": "buy", "qty": 1})
    assert resp.status_code == 404
    await add_stock(db, exchanges["KOSPI"], "005930", "Samsung Electronics")
    resp = await client.post(f"{API}/orders", headers=auth_headers, json={"symbol": "005930", "side": "buy", "qty": 1})
    assert resp.status_code == 422 and resp.json()["code"] == "paper_us_only"
    resp = await client.post(f"{API}/orders", headers=auth_headers, json={"symbol": "AAPL", "side": "buy", "qty": 2_000_000})
    assert resp.status_code == 422 and resp.json()["code"] == "paper_bad_qty"
    resp = await client.post(f"{API}/orders", headers=auth_headers, json={"symbol": "AAPL", "side": "sell", "qty": 1})
    assert resp.status_code == 409 and resp.json()["code"] == "paper_insufficient_shares"
    resp = await client.post(f"{API}/orders", headers=auth_headers, json={"symbol": "AAPL", "side": "buy", "qty": 999})
    assert resp.status_code == 409 and resp.json()["code"] == "paper_insufficient_cash"
    assert (await client.post(f"{API}/portfolio/reset", headers=auth_headers, json={"confirm": False})).status_code == 422


async def test_no_price_is_503(client: AsyncClient, auth_headers: dict[str, str], stocks: dict[str, Stock],
                               respx_mock: respx.MockRouter) -> None:
    respx_mock.get(f"{FINNHUB}/quote").mock(return_value=httpx.Response(500))
    resp = await client.post(f"{API}/orders", headers=auth_headers, json={"symbol": "AAPL", "side": "buy", "qty": 1})
    assert resp.status_code == 503 and resp.json()["code"] == "paper_no_quote"


async def test_other_users_orders_are_404(
    client: AsyncClient, auth_headers: dict[str, str], stocks: dict[str, Stock], market: respx.Route
) -> None:
    order = (await client.post(f"{API}/orders", headers=auth_headers, json={"symbol": "AAPL", "side": "buy", "qty": 1})).json()
    bob = await auth_for(client, "bob@example.com")
    resp = await client.delete(f"{API}/orders/{order['id']}", headers=bob)
    assert resp.status_code == 404 and resp.json()["code"] == "paper_order_not_found"
    assert (await client.get(f"{API}/orders", headers=bob)).json()["items"] == []
    # The same client_order_id from another user is a different order.
    same = {"symbol": "AAPL", "side": "buy", "qty": 1, "client_order_id": "shared-id-1"}
    a = await client.post(f"{API}/orders", headers=auth_headers, json=same)
    b = await client.post(f"{API}/orders", headers=bob, json=same)
    assert a.status_code == b.status_code == 201 and a.json()["id"] != b.json()["id"]


async def test_orders_pagination(client: AsyncClient, auth_headers: dict[str, str], stocks: dict[str, Stock],
                                 market: respx.Route) -> None:
    ids = [(await client.post(f"{API}/orders", headers=auth_headers, json={"symbol": "AAPL", "side": "buy", "qty": 1})).json()["id"]
           for _ in range(3)]
    page = (await client.get(f"{API}/orders?limit=2", headers=auth_headers)).json()
    assert [o["id"] for o in page["items"]] == ids[::-1][:2] and page["next_cursor"] == ids[1]
    rest = (await client.get(f"{API}/orders?limit=2&cursor={page['next_cursor']}", headers=auth_headers)).json()
    assert [o["id"] for o in rest["items"]] == [ids[0]] and rest["next_cursor"] is None


# ============================================================================ fills


async def test_fill_after_delay_with_a_fresh_quote(
    session_factory: async_sessionmaker[AsyncSession], db: AsyncSession, alice: User
) -> None:
    order = await place(db, alice, qty=10, price=100)
    assert order.fill_after == NOW + timedelta(minutes=15)

    early = await fill(session_factory, {"AAPL": 101}, NOW + timedelta(minutes=14))
    assert early.due == 0 and early.filled == 0
    # Due, but the quote is from before fill_after: wait (never fill at an older price).
    waiting = await fill(session_factory, {"AAPL": 101}, NOW + timedelta(minutes=16), ts=NOW + timedelta(minutes=10))
    assert waiting.filled == 0 and waiting.waiting == 1
    # Due, but the quote is stale (last-known-good after a provider error): wait.
    stale = await fill(session_factory, {"AAPL": 101}, NOW + timedelta(minutes=16), stale=True)
    assert stale.filled == 0 and stale.waiting == 1

    done = await fill(session_factory, {"AAPL": 101}, NOW + timedelta(minutes=16))
    assert done.filled == 1
    db.expire_all()
    row = await db.get(PaperOrder, order.id)
    assert row is not None and row.status is PaperOrderStatus.filled
    assert row.fill_price == Decimal("101.0505") and row.amount == Decimal("1010.51") and row.fee == Decimal("1.01")
    portfolio = await assert_invariant(db, alice)
    assert portfolio.cash == Decimal("100000") - Decimal("1011.52") and portfolio.reserved_cash == 0
    position = (await db.scalars(select(PaperPosition))).one()
    assert position.qty == 10 and position.avg_cost == Decimal("101.1520")  # fee included in the cost
    note = (await db.scalars(select(Notification))).one()
    assert note.data["type"] == "paper_fill" and note.data["status"] == "filled" and note.data["symbol"] == "AAPL"
    assert "virtual" in note.message.lower() and "No real trade" in note.message

    again = await fill(session_factory, {"AAPL": 101}, NOW + timedelta(minutes=17))
    assert again.due == 0  # filled once only


async def test_closed_market_does_not_fill(
    session_factory: async_sessionmaker[AsyncSession], db: AsyncSession, alice: User
) -> None:
    friday_evening = datetime(2026, 12, 11, 22, 0, tzinfo=UTC)  # 17:00 New York
    order = await place(db, alice, now=friday_evening)
    assert order.fill_after == datetime(2026, 12, 14, 14, 45, tzinfo=UTC)  # Monday 09:45 New York
    saturday = datetime(2026, 12, 12, 16, 0, tzinfo=UTC)
    summary = await fill(session_factory, {"AAPL": 100}, saturday)
    assert summary.market_open is False and summary.due == 0
    monday = datetime(2026, 12, 14, 14, 46, tzinfo=UTC)
    # Friday's closing price (quote time before Monday's fill_after) is never used.
    assert (await fill(session_factory, {"AAPL": 100}, monday, ts=friday_evening)).filled == 0
    assert (await fill(session_factory, {"AAPL": 100}, monday)).filled == 1


async def test_one_provider_call_per_symbol(
    session_factory: async_sessionmaker[AsyncSession], db: AsyncSession, alice: User, client: AsyncClient
) -> None:
    for _ in range(5):
        await place(db, alice, qty=1)
    bob = await user_by_email(db, (await auth_for(client, "bob@example.com")) and "bob@example.com")
    await place(db, bob, "MSFT", qty=1)
    fetch = fetcher({"AAPL": 100, "MSFT": 300}, ts=NOW + timedelta(minutes=16))
    summary = await paper.fill_paper_orders(session_factory, fetch, now=NOW + timedelta(minutes=16))
    assert summary.filled == 6 and sorted(fetch.calls) == ["AAPL", "MSFT"]  # type: ignore[attr-defined]


async def test_provider_error_for_one_symbol_does_not_stop_others(
    session_factory: async_sessionmaker[AsyncSession], db: AsyncSession, alice: User
) -> None:
    await place(db, alice, "AAPL", qty=1)
    await place(db, alice, "MSFT", qty=1, price=300)
    summary = await fill(session_factory, {"AAPL": ProviderError("finnhub", "HTTP 500"), "MSFT": 300},
                         NOW + timedelta(minutes=16))
    assert summary.filled == 1 and summary.quote_errors == 1 and summary.waiting == 1
    await assert_invariant(db, alice)


async def test_insufficient_cash_at_fill_time_is_rejected(
    session_factory: async_sessionmaker[AsyncSession], db: AsyncSession, alice: User
) -> None:
    order = await place(db, alice, qty=900, price=100)  # reserves ~94,6xx of 100,000
    summary = await fill(session_factory, {"AAPL": 150}, NOW + timedelta(minutes=16))  # +50 %: 135,000 needed
    assert summary.rejected == 1
    db.expire_all()
    row = await db.get(PaperOrder, order.id)
    assert row is not None and row.status is PaperOrderStatus.rejected and row.reject_reason == "insufficient_cash"
    portfolio = await assert_invariant(db, alice)
    assert portfolio.cash == Decimal("100000") and portfolio.reserved_cash == 0
    note = (await db.scalars(select(Notification))).one()
    assert note.data["status"] == "rejected" and "not enough virtual cash" in note.message


async def test_sells_never_oversell_and_realize_pnl(
    session_factory: async_sessionmaker[AsyncSession], db: AsyncSession, alice: User
) -> None:
    await place(db, alice, qty=10, price=100)
    await fill(session_factory, {"AAPL": 100}, NOW + timedelta(minutes=16))  # 10 @ 100.05 + $1.00 fee
    later = NOW + timedelta(minutes=30)
    await place(db, alice, side="sell", qty=6, price=110, now=later)
    with pytest.raises(Exception) as exc:
        await place(db, alice, side="sell", qty=5, price=110, now=later)  # only 4 left unreserved
    assert getattr(exc.value, "code", None) == "paper_insufficient_shares"
    await place(db, alice, side="sell", qty=4, price=110, now=later)
    await assert_invariant(db, alice)

    summary = await fill(session_factory, {"AAPL": 110}, later + timedelta(minutes=16))
    assert summary.filled == 2
    db.expire_all()
    portfolio = await assert_invariant(db, alice)
    assert (await db.scalar(select(func.count()).select_from(PaperPosition))) == 0  # sold out: removed
    # Cost 1001.50 (10 x 100.05 + 1.00). Sales: 6 x 109.945 = 659.67 - 1.00, 4 x 109.945 = 439.78 - 1.00.
    assert portfolio.realized_pnl == Decimal("659.67") + Decimal("439.78") - 2 - Decimal("1001.50")
    assert portfolio.cash - portfolio.starting_cash == portfolio.realized_pnl
    sells = (await db.scalars(select(PaperOrder).where(PaperOrder.side == PaperOrderSide.sell))).all()
    assert all(o.realized_pnl is not None for o in sells)


async def test_equity_equals_cash_plus_positions_and_pnl_adds_up(
    session_factory: async_sessionmaker[AsyncSession], db: AsyncSession, alice: User
) -> None:
    await place(db, alice, qty=10, price=100)
    await place(db, alice, "MSFT", qty=3, price=300)
    await fill(session_factory, {"AAPL": 100, "MSFT": 300}, NOW + timedelta(minutes=16))
    await place(db, alice, side="sell", qty=4, price=120, now=NOW + timedelta(minutes=20))
    await fill(session_factory, {"AAPL": 120}, NOW + timedelta(minutes=40))

    async def prices(symbols: list[str]) -> dict[str, Fetched[Quote]]:
        values = {"AAPL": 125.0, "MSFT": 290.0}
        return {s: Fetched(quote(s, values[s], NOW), cached=True, stale=False, as_of=NOW) for s in symbols}

    await db.refresh(alice)
    view = await paper.portfolio_view(db, alice, prices, now=NOW + timedelta(hours=1))
    assert view.equity == view.cash + view.positions_value
    assert view.total_pnl == view.realized_pnl + view.unrealized_pnl
    aapl = next(p for p in view.positions if p.symbol == "AAPL")
    assert aapl.qty == 6 and aapl.market_value == Decimal("750.00")
    await assert_invariant(db, alice)


async def test_position_without_any_price_is_valued_at_cost(
    session_factory: async_sessionmaker[AsyncSession], db: AsyncSession, alice: User
) -> None:
    await place(db, alice, qty=2)
    await fill(session_factory, {"AAPL": 100}, NOW + timedelta(minutes=16))

    async def nothing(symbols: list[str]) -> dict[str, Fetched[Quote]]:
        return {}

    await db.refresh(alice)
    view = await paper.portfolio_view(db, alice, nothing)
    assert view.positions[0].price is None and view.positions[0].unrealized_pnl is None
    assert view.equity == view.starting_cash - view.positions[0].cost_basis + view.positions[0].cost_basis


async def test_cancelled_order_is_not_filled(
    session_factory: async_sessionmaker[AsyncSession], db: AsyncSession, alice: User
) -> None:
    order = await place(db, alice)
    await db.refresh(alice)
    await paper.cancel_order(db, alice, order.id)
    assert (await fill(session_factory, {"AAPL": 100}, NOW + timedelta(minutes=16))).due == 0
    await assert_invariant(db, alice)


async def test_old_pending_orders_expire(
    session_factory: async_sessionmaker[AsyncSession], db: AsyncSession, alice: User
) -> None:
    order = await place(db, alice)
    assert order.expires_at == datetime(2026, 12, 15, 21, 0, tzinfo=UTC)  # 5 sessions later, at the close
    # No fresh quote for a week: the order expires and the cash is released.
    summary = await fill(session_factory, {"AAPL": ProviderError("finnhub", "down")}, datetime(2026, 12, 15, 21, 5, tzinfo=UTC))
    assert summary.expired == 1
    db.expire_all()
    assert (await db.get(PaperOrder, order.id)).status is PaperOrderStatus.expired  # type: ignore[union-attr]
    portfolio = await assert_invariant(db, alice)
    assert portfolio.reserved_cash == 0
    assert (await db.scalars(select(Notification))).one().data["status"] == "expired"


# ============================================================================ limits


async def test_limits(
    session_factory: async_sessionmaker[AsyncSession], db: AsyncSession, alice: User, monkeypatch: pytest.MonkeyPatch,
    stocks: dict[str, Stock],
) -> None:
    monkeypatch.setattr(settings, "PAPER_MAX_PENDING_ORDERS", 2)
    await place(db, alice, qty=1)
    await place(db, alice, qty=1)
    with pytest.raises(Exception) as exc:
        await place(db, alice, qty=1)
    assert getattr(exc.value, "code", None) == "paper_pending_limit"

    monkeypatch.setattr(settings, "PAPER_MAX_PENDING_ORDERS", 20)
    monkeypatch.setattr(settings, "PAPER_MAX_POSITIONS", 1)
    with pytest.raises(Exception) as exc:
        await place(db, alice, "MSFT", qty=1)  # a pending buy of AAPL already takes the only slot
    assert getattr(exc.value, "code", None) == "paper_position_limit"
    await place(db, alice, qty=1)  # more of the same stock is fine

    monkeypatch.setattr(settings, "PAPER_MAX_ORDERS_PER_DAY", 3)
    with pytest.raises(Exception) as exc:
        await place(db, alice, qty=1)
    assert getattr(exc.value, "code", None) == "paper_daily_limit"
    # The daily count resets at midnight New York time.
    await place(db, alice, qty=1, now=datetime(2026, 12, 9, 15, 0, tzinfo=UTC))


async def test_daily_limit_counts_orders_from_before_a_reset(
    db: AsyncSession, alice: User, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "PAPER_MAX_ORDERS_PER_DAY", 2)
    await place(db, alice, qty=1)
    await place(db, alice, qty=1)
    await db.refresh(alice)
    await paper.reset_portfolio(db, alice, now=NOW)
    with pytest.raises(Exception) as exc:
        await place(db, alice, qty=1)
    assert getattr(exc.value, "code", None) == "paper_daily_limit"


# ============================================================================ reset


async def test_reset_archives_and_limits(
    client: AsyncClient, auth_headers: dict[str, str], stocks: dict[str, Stock], market: respx.Route,
    session_factory: async_sessionmaker[AsyncSession], db: AsyncSession,
) -> None:
    alice = await user_by_email(db)
    await place(db, alice, qty=5)
    await fill(session_factory, {"AAPL": 100}, NOW + timedelta(minutes=16))
    await client.post(f"{API}/orders", headers=auth_headers, json={"symbol": "AAPL", "side": "buy", "qty": 1})

    resp = await client.post(f"{API}/portfolio/reset", headers=auth_headers, json={"confirm": True})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["cash"] == 100_000 and body["positions"] == [] and body["pending_orders"] == [] and body["resets_left"] == 2
    db.expire_all()
    old = (await db.scalars(select(PaperPortfolio).where(PaperPortfolio.status == PaperPortfolioStatus.archived))).one()
    assert old.archived_at is not None and old.reserved_cash == 0
    assert (await db.scalars(select(PaperOrder).where(PaperOrder.status == PaperOrderStatus.pending))).all() == []
    assert old.cash == await ledger_sum(db, old.id)  # the archive keeps its history
    audit = (await db.scalars(select(AuditLog).where(AuditLog.event == AuditEvent.paper_reset))).one()
    assert audit.user_id == inspect(alice).identity[0] and audit.details["channel"] == "web"

    for _ in range(2):
        assert (await client.post(f"{API}/portfolio/reset", headers=auth_headers, json={"confirm": True})).status_code == 200
    resp = await client.post(f"{API}/portfolio/reset", headers=auth_headers, json={"confirm": True})
    assert resp.status_code == 429 and resp.json()["code"] == "paper_reset_limit"
    assert (await client.get(f"{API}/portfolio", headers=auth_headers)).json()["next_reset_at"] is not None


async def test_reset_allowed_again_after_30_days(db: AsyncSession, alice: User, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "PAPER_RESETS_PER_30_DAYS", 1)
    await paper.ensure_portfolio(db, alice.id)
    await db.refresh(alice)
    await paper.reset_portfolio(db, alice, now=NOW)
    await db.refresh(alice)
    with pytest.raises(Exception):
        await paper.reset_portfolio(db, alice, now=NOW + timedelta(days=29))
    await db.refresh(alice)
    await paper.reset_portfolio(db, alice, now=NOW + timedelta(days=30, minutes=1))


async def test_fill_skips_an_archived_portfolio(
    session_factory: async_sessionmaker[AsyncSession], db: AsyncSession, alice: User
) -> None:
    await place(db, alice)
    await db.refresh(alice)
    await paper.reset_portfolio(db, alice, now=NOW + timedelta(minutes=1))
    assert (await fill(session_factory, {"AAPL": 100}, NOW + timedelta(minutes=16))).filled == 0


# ============================================================================ cleanup


async def test_account_deletion_removes_paper_data(
    client: AsyncClient, auth_headers: dict[str, str], session_factory: async_sessionmaker[AsyncSession],
    db: AsyncSession, alice: User,
) -> None:
    await place(db, alice, qty=1)
    await fill(session_factory, {"AAPL": 100}, NOW + timedelta(minutes=16))
    await place(db, alice, qty=1, now=NOW + timedelta(minutes=20))
    await db.refresh(alice)
    await paper.reset_portfolio(db, alice, now=NOW + timedelta(minutes=21))
    resp = await client.post("/api/v1/users/me/delete", headers=auth_headers, json={"password": PASSWORD})
    assert resp.status_code == 204, resp.text
    for model in (PaperPortfolio, PaperOrder, PaperPosition, PaperCashLedger):
        assert await db.scalar(select(func.count()).select_from(model)) == 0, model


# ============================================================================ worker wrapper, admin


async def test_run_wrapper_is_off_when_disabled_and_locked(
    session_factory: async_sessionmaker[AsyncSession], redis: fakeredis.FakeAsyncRedis, monkeypatch: pytest.MonkeyPatch
) -> None:
    fetch = fetcher({})
    monkeypatch.setattr(settings, "PAPER_TRADING_ENABLED", "off")
    assert await paper.run_fill_paper_orders(session_factory, redis, fetch) is None
    monkeypatch.setattr(settings, "PAPER_TRADING_ENABLED", "on")
    assert await paper.run_fill_paper_orders(session_factory, redis, fetch, min_interval=30) is not None
    assert await paper.run_fill_paper_orders(session_factory, redis, fetch, min_interval=30) is None  # too soon
    await redis.set(paper.RUN_LOCK_KEY, "other")
    assert await paper.run_fill_paper_orders(session_factory, redis, fetch, min_interval=0) is None  # still running


async def test_admin_numbers(
    session_factory: async_sessionmaker[AsyncSession], db: AsyncSession, alice: User, redis: fakeredis.FakeAsyncRedis
) -> None:
    await place(db, alice, qty=1)
    await place(db, alice, qty=900)
    await fill(session_factory, {"AAPL": 150}, NOW + timedelta(minutes=16))
    await place(db, alice, qty=1, now=NOW + timedelta(minutes=20))
    stats = await paper.admin_stats(db, NOW + timedelta(minutes=30))
    assert stats == {"portfolios": 1, "orders_24h": 3, "fills_24h": 1, "rejects_24h": 1, "expired_24h": 0,
                     "pending": 1, "resets_24h": 0}
    data = await admin_report.collect(db, redis, NOW + timedelta(minutes=30))
    text = admin_report.render(data)
    assert "Paper trading</b> (on) portfolios 1 · orders 3 · fills 1 · rejects 1 (24 h) · pending 1" in text
    assert "provider calls in the last minute: finnhub 0/50" in text


async def test_admin_status_has_a_paper_section(client: AsyncClient, db: AsyncSession, redis: fakeredis.FakeAsyncRedis) -> None:
    from app.services import admin_status

    snapshot = await admin_status.collect(db, redis)
    assert snapshot["paper"]["mode"] == "on" and snapshot["paper"]["level"] == "ok"


# ============================================================================ messages


@pytest.mark.parametrize("language", list(TEMPLATES))
@pytest.mark.parametrize("status", ["filled", "rejected", "expired"])
def test_fill_messages_in_every_language(language: str, status: str) -> None:
    data = {"type": "paper_fill", "symbol": "AAPL", "side": "sell", "qty": 3, "status": status, "price": "101.0505",
            "amount": "303.15", "fee": "1.00", "realized_pnl": "-12.50", "reason": "insufficient_cash"}
    text = render_paper(data, language)
    assert "AAPL" in text and "3" in text and text.endswith(TEMPLATES[language]["footer"])
    if status == "filled":
        assert "$101.05" in text and "-$12.50" in text
    assert "{" not in text  # every placeholder filled
    assert set(TEMPLATES[language]) == set(TEMPLATES["en"])


def test_sender_renders_paper_notifications_escaped() -> None:
    from app.services.telegram_sender import render

    note = Notification(message="stored", data={"type": "paper_fill", "symbol": "<b>X", "side": "buy", "qty": 1,
                                                 "status": "filled", "price": "1", "amount": "1", "fee": "1"})
    text = render(note, "ko")
    assert text.startswith("\U0001f9ea <b>모의 거래") and "&lt;b&gt;X" in text and "<b>X" not in text


# ============================================================================ bot (internal routes)


def bot(telegram_id: int) -> dict[str, str]:
    return {"X-Bot-Secret": BOT_SECRET, "X-Telegram-Id": str(telegram_id)}


async def link(db: AsyncSession, email: str, telegram_id: int) -> User:
    user = await user_by_email(db, email)
    user.telegram_id = telegram_id
    await db.commit()
    return user


async def test_bot_two_step_order_and_reset(
    client: AsyncClient, auth_headers: dict[str, str], stocks: dict[str, Stock], market: respx.Route, db: AsyncSession
) -> None:
    await link(db, "alice@example.com", 111)
    await auth_for(client, "bob@example.com")
    await link(db, "bob@example.com", 222)

    resp = await client.post("/api/v1/internal/telegram/paper/orders/prepare", headers=bot(111),
                             json={"symbol": "aapl", "side": "buy", "qty": 2})
    assert resp.status_code == 200, resp.text
    prepared = resp.json()
    assert prepared["estimate"]["total"] == 201.1 and len(prepared["token"]) == 16
    assert await db.scalar(select(func.count()).select_from(PaperOrder)) == 0

    token = prepared["token"]
    other = await client.post(f"/api/v1/internal/telegram/paper/confirm/{token}", headers=bot(222))
    assert other.status_code == 410  # Bob can't use Alice's button (and it is used up)
    prepared = (await client.post("/api/v1/internal/telegram/paper/orders/prepare", headers=bot(111),
                                  json={"symbol": "AAPL", "side": "buy", "qty": 2})).json()
    await client.post(f"/api/v1/internal/telegram/paper/confirm/{prepared['token']}/cancel", headers=bot(222))  # not his
    done = await client.post(f"/api/v1/internal/telegram/paper/confirm/{prepared['token']}", headers=bot(111))
    assert done.status_code == 200 and done.json()["action"] == "order" and done.json()["order"]["status"] == "pending"
    assert done.json()["order"]["client_order_id"] == f"tg-{prepared['token']}"
    replay = await client.post(f"/api/v1/internal/telegram/paper/confirm/{prepared['token']}", headers=bot(111))
    assert replay.status_code == 410

    orders = (await client.get("/api/v1/internal/telegram/paper/orders?status=pending", headers=bot(111))).json()
    assert len(orders["items"]) == 1
    cancel = await client.delete(f"/api/v1/internal/telegram/paper/orders/{orders['items'][0]['id']}", headers=bot(222))
    assert cancel.status_code == 404
    cancel = await client.delete(f"/api/v1/internal/telegram/paper/orders/{orders['items'][0]['id']}", headers=bot(111))
    assert cancel.status_code == 200 and cancel.json()["status"] == "cancelled"

    portfolio = (await client.get("/api/v1/internal/telegram/paper/portfolio", headers=bot(111))).json()
    assert portfolio["cash"] == 100_000

    reset = (await client.post("/api/v1/internal/telegram/paper/reset/prepare", headers=bot(111))).json()
    assert reset["resets_left"] == 3
    cancelled = await client.post(f"/api/v1/internal/telegram/paper/confirm/{reset['token']}/cancel", headers=bot(111))
    assert cancelled.status_code == 204
    assert (await client.post(f"/api/v1/internal/telegram/paper/confirm/{reset['token']}", headers=bot(111))).status_code == 410
    reset = (await client.post("/api/v1/internal/telegram/paper/reset/prepare", headers=bot(111))).json()
    done = await client.post(f"/api/v1/internal/telegram/paper/confirm/{reset['token']}", headers=bot(111))
    assert done.status_code == 200 and done.json() == {"action": "reset", "order": None}
    audit = (await db.scalars(select(AuditLog).where(AuditLog.event == AuditEvent.paper_reset))).one()
    assert audit.details["channel"] == "telegram"


async def test_bot_routes_need_a_secret_and_a_link(client: AsyncClient, auth_headers: dict[str, str]) -> None:
    resp = await client.get("/api/v1/internal/telegram/paper/portfolio", headers={"X-Telegram-Id": "111"})
    assert resp.status_code in (401, 403)
    resp = await client.get("/api/v1/internal/telegram/paper/portfolio", headers=bot(999))
    assert resp.status_code == 401
    bad = await client.post("/api/v1/internal/telegram/paper/confirm/not-a-token!", headers=bot(999))
    assert bad.status_code in (401, 404, 422)


async def test_bot_respects_the_mode(
    client: AsyncClient, auth_headers: dict[str, str], db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    await link(db, "alice@example.com", 111)
    monkeypatch.setattr(settings, "PAPER_TRADING_ENABLED", "superadmin")
    resp = await client.get("/api/v1/internal/telegram/paper/portfolio", headers=bot(111))
    assert resp.status_code == 404 and resp.json()["code"] == "paper_disabled"


# ============================================================================ development fill script


async def test_fill_can_be_limited_to_one_portfolio(
    session_factory: async_sessionmaker[AsyncSession], db: AsyncSession, alice: User, client: AsyncClient
) -> None:
    await auth_for(client, "bob@example.com")
    bob = await user_by_email(db, "bob@example.com")
    await place(db, alice, qty=1, price=100)
    await place(db, bob, qty=1, price=100)
    await db.refresh(alice)
    mine = await paper.ensure_portfolio(db, inspect(alice).identity[0])
    summary = await paper.fill_paper_orders(
        session_factory, fetcher({"AAPL": 100}, ts=NOW + timedelta(minutes=16)), now=NOW + timedelta(minutes=16),
        portfolio_id=mine.id,
    )
    assert summary.due == 1 and summary.filled == 1
    db.expire_all()
    statuses = sorted(o.status.value for o in await db.scalars(select(PaperOrder)))
    assert statuses == ["filled", "pending"]


async def test_paper_fill_script(session_factory: async_sessionmaker[AsyncSession], db: AsyncSession, alice: User,
                                 monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    from app.core import database
    from app.scripts import paper_fill

    monkeypatch.setattr(database, "SessionLocal", session_factory)
    order = await place(db, alice, qty=2, price=100)

    monkeypatch.setattr(settings, "ENV", "production")
    assert paper_fill.main(["--email", "alice@example.com", "--price", "123.45"]) == 2
    monkeypatch.setattr(settings, "ENV", "test")

    assert await paper_fill._run("nobody@example.com", Decimal("1")) == 1
    assert await paper_fill._run("ALICE@example.com", Decimal("123.45")) == 0
    assert "filled=1" in capsys.readouterr().out
    db.expire_all()
    row = await db.get(PaperOrder, order.id)
    assert row is not None and row.status is PaperOrderStatus.filled and row.fill_price == Decimal("123.5117")
    await assert_invariant(db, alice)
    assert await paper_fill._run("alice@example.com", Decimal("1")) == 0
    assert "no pending orders" in capsys.readouterr().out
