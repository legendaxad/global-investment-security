"""Dividend tracker: per-stock history and stats, income from the user's (virtual) paper
holdings, upcoming payouts for holdings and watchlists, and an opt-in Telegram reminder the
evening before an ex-dividend date.

Data: Massive /v3/reference/dividends (ex/pay dates, amounts, frequency), cached 12 h per
symbol. Finnhub's dividend endpoints are premium, so Finnhub /stock/metric (annual amount,
5-year growth, payout ratio) only adds to it, or stands in when Massive is unavailable.

Massive allows 4 calls a minute, shared with chart candles. So a request reads the cache
first (fresh, else the last-known-good copy) and fetches at most MAX_FETCHES_PER_REQUEST
symbols that have no entry; the rest are reported as pending and fill in on a later visit.

Watching and analysis only: income is what the virtual positions would receive.
"""

import asyncio
import logging
import uuid
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Literal

from pydantic import BaseModel
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models import (
    Notification,
    NotificationChannel,
    NotificationStatus,
    PaperPortfolio,
    PaperPortfolioStatus,
    PaperPosition,
    Stock,
    User,
    Watchlist,
    WatchlistItem,
)
from app.models.base import utcnow
from app.providers.base import DividendEvent, KeyMetrics, Quote
from app.providers.errors import ProviderError, SymbolNotFound
from app.services.dividend_messages import render_dividend
from app.services.earnings import REMINDER_LOCAL_HOUR, next_trading_day
from app.services.market_calendar import Calendar, calendar
from app.services.market_data import Fetched, MarketDataService, normalize_symbol
from app.services.paper import cached_prices

logger = logging.getLogger(__name__)

MAX_FETCHES_PER_REQUEST = 3  # Massive: 4 calls/min for the whole site, candles included
REMINDER_FETCHES_PER_RUN = 3  # the hourly reminder job warms the cache a few symbols at a time
REMINDED_TTL = 4 * 86400
UPCOMING_MAX_DAYS = 90
KNOWN_FREQUENCIES = {1, 2, 4, 12, 24, 52}

Source = Literal["massive", "finnhub"]


# ============================================================================ stats


class DividendSummary(BaseModel):
    """What a stock pays. Amounts are per share in USD; yields are percentages (1.5 = 1.5%).

    annual_dividend is the latest regular payment x frequency (the indicated rate) when the
    last year's payments only moved one way (flat, raised or cut), otherwise the sum of regular
    payments over the last twelve months (variable payers such as most ETFs). pays_dividend is
    False when nothing regular was paid recently.
    """

    pays_dividend: bool = False
    annual_dividend: float | None = None
    frequency: int | None = None
    ttm_dividend: float | None = None
    last_ex_date: date | None = None
    last_amount: float | None = None
    next_ex_date: date | None = None
    next_pay_date: date | None = None
    next_amount: float | None = None
    growth_1y: float | None = None
    source: Source | None = None


def _infer_frequency(regular_past: list[DividendEvent], today: date) -> int | None:
    """Payments a year from how many regular ex-dates fell in the last twelve months."""
    count = sum(1 for e in regular_past if e.ex_date > today - timedelta(days=365))
    if count >= 11:
        return 12
    if count >= 3:
        return 4
    return count or None


def _one_way(amounts: list[float]) -> bool:
    """True if the amounts never both rise and fall: a steady payer that may have raised or cut."""
    steps = [b - a for a, b in zip(amounts, amounts[1:], strict=False)]
    return all(d >= 0 for d in steps) or all(d <= 0 for d in steps)


