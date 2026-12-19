"""Dividend tracker: Massive parsing, stats, the three endpoints (Finnhub and Massive mocked),
the provider budget, and the opt-in ex-dividend reminder."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

import fakeredis
import httpx
import pytest
import respx
from httpx import AsyncClient
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models import Notification, PaperPortfolio, PaperPosition, Stock, User
from app.models.base import utcnow
from app.models.features import NotificationChannel, NotificationStatus
from app.providers.base import DividendEvent
from app.providers.errors import ProviderError
from app.providers.finnhub import parse_metrics
from app.providers.registry import build_providers
from app.services import dividends
from app.services.dividend_messages import render_dividend
from app.services.market_calendar import calendar
from app.services.market_data import MarketDataService
from app.services.telegram_sender import render
from tests.conftest import FINNHUB, MASSIVE, add_stock

API = "/api/v1"
TODAY = utcnow().date()
DIVIDENDS_URL = f"{MASSIVE}/v3/reference/dividends"


def row(ex: date, amount: float, *, freq: int | None = 4, pay: date | None = None, kind: str = "CD",
        ticker: str = "AAPL") -> dict[str, Any]:
    """One Massive dividend row."""
    return {"cash_amount": amount, "currency": "USD", "declaration_date": (ex - timedelta(days=10)).isoformat(),
            "dividend_type": kind, "ex_dividend_date": ex.isoformat(), "frequency": freq,
            "pay_date": (pay or ex + timedelta(days=4)).isoformat(), "record_date": ex.isoformat(), "ticker": ticker}


def quarterly(amounts: list[float], *, first_ex: date, ticker: str = "AAPL") -> list[dict[str, Any]]:
    """Rows every ~91 days going back from first_ex (newest first)."""
    return [row(first_ex - timedelta(days=91 * i), a, ticker=ticker) for i, a in enumerate(amounts)]


def ok(results: list[dict[str, Any]]) -> httpx.Response:
    return httpx.Response(200, json={"results": results, "status": "OK", "request_id": "x"})


def event(ex: date, amount: float, freq: int | None = 4, kind: str = "regular", pay: date | None = None) -> DividendEvent:
    return DividendEvent(ex_date=ex, pay_date=pay, amount=amount, frequency=freq, kind=kind)


class Market:
    """respx routes for Massive dividends (per ticker), Finnhub quotes and metrics."""

    def __init__(self, mock: respx.MockRouter) -> None:
        self.dividends: dict[str, list[dict[str, Any]] | httpx.Response] = {}
        self.prices: dict[str, float] = {}
        self.metrics: dict[str, dict[str, Any]] = {}
        self.massive = mock.get(DIVIDENDS_URL).mock(side_effect=self._dividends)
        self.quote = mock.get(f"{FINNHUB}/quote").mock(side_effect=self._quote)
        self.metric = mock.get(f"{FINNHUB}/stock/metric").mock(side_effect=self._metric)

    def _dividends(self, request: httpx.Request) -> httpx.Response:
        found = self.dividends.get(request.url.params["ticker"], [])
        return found if isinstance(found, httpx.Response) else ok(found)

    def _quote(self, request: httpx.Request) -> httpx.Response:
        price = self.prices.get(request.url.params["symbol"], 0)
        return httpx.Response(200, json={"c": price, "d": 0, "dp": 0, "t": 1_700_000_000})

    def _metric(self, request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"metric": self.metrics.get(request.url.params["symbol"], {})})

    def calls_for(self, ticker: str) -> int:
        return sum(1 for c in self.massive.calls if c.request.url.params["ticker"] == ticker)


@pytest.fixture
def market(respx_mock: respx.MockRouter) -> Market:
    return Market(respx_mock)


@pytest.fixture
def paper_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "PAPER_TRADING_ENABLED", "on")


async def hold(db: AsyncSession, positions: dict[str, tuple[int, float]], email: str = "alice@example.com") -> None:
    """Give the user an active paper portfolio holding {symbol: (qty, avg_cost)}."""
    user = (await db.execute(select(User).where(User.email == email))).scalar_one()
    portfolio = PaperPortfolio(user_id=user.id, starting_cash=Decimal(100_000), cash=Decimal(50_000))
    db.add(portfolio)
    await db.flush()
    for symbol, (qty, cost) in positions.items():
        stock = (await db.execute(select(Stock).where(Stock.symbol == symbol))).scalar_one()
        db.add(PaperPosition(portfolio_id=portfolio.id, stock_id=stock.id, qty=qty, avg_cost=Decimal(str(cost))))
    await db.commit()


async def watch(client: AsyncClient, headers: dict[str, str], symbols: list[str]) -> None:
    wl = (await client.post(f"{API}/watchlists", json={"name": "Main"}, headers=headers)).json()
    for s in symbols:
        resp = await client.post(f"{API}/watchlists/{wl['id']}/items", json={"symbol": s}, headers=headers)
        assert resp.status_code == 201, resp.text


# ============================================================================ providers


def test_parse_massive_dividends() -> None:
    from app.providers.massive import parse_dividends

    d = date(2026, 11, 12)
    events = parse_dividends({"status": "OK", "results": [
        row(d - timedelta(days=91), 0.26), row(d, 0.27), row(d, 0.27),  # a duplicate is kept once
        row(d, 1.0, kind="SC"), row(d - timedelta(days=30), 0.5, kind="LT", freq=0),
        {"ex_dividend_date": "bad", "cash_amount": 1}, {"ex_dividend_date": "2026-01-01", "cash_amount": 0},
        {"ex_dividend_date": "2026-01-01", "cash_amount": True}, "junk",
        {**row(d - timedelta(days=182), 0.25), "frequency": 3, "pay_date": None, "currency": "nonsense"},
    ]})
    assert [(e.ex_date, e.amount, e.kind) for e in events] == [
        (d, 0.27, "regular"), (d, 1.0, "special"), (d - timedelta(days=30), 0.5, "capital_gain"),
        (d - timedelta(days=91), 0.26, "regular"), (d - timedelta(days=182), 0.25, "regular"),
    ]
    assert events[0].pay_date == d + timedelta(days=4) and events[0].frequency == 4
    assert events[-1].frequency is None and events[-1].pay_date is None and events[-1].currency == "USD"
    with pytest.raises(ProviderError):
        parse_dividends({"status": "ERROR"})
    with pytest.raises(ProviderError):
        parse_dividends([])


async def test_massive_dividends_request_shape(respx_mock: respx.MockRouter, redis: fakeredis.FakeAsyncRedis) -> None:
    route = respx_mock.get(DIVIDENDS_URL).mock(return_value=ok([]))
    provider = build_providers(redis).require_dividends()
    assert await provider.get_dividends("KO", date(2022, 1, 1)) == []
    request = route.calls.last.request
    assert request.url.params["ticker"] == "KO" and request.url.params["ex_dividend_date.gte"] == "2022-01-01"
    assert request.headers["Authorization"].startswith("Bearer ") and "S3CRET" not in str(request.url)


def test_parse_metrics_dividend_fields() -> None:
    m = parse_metrics({"metric": {"currentDividendYieldTTM": 0.32, "dividendIndicatedAnnual": 1.08,
                                  "dividendGrowthRate5Y": 4.37, "payoutRatioTTM": 11.89}})
    assert (m.dividend_yield, m.dividend_per_share, m.dividend_growth_5y, m.payout_ratio) == (0.32, 1.08, 4.37, 11.89)
    assert parse_metrics({"metric": {}}).dividend_per_share is None  # ETFs: no metrics


# ============================================================================ stats


def test_summary_steady_quarterly_payer_uses_latest_times_frequency() -> None:
    today = date(2026, 12, 19)
    events = [event(date(2027, 2, 9), 0.27, pay=date(2027, 2, 12)), event(date(2026, 11, 12), 0.27, pay=date(2026, 11, 16)),
              event(date(2026, 8, 10), 0.27), event(date(2026, 5, 11), 0.27), event(date(2026, 2, 9), 0.26),
              event(date(2025, 11, 10), 0.26), event(date(2025, 8, 11), 0.26), event(date(2025, 5, 12), 0.25),
              event(date(2025, 2, 10), 0.25)]
    s = dividends.summarize(events, today)
    assert s.pays_dividend and s.frequency == 4 and s.annual_dividend == pytest.approx(1.08)
    assert s.next_ex_date == date(2027, 2, 9) and s.next_pay_date == date(2027, 2, 12) and s.next_amount == 0.27
    assert s.last_ex_date == date(2026, 11, 12) and s.ttm_dividend == pytest.approx(1.07)
    assert s.growth_1y == pytest.approx((1.07 / 1.02 - 1) * 100, abs=0.01)


@pytest.mark.parametrize(("amounts", "annual"), [
    ([0.27, 0.27, 0.27, 0.26], 1.08),  # raised last year: the new rate counts
    ([0.40, 0.40, 0.50, 0.50], 1.60),  # cut: the new rate counts
])
def test_summary_raise_or_cut_uses_the_latest_rate(amounts: list[float], annual: float) -> None:
    today = date(2026, 12, 19)
    events = [event(today - timedelta(days=30 + 91 * i), a) for i, a in enumerate(amounts)]
    assert dividends.summarize(events, today).annual_dividend == pytest.approx(annual)


def test_summary_variable_payer_uses_trailing_twelve_months() -> None:
    today = date(2026, 12, 19)  # SPY-like: quarterly but a different amount each time
    events = [event(date(2026, 12, 18), 2.34, pay=date(2027, 1, 29)), event(date(2026, 9, 18), 1.89),
              event(date(2026, 6, 18), 1.90), event(date(2026, 3, 20), 1.80)]
    s = dividends.summarize(events, today)
    assert s.annual_dividend == pytest.approx(2.34 + 1.89 + 1.90 + 1.80)
    assert s.next_ex_date is None and s.next_pay_date == date(2027, 1, 29) and s.next_amount == 2.34


def test_summary_infers_monthly_frequency_and_ignores_specials_and_capital_gains() -> None:
    today = date(2026, 12, 19)
    monthly = [event(today - timedelta(days=30 * i + 5), 0.25, freq=None) for i in range(12)]
    extras = [event(today - timedelta(days=40), 5.0, freq=0, kind="special"), event(today - timedelta(days=50), 2.0, kind="capital_gain")]
    s = dividends.summarize(monthly + extras, today)
    assert s.frequency == 12 and s.annual_dividend == pytest.approx(3.0)
    assert s.ttm_dividend == pytest.approx(3.0 + 5.0 + 2.0)  # everything actually paid


@pytest.mark.parametrize("events", [
    [],
    [event(date(2024, 3, 1), 0.5), event(date(2023, 12, 1), 0.5)],  # suspended two years ago
    [event(date(2026, 10, 1), 3.0, freq=0, kind="special")],  # a one-off special only
])
def test_summary_no_dividend(events: list[DividendEvent]) -> None:
    s = dividends.summarize(events, date(2026, 12, 19))
    assert s.pays_dividend is False and s.annual_dividend is None and s.frequency is None


# ============================================================================ GET /dividends/{symbol}


async def test_symbol_history_and_stats(client: AsyncClient, auth_headers: dict[str, str], market: Market) -> None:
    market.dividends["AAPL"] = quarterly([0.27, 0.27, 0.27, 0.27, 0.26], first_ex=TODAY + timedelta(days=20))
    market.prices["AAPL"] = 216.0
    market.metrics["AAPL"] = {"dividendGrowthRate5Y": 4.37, "payoutRatioTTM": 11.89, "dividendIndicatedAnnual": 1.08}

    resp = await client.get(f"{API}/dividends/aapl", headers=auth_headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    s = body["summary"]
    assert s["pays_dividend"] and s["frequency"] == 4 and s["annual_dividend"] == pytest.approx(1.08)
    assert s["next_ex_date"] == (TODAY + timedelta(days=20)).isoformat() and s["source"] == "massive"
    assert body["dividend_yield"] == pytest.approx(0.5) and body["price"] == 216.0
    assert body["growth_5y"] == 4.37 and body["payout_ratio"] == 11.89
    assert [h["ex_date"] for h in body["history"]] == sorted((h["ex_date"] for h in body["history"]), reverse=True)
    assert len(body["history"]) == 5 and "disclaimer" in body

    since = date.fromisoformat(market.massive.calls.last.request.url.params["ex_dividend_date.gte"])
    assert (TODAY - since).days >= 5 * 365  # five years of history
    await client.get(f"{API}/dividends/AAPL", headers=auth_headers)
    assert market.calls_for("AAPL") == 1  # cached for 12 h


@pytest.mark.parametrize("response", [ok([]), httpx.Response(404, json={"status": "NOT_FOUND"})])
async def test_symbol_without_dividends_is_not_an_error(
    client: AsyncClient, auth_headers: dict[str, str], market: Market, response: httpx.Response
) -> None:
    market.dividends["TSLA"] = response
    market.prices["TSLA"] = 400.0
    market.metrics["TSLA"] = {"payoutRatioTTM": 0}
    resp = await client.get(f"{API}/dividends/TSLA", headers=auth_headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["summary"]["pays_dividend"] is False and body["history"] == []
    assert body["dividend_yield"] is None and body["payout_ratio"] is None


async def test_symbol_falls_back_to_finnhub_when_massive_fails(
    client: AsyncClient, auth_headers: dict[str, str], market: Market
) -> None:
    market.dividends["KO"] = httpx.Response(500)
    market.prices["KO"] = 68.0
    market.metrics["KO"] = {"dividendIndicatedAnnual": 2.04, "currentDividendYieldTTM": 3.0}
    body = (await client.get(f"{API}/dividends/KO", headers=auth_headers)).json()
    assert body["summary"]["source"] == "finnhub" and body["summary"]["annual_dividend"] == 2.04
    assert body["dividend_yield"] == pytest.approx(3.0) and body["history"] == []

    market.dividends["PEP"] = httpx.Response(500)
    market.metric.mock(return_value=httpx.Response(500))
    resp = await client.get(f"{API}/dividends/PEP", headers=auth_headers)
    assert resp.status_code == 503  # nothing at all to show: the usual provider error


async def test_symbol_requires_login_and_a_valid_symbol(client: AsyncClient, auth_headers: dict[str, str]) -> None:
    assert (await client.get(f"{API}/dividends/AAPL")).status_code == 401
    assert (await client.get(f"{API}/dividends/A$PL", headers=auth_headers)).status_code == 422


# ============================================================================ GET /dividends/portfolio


@pytest.fixture
async def universe(db: AsyncSession, exchanges: dict[str, int]) -> None:
    for symbol, name in [("AAPL", "Apple Inc"), ("KO", "Coca-Cola Co"), ("TSLA", "Tesla Inc"), ("SPY", "SPDR S&P 500 ETF"),
                         ("MSFT", "Microsoft Corp"), ("PEP", "PepsiCo Inc"), ("JNJ", "Johnson & Johnson")]:
        await add_stock(db, exchanges["NASDAQ" if symbol in {"AAPL", "TSLA", "MSFT", "PEP"} else "NYSE"], symbol, name,
                        asset_type="ETP" if symbol == "SPY" else "Common Stock")


async def test_portfolio_income_yields_and_totals(
    client: AsyncClient, auth_headers: dict[str, str], market: Market, db: AsyncSession, universe: None, paper_on: None
) -> None:
    await hold(db, {"AAPL": (10, 150.0), "KO": (100, 50.0), "TSLA": (5, 200.0)})
    market.dividends["AAPL"] = quarterly([0.25, 0.25, 0.25, 0.25], first_ex=TODAY + timedelta(days=10))
    market.dividends["KO"] = quarterly([0.5, 0.5, 0.5, 0.5], first_ex=TODAY - timedelta(days=30))
    market.prices.update({"AAPL": 200.0, "KO": 62.5, "TSLA": 250.0})

    resp = await client.get(f"{API}/dividends/portfolio", headers=auth_headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    rows = {h["symbol"]: h for h in body["holdings"]}
    aapl, ko, tsla = rows["AAPL"], rows["KO"], rows["TSLA"]
    assert aapl["status"] == "ok" and aapl["annual_dividend"] == 1.0 and aapl["annual_income"] == 10.0
    assert aapl["yield_on_price"] == pytest.approx(0.5) and aapl["yield_on_cost"] == pytest.approx(1.0 / 150 * 100, abs=1e-3)
    assert aapl["next_ex_date"] == (TODAY + timedelta(days=10)).isoformat()
    assert ko["annual_income"] == 200.0 and ko["yield_on_price"] == pytest.approx(3.2) and ko["yield_on_cost"] == pytest.approx(4.0)
    assert ko["next_ex_date"] is None  # nothing declared yet
    assert tsla["status"] == "no_dividend" and tsla["annual_income"] is None

    totals = body["totals"]
    assert totals["annual_income"] == 210.0 and totals["monthly_income"] == 17.5 and totals["paying"] == 2
    value = 10 * 200 + 100 * 62.5 + 5 * 250
    assert totals["market_value"] == value and totals["portfolio_yield"] == pytest.approx(210 / value * 100, abs=1e-3)
    assert totals["cost_basis"] == 7500.0 and totals["yield_on_cost"] == pytest.approx(2.8)
    assert body["pending"] == 0 and body["paper_trading"] is True


async def test_portfolio_without_paper_trading_is_empty(
    client: AsyncClient, auth_headers: dict[str, str], market: Market, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "PAPER_TRADING_ENABLED", "off")
    body = (await client.get(f"{API}/dividends/portfolio", headers=auth_headers)).json()
    assert body["holdings"] == [] and body["paper_trading"] is False and body["totals"]["annual_income"] == 0
    assert body["totals"]["portfolio_yield"] is None and not market.massive.called


async def test_portfolio_spends_at_most_three_massive_calls_per_request(
    client: AsyncClient, auth_headers: dict[str, str], market: Market, db: AsyncSession, universe: None, paper_on: None,
    redis: fakeredis.FakeAsyncRedis,
) -> None:
    symbols = ["AAPL", "JNJ", "KO", "MSFT", "PEP"]
    await hold(db, {s: (1, 100.0) for s in symbols})
    for s in symbols:
        market.dividends[s] = quarterly([1.0] * 4, first_ex=TODAY - timedelta(days=5), ticker=s)
        market.prices[s] = 100.0
    market.metrics["PEP"] = {"dividendIndicatedAnnual": 5.42}  # Finnhub knows PEP's annual amount

    first = (await client.get(f"{API}/dividends/portfolio", headers=auth_headers)).json()
    assert market.massive.call_count == 3
    status = {h["symbol"]: (h["status"], h["source"]) for h in first["holdings"]}
    assert status == {"AAPL": ("ok", "massive"), "JNJ": ("ok", "massive"), "KO": ("ok", "massive"),
                      "MSFT": ("pending", None), "PEP": ("ok", "finnhub")}
    assert first["pending"] == 1

    # The shared limiter allows 4 Massive calls a minute: MSFT now; PEP is refused, keeps Finnhub's figure.
    second = (await client.get(f"{API}/dividends/portfolio", headers=auth_headers)).json()
    assert market.massive.call_count == 4 and second["pending"] == 0
    assert {h["symbol"]: h["source"] for h in second["holdings"]}["PEP"] == "finnhub"

    await redis.delete("provider_limit:massive")  # a minute later
    third = (await client.get(f"{API}/dividends/portfolio", headers=auth_headers)).json()
    assert market.massive.call_count == 5 and third["pending"] == 0  # cached ones are not asked again
    assert {h["source"] for h in third["holdings"]} == {"massive"}


# ============================================================================ GET /dividends/upcoming


async def test_upcoming_for_holdings_and_watchlist(
    client: AsyncClient, auth_headers: dict[str, str], market: Market, db: AsyncSession, universe: None, paper_on: None
) -> None:
    await hold(db, {"KO": (100, 50.0)})
    await watch(client, auth_headers, ["AAPL", "SPY", "TSLA"])
    market.prices.update({"AAPL": 1, "SPY": 1, "TSLA": 1, "KO": 1})
    market.dividends["KO"] = [row(TODAY - timedelta(days=3), 0.51, pay=TODAY + timedelta(days=12), ticker="KO"),
                              row(TODAY - timedelta(days=95), 0.51, ticker="KO")]
    market.dividends["AAPL"] = [row(TODAY + timedelta(days=5), 0.27, pay=TODAY + timedelta(days=40)),
                                row(TODAY - timedelta(days=86), 0.27)]
    market.dividends["SPY"] = [row(TODAY + timedelta(days=45), 1.9, ticker="SPY")]  # outside 30 days
    market.dividends["TSLA"] = []

    resp = await client.get(f"{API}/dividends/upcoming", headers=auth_headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert [(i["symbol"], i["date"]) for i in body["items"]] == [
        ("AAPL", (TODAY + timedelta(days=5)).isoformat()),  # ex-date ahead
        ("KO", (TODAY + timedelta(days=12)).isoformat()),  # ex-date passed: the pay date
    ]
    aapl, ko = body["items"]
    assert aapl["in_watchlist"] and not aapl["in_portfolio"] and aapl["expected_amount"] is None
    assert ko["in_portfolio"] and ko["shares"] == 100 and ko["expected_amount"] == 51.0 and ko["name"] == "Coca-Cola Co"
    assert body["expected_total"] == 51.0 and body["days"] == 30 and body["pending"] == 1  # 4 symbols, 3 fetches

    wide = (await client.get(f"{API}/dividends/upcoming", headers=auth_headers, params={"days": 90})).json()
    assert "SPY" in {i["symbol"] for i in wide["items"]}


@pytest.mark.parametrize("days", [0, 91, "x"])
async def test_upcoming_validates_days(client: AsyncClient, auth_headers: dict[str, str], days: object) -> None:
    resp = await client.get(f"{API}/dividends/upcoming", headers=auth_headers, params={"days": days})
    assert resp.status_code == 422


async def test_upcoming_with_nothing_held_or_watched_makes_no_call(
    client: AsyncClient, auth_headers: dict[str, str], market: Market
) -> None:
    body = (await client.get(f"{API}/dividends/upcoming", headers=auth_headers)).json()
    assert body["items"] == [] and body["pending"] == 0 and not market.massive.called


# ============================================================================ reminders


async def test_dividend_reminders_are_off_by_default_and_can_be_turned_on(client: AsyncClient, auth_headers: dict[str, str]) -> None:
    me = (await client.get(f"{API}/users/me", headers=auth_headers)).json()
    assert me["dividend_reminders"] is False
    resp = await client.patch(f"{API}/users/me", json={"dividend_reminders": True}, headers=auth_headers)
    assert resp.status_code == 200 and resp.json()["dividend_reminders"] is True
    assert resp.json()["earnings_reminders"] is True  # untouched


async def test_reminder_queued_once_the_evening_before_ex_date(
    client: AsyncClient, auth_headers: dict[str, str], market: Market, db: AsyncSession, universe: None,
    redis: fakeredis.FakeAsyncRedis, paper_on: None,
) -> None:
    await hold(db, {"KO": (100, 50.0)})
    await watch(client, auth_headers, ["AAPL", "TSLA"])
    await db.execute(update(User).values(telegram_id=4242))
    await db.commit()

    cal = calendar()
    now = datetime(2027, 1, 7, 17, 10, tzinfo=cal.tz).astimezone(UTC)  # Thursday 5:10 PM New York
    friday = date(2027, 1, 8)
    market.dividends["KO"] = [row(friday, 0.51, pay=date(2027, 1, 22), ticker="KO")]
    market.dividends["AAPL"] = [row(friday, 0.27, pay=date(2027, 1, 11)), row(friday, 9.0, kind="LT")]
    market.dividends["TSLA"] = []
    service = MarketDataService(redis, db, build_providers(redis))

    off = await dividends.queue_reminders(db, redis, service, now=now, cal=cal)
    assert off.symbols == 0 and off.queued == 0 and not market.massive.called  # opt-in: nobody yet

    resp = await client.patch(f"{API}/users/me", json={"dividend_reminders": True, "language": "ko"}, headers=auth_headers)
    assert resp.status_code == 200
    early = await dividends.queue_reminders(db, redis, service, now=now - timedelta(hours=3), cal=cal)
    assert early.due is False and early.symbols == 3 and early.fetched == 3  # warms the cache meanwhile

    summary = await dividends.queue_reminders(db, redis, service, now=now, cal=cal)
    assert summary.due and summary.target == friday and summary.queued == 1 and summary.fetched == 0
    again = await dividends.queue_reminders(db, redis, service, now=now, cal=cal)
    assert again.queued == 0 and again.skipped == 1

    rows = (await db.execute(select(Notification))).scalars().all()
    assert len(rows) == 1 and rows[0].channel == NotificationChannel.telegram and rows[0].status == NotificationStatus.queued
    assert rows[0].data == {"type": "dividend", "v": 1, "date": "2027-01-08", "items": [
        {"symbol": "AAPL", "amount": 0.27, "currency": "USD", "pay_date": "2027-01-11"},
        {"symbol": "KO", "amount": 0.51, "currency": "USD", "pay_date": "2027-01-22"},
    ]}
    html = render(rows[0], "ko")
    assert "내일 배당락일" in html and "AAPL: 주당 $0.27, 지급일 2027-01-11" in html


async def test_reminder_needs_telegram_linked(
    client: AsyncClient, auth_headers: dict[str, str], market: Market, db: AsyncSession, universe: None,
    redis: fakeredis.FakeAsyncRedis,
) -> None:
    await watch(client, auth_headers, ["AAPL"])
    await client.patch(f"{API}/users/me", json={"dividend_reminders": True}, headers=auth_headers)
    cal = calendar()
    market.dividends["AAPL"] = [row(date(2027, 1, 8), 0.27)]
    now = datetime(2027, 1, 7, 17, 0, tzinfo=cal.tz).astimezone(UTC)
    summary = await dividends.queue_reminders(db, redis, MarketDataService(redis, db, build_providers(redis)), now=now, cal=cal)
    assert summary.symbols == 0 and summary.queued == 0


def test_render_dividend_handles_bad_data_and_small_amounts() -> None:
    text = render_dividend({"type": "dividend", "date": "bad", "items": [
        {"symbol": "SPY", "amount": 0.0042, "pay_date": None}, {"symbol": "X", "amount": "1"}, "junk",
        {"symbol": "TD", "amount": 1.02, "currency": "CAD", "pay_date": "2027-01-31"},
    ]}, "xx")
    assert "on ?." in text and "SPY: $0.0042 per share, pay date not announced" in text
    assert "X: ? per share" in text and "TD: 1.02 CAD per share, paid 2027-01-31" in text
    assert render_dividend({"date": "2027-01-08", "items": [{"symbol": "A", "amount": 2}]}, "en").count("$2.00") == 1