def summarize(events: list[DividendEvent], today: date) -> DividendSummary:
    """Stats from a stock's dividend events (any order). No events: pays_dividend False."""
    if not events:
        return DividendSummary(source="massive")
    newest_first = sorted(events, key=lambda e: e.ex_date, reverse=True)
    regular = [e for e in newest_first if e.kind == "regular"]
    regular_past = [e for e in regular if e.ex_date <= today]
    past = [e for e in newest_first if e.ex_date <= today]
    year_ago = today - timedelta(days=365)

    declared = regular[0].frequency if regular else None
    frequency = declared if declared in KNOWN_FREQUENCIES else _infer_frequency(regular_past, today)

    ttm_regular = sum(e.amount for e in regular_past if e.ex_date > year_ago)
    prev_regular = sum(e.amount for e in regular_past if year_ago - timedelta(days=365) < e.ex_date <= year_ago)
    ttm_all = sum(e.amount for e in past if e.ex_date > year_ago)

    annual: float | None = None
    if regular:
        latest = regular[0]  # may be a declared, future payment
        # Still paying? The latest regular ex-date is within 1.5 payment periods (+ a month).
        period = 365 / frequency if frequency else 365
        if latest.ex_date >= today - timedelta(days=period * 1.5 + 30):
            recent = [e.amount for e in reversed(regular[: frequency or 1])]  # oldest first
            steady = _one_way(recent)
            if frequency and steady:
                annual = latest.amount * frequency
            elif ttm_regular > 0:
                annual = ttm_regular
            else:
                annual = latest.amount * (frequency or 1)

    upcoming_ex = sorted((e for e in newest_first if e.ex_date >= today), key=lambda e: e.ex_date)
    upcoming_pay = sorted((e for e in newest_first if e.pay_date and e.pay_date >= today), key=lambda e: e.pay_date)  # type: ignore[arg-type,return-value]
    next_event = upcoming_ex[0] if upcoming_ex else (upcoming_pay[0] if upcoming_pay else None)
    return DividendSummary(
        pays_dividend=bool(annual),
        annual_dividend=round(annual, 6) if annual else None,
        frequency=frequency if annual else None,
        ttm_dividend=round(ttm_all, 6) if ttm_all else None,
        last_ex_date=past[0].ex_date if past else None,
        last_amount=past[0].amount if past else None,
        next_ex_date=upcoming_ex[0].ex_date if upcoming_ex else None,
        next_pay_date=upcoming_pay[0].pay_date if upcoming_pay else None,
        next_amount=next_event.amount if next_event else None,
        growth_1y=round((ttm_regular / prev_regular - 1) * 100, 2) if ttm_regular and prev_regular else None,
        source="massive",
    )


def summary_from_metrics(metrics: KeyMetrics) -> DividendSummary:
    """A Finnhub-only summary (no dates) for when Massive has no data for us right now."""
    annual = metrics.dividend_per_share
    return DividendSummary(
        pays_dividend=bool(annual and annual > 0),
        annual_dividend=annual if annual and annual > 0 else None,
        source="finnhub",
    )


def pct(part: float | None, whole: float | None) -> float | None:
    if part is None or not whole or whole <= 0:
        return None
    return round(part / whole * 100, 4)


# ============================================================================ cache lookups


@dataclass
class Lookup:
    """Dividend events per symbol. pending: symbols with nothing cached that we could not
    fetch in this request (budget or provider error)."""

    events: dict[str, list[DividendEvent]] = field(default_factory=dict)
    pending: set[str] = field(default_factory=set)
    fetched: int = 0  # provider calls attempted
    stale: bool = False
    as_of: datetime | None = None


async def lookup_dividends(service: MarketDataService, symbols: Iterable[str],
                           max_fetches: int = MAX_FETCHES_PER_REQUEST) -> Lookup:
    """The cache first (fresh, else last-known-good); then at most `max_fetches` symbols
    without a fresh entry, in the order given. Never raises for provider trouble."""
    result = Lookup()
    refresh: list[str] = []
    for raw in dict.fromkeys(symbols):
        try:
            symbol = normalize_symbol(raw)
        except ValueError:
            continue
        peeked = await service.peek_dividends(symbol)
        if peeked is not None:
            _take(result, symbol, peeked)
        if peeked is None or peeked.stale:
            refresh.append(symbol)

    fetch_now = refresh[:max_fetches]
    result.fetched = len(fetch_now)
    outcomes = await asyncio.gather(*(service.get_dividends(s) for s in fetch_now), return_exceptions=True)
    for symbol, outcome in zip(fetch_now, outcomes, strict=True):
        if isinstance(outcome, SymbolNotFound):
            result.events[symbol] = []  # the provider does not know it: nothing paid
        elif isinstance(outcome, ProviderError):
            logger.info("dividends for %s unavailable: %s", symbol, outcome)
        elif isinstance(outcome, BaseException):
            raise outcome
        else:
            _take(result, symbol, outcome)
    result.pending = {s for s in refresh if s not in result.events}
    return result


def _take(result: Lookup, symbol: str, fetched: Fetched[list[DividendEvent]]) -> None:
    result.events[symbol] = fetched.value
    result.stale = result.stale or fetched.stale
    if result.as_of is None or fetched.as_of < result.as_of:
        result.as_of = fetched.as_of


async def _metrics(service: MarketDataService, symbol: str) -> KeyMetrics | None:
    try:
        return (await service.get_metrics(symbol)).value
    except (ProviderError, SymbolNotFound, ValueError):
        return None


# ============================================================================ holdings and watchlists


@dataclass
class Holding:
    symbol: str
    name: str
    qty: int
    avg_cost: float


async def paper_holdings(db: AsyncSession, user: User) -> list[Holding]:
    """Positions in the user's active (virtual money) portfolio; none if paper trading is off.
    Read-only: unlike /paper/portfolio this never creates a portfolio."""
    if not settings.paper_enabled_for(str(user.role)):
        return []
    rows = await db.execute(
        select(Stock.symbol, Stock.name, PaperPosition.qty, PaperPosition.avg_cost)
        .join(PaperPosition, PaperPosition.stock_id == Stock.id)
        .join(PaperPortfolio, PaperPortfolio.id == PaperPosition.portfolio_id)
        .where(PaperPortfolio.user_id == user.id, PaperPortfolio.status == PaperPortfolioStatus.active,
               PaperPosition.qty > 0)
        .order_by(Stock.symbol)
    )
    return [Holding(symbol, name, qty, float(avg_cost)) for symbol, name, qty, avg_cost in rows.all()]


async def watchlist_stocks(db: AsyncSession, user_id: uuid.UUID) -> dict[str, str]:
    """{symbol: name} for every stock in the user's watchlists."""
    rows = await db.execute(
        select(Stock.symbol, Stock.name)
        .join(WatchlistItem, WatchlistItem.stock_id == Stock.id)
        .join(Watchlist, Watchlist.id == WatchlistItem.watchlist_id)
        .where(Watchlist.user_id == user_id)
        .distinct()
    )
    return dict(rows.all())


# ============================================================================ GET /dividends/portfolio


class HoldingDividend(BaseModel):
    """One position. status: ok, no_dividend, or pending (data not loaded yet: try again shortly)."""

    symbol: str
    name: str
    qty: int
    avg_cost: float
    price: float | None
    market_value: float | None
    cost_basis: float
    status: Literal["ok", "no_dividend", "pending"]
    annual_dividend: float | None = None  # per share
    annual_income: float | None = None
    yield_on_price: float | None = None
    yield_on_cost: float | None = None
    frequency: int | None = None
    next_ex_date: date | None = None
    next_pay_date: date | None = None
    next_amount: float | None = None
    source: Source | None = None


class PortfolioTotals(BaseModel):
    annual_income: float
    monthly_income: float
    market_value: float
    cost_basis: float
    portfolio_yield: float | None  # annual income / market value of all priced holdings
    yield_on_cost: float | None  # annual income / cost basis of all holdings
    paying: int


class PortfolioDividends(BaseModel):
    holdings: list[HoldingDividend]
    totals: PortfolioTotals
    pending: int
    paper_trading: bool
    stale: bool
    as_of: datetime


async def portfolio_dividends(db: AsyncSession, service: MarketDataService, user: User,
                              *, today: date | None = None) -> PortfolioDividends:
    today = today or utcnow().date()
    holdings = await paper_holdings(db, user)
    symbols = [h.symbol for h in holdings]
    lookup = await lookup_dividends(service, symbols)
    quotes: dict[str, Fetched[Quote]] = await cached_prices(service)(symbols) if symbols else {}
    # Holdings Massive has no data for yet: Finnhub's annual figure (no dates) stands in.
    missing = [s for s in symbols if s not in lookup.events]
    fallback = dict(zip(missing, await asyncio.gather(*(_metrics(service, s) for s in missing)), strict=True))

    rows: list[HoldingDividend] = []
    income = value = cost = income_priced = 0.0
    for h in holdings:
        fetched = quotes.get(h.symbol)
        price = fetched.value.price if fetched else None
        cost_basis = round(h.avg_cost * h.qty, 2)
        market_value = round(price * h.qty, 2) if price else None
        row = HoldingDividend(symbol=h.symbol, name=h.name, qty=h.qty, avg_cost=h.avg_cost, price=price,
                              market_value=market_value, cost_basis=cost_basis, status="pending")
        summary: DividendSummary | None = None
        if h.symbol in lookup.events:
            summary = summarize(lookup.events[h.symbol], today)
        elif (metrics := fallback.get(h.symbol)) is not None and metrics.dividend_per_share:
            summary = summary_from_metrics(metrics)  # dates follow once Massive answers
        if summary is not None:
            row.source = summary.source
            row.status = "ok" if summary.pays_dividend else "no_dividend"
            if summary.pays_dividend and summary.annual_dividend:
                annual = summary.annual_dividend
                row.annual_dividend = annual
                row.annual_income = round(annual * h.qty, 2)
                row.yield_on_price = pct(annual, price)
                row.yield_on_cost = pct(annual, h.avg_cost)
                row.frequency = summary.frequency
                row.next_ex_date = summary.next_ex_date
                row.next_pay_date = summary.next_pay_date
                row.next_amount = summary.next_amount
                income += row.annual_income
                if market_value is not None:
                    income_priced += row.annual_income
        cost += cost_basis
        if market_value is not None:
            value += market_value
        rows.append(row)

    totals = PortfolioTotals(
        annual_income=round(income, 2),
        monthly_income=round(income / 12, 2),
        market_value=round(value, 2),
        cost_basis=round(cost, 2),
        portfolio_yield=pct(income_priced, value),
        yield_on_cost=pct(income, cost),
        paying=sum(1 for r in rows if r.status == "ok"),
    )
    return PortfolioDividends(
        holdings=rows, totals=totals, pending=sum(1 for r in rows if r.status == "pending"),
        paper_trading=settings.paper_enabled_for(str(user.role)), stale=lookup.stale,
        as_of=lookup.as_of or utcnow(),
    )


# ============================================================================ GET /dividends/upcoming


class UpcomingDividend(BaseModel):
    """One declared payout. date: the ex-date if it is still ahead, else the pay date.
    expected_amount: amount x shares held now (shares bought on or after the ex-date don't count)."""

    symbol: str
    name: str
    date: date
    ex_date: date
    pay_date: date | None
    amount: float
    currency: str
    frequency: int | None
    kind: str
    shares: int | None = None
    expected_amount: float | None = None
    in_portfolio: bool = False
    in_watchlist: bool = False


class UpcomingDividends(BaseModel):
    items: list[UpcomingDividend]
    days: int
    expected_total: float  # expected_amount of the items paid within the window
    pending: int
    stale: bool
    as_of: datetime


async def upcoming_dividends(db: AsyncSession, service: MarketDataService, user: User, days: int,
                             *, today: date | None = None) -> UpcomingDividends:
    """Declared ex-dates and pay dates in the next `days` days for holdings and watchlists."""
    today = today or utcnow().date()
    end = today + timedelta(days=days)
    holdings = {h.symbol: h for h in await paper_holdings(db, user)}
    watched = await watchlist_stocks(db, user.id)
    names = {**watched, **{s: h.name for s, h in holdings.items()}}
    lookup = await lookup_dividends(service, [*holdings, *watched])  # holdings get the fetch budget first

    items: list[UpcomingDividend] = []
    for symbol, events in lookup.events.items():
        for e in events:
            ex_ahead = today <= e.ex_date <= end
            pay_ahead = e.pay_date is not None and today <= e.pay_date <= end
            if not (ex_ahead or pay_ahead):
                continue
            held = holdings.get(symbol)
            items.append(UpcomingDividend(
                symbol=symbol, name=names.get(symbol, symbol),
                date=e.ex_date if e.ex_date >= today else e.pay_date,  # type: ignore[arg-type]
                ex_date=e.ex_date, pay_date=e.pay_date, amount=e.amount, currency=e.currency,
                frequency=e.frequency, kind=e.kind,
                shares=held.qty if held else None,
                expected_amount=round(e.amount * held.qty, 2) if held else None,
                in_portfolio=held is not None, in_watchlist=symbol in watched,
            ))
    items.sort(key=lambda i: (i.date, i.symbol))
    expected = sum(i.expected_amount or 0 for i in items if i.pay_date is not None and today <= i.pay_date <= end)
    return UpcomingDividends(items=items, days=days, expected_total=round(expected, 2), pending=len(lookup.pending),
                             stale=lookup.stale, as_of=lookup.as_of or utcnow())


# ============================================================================ GET /dividends/{symbol}


class SymbolDividends(BaseModel):
    symbol: str
    summary: DividendSummary
    price: float | None
    dividend_yield: float | None  # annual dividend / current price
    growth_5y: float | None  # Finnhub, % a year
    payout_ratio: float | None  # Finnhub, % of earnings
    history: list[DividendEvent]  # newest first, declared future payments included
    cached: bool
    stale: bool
    as_of: datetime


async def symbol_dividends(service: MarketDataService, symbol: str, *, today: date | None = None) -> SymbolDividends:
    """History and stats for one stock. Massive gives the events; if it is unavailable the
    Finnhub annual figures stand in (no dates). Both unavailable: the provider error."""
    today = today or utcnow().date()
    symbol = normalize_symbol(symbol)
    events: list[DividendEvent] | None
    massive_error: ProviderError | None = None
    cached, stale, as_of = True, False, utcnow()
    try:
        fetched = await service.get_dividends(symbol)
        events, cached, stale, as_of = fetched.value, fetched.cached, fetched.stale, fetched.as_of
    except SymbolNotFound:
        events = []
    except ProviderError as exc:
        events, massive_error = None, exc

    metrics, price = await asyncio.gather(_metrics(service, symbol), _price(service, symbol))
    if events is not None:
        summary = summarize(events, today)
    elif metrics is not None:
        summary = summary_from_metrics(metrics)
    else:
        assert massive_error is not None
        raise massive_error

    dividend_yield = pct(summary.annual_dividend, price)
    if dividend_yield is None and summary.source == "finnhub" and metrics is not None:
        dividend_yield = metrics.dividend_yield
    return SymbolDividends(
        symbol=symbol, summary=summary, price=price,
        dividend_yield=dividend_yield if summary.pays_dividend else None,
        growth_5y=metrics.dividend_growth_5y if metrics and summary.pays_dividend else None,
        payout_ratio=metrics.payout_ratio if metrics and summary.pays_dividend else None,
        history=sorted(events or [], key=lambda e: e.ex_date, reverse=True),
        cached=cached, stale=stale, as_of=as_of,
    )


async def _price(service: MarketDataService, symbol: str) -> float | None:
    try:
        return (await service.get_quote(symbol)).value.price
    except (ProviderError, SymbolNotFound):
        peeked = await service.peek_quote(symbol)
        return peeked.value.price if peeked else None


# ============================================================================ reminders


@dataclass
class ReminderSummary:
    due: bool = False
    target: date | None = None
    symbols: int = 0
    fetched: int = 0
    pending: int = 0
    queued: int = 0
    skipped: int = 0

    def __str__(self) -> str:
        warm = f"symbols={self.symbols} fetched={self.fetched} pending={self.pending}"
        if not self.due:
            return f"dividend reminders: not due; {warm}"
        return f"dividend reminders for ex-date {self.target}: {warm} queued={self.queued} already_sent={self.skipped}"


async def _reminder_symbols(db: AsyncSession) -> dict[uuid.UUID, set[str]]:
    """{user_id: symbols held or watched} for active users with Telegram linked and the setting on."""
    wanted = (User.telegram_id.is_not(None), User.dividend_reminders.is_(True), User.is_active.is_(True))
    per_user: dict[uuid.UUID, set[str]] = defaultdict(set)
    watched = await db.execute(
        select(User.id, Stock.symbol)
        .join(Watchlist, Watchlist.user_id == User.id)
        .join(WatchlistItem, WatchlistItem.watchlist_id == Watchlist.id)
        .join(Stock, Stock.id == WatchlistItem.stock_id)
        .where(*wanted)
        .distinct()
    )
    for user_id, symbol in watched.all():
        per_user[user_id].add(symbol)
    if settings.PAPER_TRADING_ENABLED != "off":
        held = await db.execute(
            select(User.id, User.role, Stock.symbol)
            .join(PaperPortfolio, PaperPortfolio.user_id == User.id)
            .join(PaperPosition, PaperPosition.portfolio_id == PaperPortfolio.id)
            .join(Stock, Stock.id == PaperPosition.stock_id)
            .where(*wanted, PaperPortfolio.status == PaperPortfolioStatus.active, PaperPosition.qty > 0)
            .distinct()
        )
        for user_id, role, symbol in held.all():
            if settings.paper_enabled_for(str(role)):
                per_user[user_id].add(symbol)
    return per_user


async def queue_reminders(db: AsyncSession, redis: Redis, service: MarketDataService, now: datetime | None = None,
                          cal: Calendar | None = None, max_fetches: int = REMINDER_FETCHES_PER_RUN) -> ReminderSummary:
    """Hourly job. Every run refreshes a few symbols that opted-in users hold or watch, so the
    cache is warm by the evening without spending the Massive budget at once. At 5 PM New
    York time on a trading day it queues one Telegram message per user listing their stocks
    whose ex-dividend date is the next trading day (once per user and date: a Redis key).

    Dividends are declared weeks ahead, so a last-known-good copy (up to a day old) is good enough.
    """
    now = now or utcnow()
    cal = cal or calendar()
    summary = ReminderSummary()
    per_user = await _reminder_symbols(db)
    all_symbols = sorted({s for symbols in per_user.values() for s in symbols})
    summary.symbols = len(all_symbols)
    if not all_symbols:
        return summary
    lookup = await lookup_dividends(service, all_symbols, max_fetches=max_fetches)
    summary.pending = len(lookup.pending)
    summary.fetched = lookup.fetched

    local = now.astimezone(cal.tz)
    if local.hour != REMINDER_LOCAL_HOUR or not cal.is_trading_day(local.date()):
        return summary
    summary.due = True
    target = summary.target = next_trading_day(cal, local.date())
    going_ex = {
        symbol: event
        for symbol, events in lookup.events.items()
        for event in events
        if event.ex_date == target and event.kind != "capital_gain"
    }
    if not going_ex:
        return summary

    languages = dict((await db.execute(select(User.id, User.language).where(User.id.in_(list(per_user))))).all())
    for user_id, symbols in per_user.items():
        mine = sorted(symbols & going_ex.keys())
        if not mine:
            continue
        key = f"dividends:reminded:{user_id}:{target.isoformat()}"
        if not await redis.set(key, "1", nx=True, ex=REMINDED_TTL):
            summary.skipped += 1
            continue
        data = {
            "type": "dividend",
            "v": 1,
            "date": target.isoformat(),
            "items": [
                {
                    "symbol": s,
                    "amount": going_ex[s].amount,
                    "currency": going_ex[s].currency,
                    "pay_date": going_ex[s].pay_date.isoformat() if going_ex[s].pay_date else None,
                }
                for s in mine
            ],
        }
        db.add(Notification(user_id=user_id, channel=NotificationChannel.telegram,
                            message=render_dividend(data, languages.get(user_id) or "en"),
                            data=data, status=NotificationStatus.queued))
        summary.queued += 1
    await db.commit()
    return summary
