"""Paper trading (v1.2.0): a virtual-money simulator. No real trading, no deposits, no prizes.

Rules (Phase 1):
* One active portfolio per user, created on first use with PAPER_STARTING_CASH virtual dollars.
* Market orders for whole shares, long only, US-listed stocks only (NYSE, NASDAQ).
* An order is *pending* first. The worker (fill_paper_orders) fills it at the first fresh quote
  whose time is at or after `fill_after` = submit time + PAPER_FILL_DELAY_MINUTES during the
  NYSE session (or the next session's open + the delay). A stale (last-known-good) quote is
  never used. Buys fill PAPER_SLIPPAGE_BPS above the quote, sells below; the fee is
  PAPER_FEE_RATE of the trade value, at least PAPER_FEE_MIN.
* Placing a buy reserves cash (estimate x (1 + PAPER_BUY_RESERVE_BUFFER) + fee); placing a sell
  reserves the shares. Cancel, reject and expiry release the reservation.
* Every cash movement is a row in paper_cash_ledger: portfolio.cash == sum(ledger.amount).
* Quotes come from the shared market data cache (MarketDataService): the fill job asks once per
  symbol, so many orders in one symbol cost at most one provider call.
"""

import asyncio
import logging
import time
import uuid
from collections import defaultdict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from redis.asyncio import Redis
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import settings
from app.core.errors import AppError, not_found
from app.models import (
    AuditEvent,
    Exchange,
    Notification,
    NotificationChannel,
    PaperCashLedger,
    PaperLedgerKind,
    PaperOrder,
    PaperOrderSide,
    PaperOrderStatus,
    PaperPortfolio,
    PaperPortfolioStatus,
    PaperPosition,
    Stock,
    User,
)
from app.models.base import as_utc, utcnow
from app.providers.base import Quote
from app.providers.errors import ProviderError, SymbolNotFound
from app.services.audit import write_audit
from app.services.market_calendar import Calendar, calendar
from app.services.market_data import Fetched, normalize_symbol

logger = logging.getLogger(__name__)

QuoteFetcher = Callable[[str], Awaitable[Fetched[Quote]]]

CENT = Decimal("0.01")
TICK = Decimal("0.0001")
US_COUNTRY = "US"
RUN_LOCK_KEY = "paper:fill:running"
LAST_RUN_KEY = "paper:fill:last_run"
NOTIFICATION_TYPE = "paper_fill"


# ============================================================================ money


def money(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def to_decimal(value: float | Decimal) -> Decimal:
    return value if isinstance(value, Decimal) else Decimal(str(value))


def fee_for(gross: Decimal) -> Decimal:
    """PAPER_FEE_RATE of the trade value, at least PAPER_FEE_MIN."""
    return max(money(gross * to_decimal(settings.PAPER_FEE_RATE)), money(to_decimal(settings.PAPER_FEE_MIN)))


def execution_price(quote_price: Decimal, side: PaperOrderSide) -> Decimal:
    """The quote moved against the trader by PAPER_SLIPPAGE_BPS."""
    slip = to_decimal(settings.PAPER_SLIPPAGE_BPS) / Decimal(10_000)
    factor = Decimal(1) + slip if side is PaperOrderSide.buy else Decimal(1) - slip
    return (quote_price * factor).quantize(TICK, rounding=ROUND_HALF_UP)


def buy_reserve(quote_price: Decimal, qty: int) -> Decimal:
    """Cash held while a buy is pending: the estimate plus a buffer for price moves, plus its fee."""
    base = execution_price(quote_price, PaperOrderSide.buy) * qty * (1 + to_decimal(settings.PAPER_BUY_RESERVE_BUFFER))
    return money(base + fee_for(base))


@dataclass
class Estimate:
    """What an order would cost (buy) or bring (sell) at the current quote."""

    symbol: str
    name: str
    side: PaperOrderSide
    qty: int
    quote_price: Decimal
    price: Decimal  # with slippage
    amount: Decimal
    fee: Decimal
    total: Decimal  # buy: amount + fee (cash out); sell: amount - fee (cash in)
    reserve: Decimal  # buy: cash held while pending; sell: 0
    quote_as_of: datetime
    quote_stale: bool
    fill_after: datetime
    market_open: bool


def estimate(stock: Stock, side: PaperOrderSide, qty: int, fetched: Fetched[Quote], now: datetime,
             cal: Calendar) -> Estimate:
    quote_price = to_decimal(fetched.value.price)
    price = execution_price(quote_price, side)
    amount = money(price * qty)
    fee = fee_for(amount)
    return Estimate(
        symbol=stock.symbol,
        name=stock.name,
        side=side,
        qty=qty,
        quote_price=quote_price,
        price=price,
        amount=amount,
        fee=fee,
        total=amount + fee if side is PaperOrderSide.buy else amount - fee,
        reserve=buy_reserve(quote_price, qty) if side is PaperOrderSide.buy else Decimal(0),
        quote_as_of=fetched.value.ts or fetched.as_of,
        quote_stale=fetched.stale,
        fill_after=cal.fill_after(now, timedelta(minutes=settings.PAPER_FILL_DELAY_MINUTES)),
        market_open=cal.is_open(now),
    )


# ============================================================================ access


def ensure_enabled(user: User) -> None:
    """404 when paper trading is off for this user (PAPER_TRADING_ENABLED)."""
    if not settings.paper_enabled_for(user.role.value if user.role is not None else None):
        raise not_found("Paper trading is not available", code="paper_disabled")


def _err(status: int, detail: str, code: str) -> AppError:
    return AppError(status, detail, code=code)


async def us_stock(db: AsyncSession, symbol: str) -> Stock:
    """An active US-listed stock (NYSE/NASDAQ) by symbol, or 404/422."""
    try:
        symbol = normalize_symbol(symbol)
    except ValueError as exc:
        raise not_found("Symbol not found", code="symbol_not_found") from exc
    row = (
        await db.execute(
            select(Stock, Exchange.country)
            .join(Exchange, Exchange.id == Stock.exchange_id)
            .where(Stock.symbol == symbol, Stock.is_active.is_(True))
            .order_by((Exchange.country != US_COUNTRY), Stock.id)
            .limit(1)
        )
    ).first()
    if row is None:
        raise not_found("Symbol not found", code="symbol_not_found")
    stock, country = row
    if country != US_COUNTRY:
        raise _err(422, "Paper trading supports US-listed stocks only", "paper_us_only")
    return stock


# ============================================================================ portfolio


async def _active(db: AsyncSession, user_id: uuid.UUID, *, lock: bool = False) -> PaperPortfolio | None:
    stmt = select(PaperPortfolio).where(
        PaperPortfolio.user_id == user_id, PaperPortfolio.status == PaperPortfolioStatus.active
    )
    if lock:
        stmt = stmt.with_for_update().execution_options(populate_existing=True)
    return await db.scalar(stmt)


async def _new_portfolio(db: AsyncSession, user_id: uuid.UUID) -> PaperPortfolio:
    cash = money(Decimal(settings.PAPER_STARTING_CASH))
    portfolio = PaperPortfolio(id=uuid.uuid4(), user_id=user_id, starting_cash=cash, cash=cash,
                               reserved_cash=Decimal(0), realized_pnl=Decimal(0))
    db.add(portfolio)
    await db.flush()  # the portfolio row first: the ledger row refers to it
    db.add(PaperCashLedger(portfolio_id=portfolio.id, kind=PaperLedgerKind.initial, amount=cash))
    return portfolio


async def ensure_portfolio(db: AsyncSession, user_id: uuid.UUID) -> PaperPortfolio:
    """The user's active portfolio, created (and committed) on first use."""
    if (portfolio := await _active(db, user_id)) is not None:
        return portfolio
    try:
        portfolio = await _new_portfolio(db, user_id)
        await db.commit()
    except IntegrityError:  # a concurrent request created it first
        await db.rollback()
        portfolio = await _active(db, user_id)
        if portfolio is None:
            raise
    return portfolio


@dataclass
class PositionView:
    symbol: str
    name: str
    qty: int
    reserved_qty: int
    avg_cost: Decimal
    cost_basis: Decimal
    price: Decimal | None
    price_as_of: datetime | None
    price_stale: bool
    market_value: Decimal
    unrealized_pnl: Decimal | None
    unrealized_pnl_pct: float | None
    realized_pnl: Decimal
    industry: str | None = None  # for the sector breakdown on /paper


@dataclass
class OrderView:
    id: int
    symbol: str
    name: str
    side: PaperOrderSide
    qty: int
    status: PaperOrderStatus
    est_price: Decimal
    reserved_amount: Decimal
    fill_price: Decimal | None
    amount: Decimal | None
    fee: Decimal | None
    realized_pnl: Decimal | None
    reject_reason: str | None
    client_order_id: str | None
    submitted_at: datetime
    fill_after: datetime
    expires_at: datetime
    closed_at: datetime | None


@dataclass
class PortfolioView:
    id: uuid.UUID
    created_at: datetime
    starting_cash: Decimal
    cash: Decimal
    reserved_cash: Decimal
    available_cash: Decimal
    positions_value: Decimal
    equity: Decimal
    realized_pnl: Decimal
    unrealized_pnl: Decimal
    total_pnl: Decimal
    total_pnl_pct: float
    positions: list[PositionView]
    pending_orders: list[OrderView]
    market: dict[str, Any]
    resets_left: int
    next_reset_at: datetime | None
    rules: dict[str, Any] = field(default_factory=dict)


def _order_view(order: PaperOrder, stock: Stock) -> OrderView:
    return OrderView(
        id=order.id, symbol=stock.symbol, name=stock.name, side=order.side, qty=order.qty, status=order.status,
        est_price=order.est_price, reserved_amount=order.reserved_amount, fill_price=order.fill_price,
        amount=order.amount, fee=order.fee, realized_pnl=order.realized_pnl, reject_reason=order.reject_reason,
        client_order_id=order.client_order_id, submitted_at=as_utc(order.submitted_at),
        fill_after=as_utc(order.fill_after), expires_at=as_utc(order.expires_at),
        closed_at=as_utc(order.closed_at) if order.closed_at else None,
    )


def rules() -> dict[str, Any]:
    """The simulator's settings, for the order ticket and the help text."""
    return {
        "starting_cash": settings.PAPER_STARTING_CASH,
        "fill_delay_minutes": settings.PAPER_FILL_DELAY_MINUTES,
        "fee_rate": settings.PAPER_FEE_RATE,
        "fee_min": settings.PAPER_FEE_MIN,
        "slippage_bps": settings.PAPER_SLIPPAGE_BPS,
        "reserve_buffer": settings.PAPER_BUY_RESERVE_BUFFER,
        "max_positions": settings.PAPER_MAX_POSITIONS,
        "max_pending_orders": settings.PAPER_MAX_PENDING_ORDERS,
        "max_orders_per_day": settings.PAPER_MAX_ORDERS_PER_DAY,
        "max_qty": settings.PAPER_MAX_QTY,
        "resets_per_30_days": settings.PAPER_RESETS_PER_30_DAYS,
        "order_expiry_trading_days": settings.PAPER_ORDER_EXPIRY_TRADING_DAYS,
    }


async def _resets_left(db: AsyncSession, user_id: uuid.UUID, now: datetime) -> tuple[int, datetime | None]:
    """(resets left in the 30-day window, when the oldest one in it frees up)."""
    since = now - timedelta(days=30)
    times = list(
        await db.scalars(
            select(PaperPortfolio.archived_at)
            .where(PaperPortfolio.user_id == user_id, PaperPortfolio.archived_at >= since)
            .order_by(PaperPortfolio.archived_at)
        )
    )
    left = max(settings.PAPER_RESETS_PER_30_DAYS - len(times), 0)
    next_at = as_utc(times[0]) + timedelta(days=30) if times and left == 0 else None
    return left, next_at


PriceLookup = Callable[[list[str]], Awaitable[dict[str, Fetched[Quote]]]]


async def portfolio_view(
    db: AsyncSession, user: User, prices: PriceLookup, *, now: datetime | None = None
) -> PortfolioView:
    """Cash, positions marked to (cached) quotes, P&L and pending orders. Creates the portfolio."""
    ensure_enabled(user)
    now = now or utcnow()
    portfolio = await ensure_portfolio(db, user.id)
    rows = (
        await db.execute(
            select(PaperPosition, Stock)
            .join(Stock, Stock.id == PaperPosition.stock_id)
            .where(PaperPosition.portfolio_id == portfolio.id)
            .order_by(Stock.symbol)
        )
    ).all()
    quotes = await prices([stock.symbol for _, stock in rows]) if rows else {}

    positions: list[PositionView] = []
    positions_value = unrealized = Decimal(0)
    for position, stock in rows:
        cost = money(position.avg_cost * position.qty)
        fetched = quotes.get(stock.symbol)
        if fetched is None:  # no price at all: value at cost, P&L unknown
            positions.append(PositionView(stock.symbol, stock.name, position.qty, position.reserved_qty,
                                          position.avg_cost, cost, None, None, False, cost, None, None,
                                          position.realized_pnl, stock.industry))
            positions_value += cost
            continue
        price = to_decimal(fetched.value.price)
        value = money(price * position.qty)
        pnl = value - cost
        positions_value += value
        unrealized += pnl
        positions.append(PositionView(
            stock.symbol, stock.name, position.qty, position.reserved_qty, position.avg_cost, cost, price,
            fetched.value.ts or fetched.as_of, fetched.stale, value, pnl,
            float(pnl / cost * 100) if cost else None, position.realized_pnl, stock.industry,
        ))

    pending = (
        await db.execute(
            select(PaperOrder, Stock)
            .join(Stock, Stock.id == PaperOrder.stock_id)
            .where(PaperOrder.portfolio_id == portfolio.id, PaperOrder.status == PaperOrderStatus.pending)
            .order_by(PaperOrder.id.desc())
        )
    ).all()
    equity = portfolio.cash + positions_value
    total = equity - portfolio.starting_cash
    left, next_reset = await _resets_left(db, user.id, now)
    return PortfolioView(
        id=portfolio.id, created_at=as_utc(portfolio.created_at), starting_cash=portfolio.starting_cash,
        cash=portfolio.cash, reserved_cash=portfolio.reserved_cash,
        available_cash=portfolio.cash - portfolio.reserved_cash, positions_value=positions_value, equity=equity,
        realized_pnl=portfolio.realized_pnl, unrealized_pnl=unrealized, total_pnl=total,
        total_pnl_pct=float(total / portfolio.starting_cash * 100) if portfolio.starting_cash else 0.0,
        positions=positions, pending_orders=[_order_view(o, s) for o, s in pending],
        market=calendar().status(now), resets_left=left, next_reset_at=next_reset, rules=rules(),
    )


# ============================================================================ orders


async def preview_order(
    db: AsyncSession, user: User, fetch: QuoteFetcher, *, symbol: str, side: PaperOrderSide, qty: int,
    now: datetime | None = None,
) -> Estimate:
    """The estimate shown before the user confirms (nothing is saved)."""
    ensure_enabled(user)
    _check_qty(qty)
    stock = await us_stock(db, symbol)
    return estimate(stock, side, qty, await _quote(fetch, stock.symbol), now or utcnow(), calendar())


def _check_qty(qty: int) -> None:
    if not 1 <= qty <= settings.PAPER_MAX_QTY:
        raise _err(422, f"Quantity must be a whole number from 1 to {settings.PAPER_MAX_QTY}", "paper_bad_qty")


async def _quote(fetch: QuoteFetcher, symbol: str) -> Fetched[Quote]:
    try:
        fetched = await fetch(symbol)
    except SymbolNotFound as exc:
        raise not_found("Symbol not found", code="symbol_not_found") from exc
    except ProviderError as exc:
        raise _err(503, "No price available right now; try again in a minute", "paper_no_quote") from exc
    if fetched.value.price is None or fetched.value.price <= 0:
        raise _err(503, "No price available right now; try again in a minute", "paper_no_quote")
    return fetched


async def _by_client_id(db: AsyncSession, portfolio_id: uuid.UUID, client_order_id: str) -> OrderView | None:
    row = (
        await db.execute(
            select(PaperOrder, Stock)
            .join(Stock, Stock.id == PaperOrder.stock_id)
            .where(PaperOrder.portfolio_id == portfolio_id, PaperOrder.client_order_id == client_order_id)
        )
    ).first()
    return _order_view(*row) if row else None


def _day_start(now: datetime, cal: Calendar) -> datetime:
    """Midnight of today in the market's time zone (the daily order limit resets then)."""
    local = now.astimezone(cal.tz)
    return local.replace(hour=0, minute=0, second=0, microsecond=0)


async def place_order(
    db: AsyncSession, user: User, fetch: QuoteFetcher, *, symbol: str, side: PaperOrderSide, qty: int,
    client_order_id: str | None = None, now: datetime | None = None,
) -> tuple[OrderView, bool]:
    """Place a pending market order. Returns (order, created); a repeated client_order_id returns
    the first order with created=False."""
    ensure_enabled(user)
    now = now or utcnow()
    cal = calendar()
    _check_qty(qty)
    stock = await us_stock(db, symbol)
    portfolio = await ensure_portfolio(db, user.id)
    if client_order_id and (existing := await _by_client_id(db, portfolio.id, client_order_id)) is not None:
        return existing, False

    fetched = await _quote(fetch, stock.symbol)  # before taking the lock: may wait for a provider
    est = estimate(stock, side, qty, fetched, now, cal)

    portfolio = await _active(db, user.id, lock=True)
    if portfolio is None:  # reset between the two reads
        raise _err(409, "Your portfolio changed; try again", "paper_conflict")

    placed_today = await db.scalar(
        select(func.count())
        .select_from(PaperOrder)
        .join(PaperPortfolio, PaperPortfolio.id == PaperOrder.portfolio_id)
        .where(PaperPortfolio.user_id == user.id, PaperOrder.submitted_at >= _day_start(now, cal))
    )
    if (placed_today or 0) >= settings.PAPER_MAX_ORDERS_PER_DAY:
        raise _err(429, f"At most {settings.PAPER_MAX_ORDERS_PER_DAY} orders per day", "paper_daily_limit")
    pending = await db.scalar(
        select(func.count()).where(
            PaperOrder.portfolio_id == portfolio.id, PaperOrder.status == PaperOrderStatus.pending
        )
    )
    if (pending or 0) >= settings.PAPER_MAX_PENDING_ORDERS:
        raise _err(409, f"At most {settings.PAPER_MAX_PENDING_ORDERS} pending orders", "paper_pending_limit")

    position = await db.get(PaperPosition, (portfolio.id, stock.id), with_for_update=True, populate_existing=True)
    reserved = Decimal(0)
    if side is PaperOrderSide.buy:
        if position is None and not await _slot_for(db, portfolio.id, stock.id):
            raise _err(409, f"At most {settings.PAPER_MAX_POSITIONS} different stocks", "paper_position_limit")
        reserved = est.reserve
        if portfolio.cash - portfolio.reserved_cash < reserved:
            raise _err(409, "Not enough virtual cash for this order", "paper_insufficient_cash")
        portfolio.reserved_cash += reserved
    else:
        if position is None or position.qty - position.reserved_qty < qty:
            raise _err(409, "You don't hold enough shares to sell", "paper_insufficient_shares")
        position.reserved_qty += qty

    order = PaperOrder(
        portfolio_id=portfolio.id, stock_id=stock.id, side=side, qty=qty, status=PaperOrderStatus.pending,
        client_order_id=client_order_id, est_price=est.price, reserved_amount=reserved, submitted_at=now,
        fill_after=est.fill_after,
        expires_at=cal.add_trading_days(est.fill_after, settings.PAPER_ORDER_EXPIRY_TRADING_DAYS),
    )
    db.add(order)
    try:
        await db.commit()
    except IntegrityError:  # the same client_order_id, placed concurrently
        await db.rollback()
        if client_order_id and (existing := await _by_client_id(db, portfolio.id, client_order_id)) is not None:
            return existing, False
        raise
    return _order_view(order, stock), True


async def _slot_for(db: AsyncSession, portfolio_id: uuid.UUID, stock_id: int) -> bool:
    """Whether a buy of `stock_id` fits PAPER_MAX_POSITIONS. Held stocks and pending buys of new
    stocks both take a slot; more of a stock that already has one is always fine."""
    held = set(await db.scalars(select(PaperPosition.stock_id).where(PaperPosition.portfolio_id == portfolio_id)))
    buying = set(
        await db.scalars(
            select(PaperOrder.stock_id).where(
                PaperOrder.portfolio_id == portfolio_id,
                PaperOrder.status == PaperOrderStatus.pending,
                PaperOrder.side == PaperOrderSide.buy,
            )
        )
    )
    taken = held | buying
    return stock_id in taken or len(taken) < settings.PAPER_MAX_POSITIONS


def _release(portfolio: PaperPortfolio, order: PaperOrder, position: PaperPosition | None) -> None:
    """Give back what a pending order held."""
    if order.side is PaperOrderSide.buy:
        portfolio.reserved_cash = max(portfolio.reserved_cash - order.reserved_amount, Decimal(0))
    elif position is not None:
        position.reserved_qty = max(position.reserved_qty - order.qty, 0)


async def cancel_order(db: AsyncSession, user: User, order_id: int, *, now: datetime | None = None) -> OrderView:
    """Cancel one of your pending orders and release its reservation."""
    ensure_enabled(user)
    portfolio = await _active(db, user.id, lock=True)
    order = None
    if portfolio is not None:
        order = await db.scalar(
            select(PaperOrder)
            .where(PaperOrder.id == order_id, PaperOrder.portfolio_id == portfolio.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    if portfolio is None or order is None:
        raise not_found("Order not found", code="paper_order_not_found")
    stock = await db.get(Stock, order.stock_id)
    assert stock is not None
    if order.status is not PaperOrderStatus.pending:
        raise _err(409, "This order is no longer pending", "paper_order_not_pending")
    position = await db.get(PaperPosition, (portfolio.id, order.stock_id), with_for_update=True)
    _release(portfolio, order, position)
    order.status = PaperOrderStatus.cancelled
    order.closed_at = now or utcnow()
    await db.commit()
    return _order_view(order, stock)


async def list_orders(
    db: AsyncSession, user: User, *, status: PaperOrderStatus | None = None, before_id: int | None = None,
    limit: int = 50,
) -> tuple[list[OrderView], int | None]:
    """Orders of the active portfolio, newest first. Returns (page, next cursor)."""
    ensure_enabled(user)
    portfolio = await ensure_portfolio(db, user.id)
    stmt = (
        select(PaperOrder, Stock)
        .join(Stock, Stock.id == PaperOrder.stock_id)
        .where(PaperOrder.portfolio_id == portfolio.id)
        .order_by(PaperOrder.id.desc())
        .limit(limit + 1)
    )
    if status is not None:
        stmt = stmt.where(PaperOrder.status == status)
    if before_id is not None:
        stmt = stmt.where(PaperOrder.id < before_id)
    rows = (await db.execute(stmt)).all()
    items = [_order_view(o, s) for o, s in rows[:limit]]
    return items, (items[-1].id if len(rows) > limit and items else None)


async def reset_portfolio(
    db: AsyncSession, user: User, *, ip: str | None = None, user_agent: str | None = None,
    channel: str = "web", now: datetime | None = None,
) -> PaperPortfolio:
    """Archive the active portfolio (pending orders cancelled) and start a fresh one.

    At most PAPER_RESETS_PER_30_DAYS in any 30 days. Audited (paper_reset).
    """
    ensure_enabled(user)
    now = now or utcnow()
    left, next_at = await _resets_left(db, user.id, now)
    if left <= 0:
        when = next_at.date().isoformat() if next_at else "later"
        raise _err(429, f"You can reset {settings.PAPER_RESETS_PER_30_DAYS} times in 30 days; next on {when}",
                   "paper_reset_limit")
    old = await _active(db, user.id, lock=True)
    old_equity_cash = None
    if old is not None:
        orders = (
            await db.scalars(
                select(PaperOrder)
                .where(PaperOrder.portfolio_id == old.id, PaperOrder.status == PaperOrderStatus.pending)
                .with_for_update()
            )
        ).all()
        for order in orders:
            order.status = PaperOrderStatus.cancelled
            order.reject_reason = "reset"
            order.closed_at = now
        positions = (await db.scalars(select(PaperPosition).where(PaperPosition.portfolio_id == old.id))).all()
        for position in positions:
            position.reserved_qty = 0
        old.reserved_cash = Decimal(0)
        old.status = PaperPortfolioStatus.archived
        old.archived_at = now
        old_equity_cash = str(old.cash)
        await db.flush()  # the active-portfolio unique index: archive before inserting the new one
    new = await _new_portfolio(db, user.id)
    await write_audit(
        db, AuditEvent.paper_reset, user_id=user.id, ip=ip, user_agent=user_agent,
        details={"channel": channel, "old_portfolio": str(old.id) if old else None, "old_cash": old_equity_cash},
    )
    await db.commit()
    return new


# ============================================================================ fills (worker)


@dataclass
class FillSummary:
    due: int = 0
    filled: int = 0
    rejected: int = 0
    expired: int = 0
    waiting: int = 0  # no fresh quote at or after fill_after yet
    symbols: int = 0
    quote_errors: int = 0
    market_open: bool = False
    duration_ms: int = 0

    def __str__(self) -> str:
        return (
            f"fill_paper_orders: open={self.market_open} due={self.due} filled={self.filled} "
            f"rejected={self.rejected} expired={self.expired} waiting={self.waiting} symbols={self.symbols} "
            f"quote_errors={self.quote_errors} in {self.duration_ms}ms"
        )


def _fill_text(data: dict[str, Any]) -> str:
    """The stored English text (the sender renders `data` in the user's language)."""
    from app.services.paper_messages import render_paper

    return render_paper(data, "en")


def _notify(db: AsyncSession, user_id: uuid.UUID, order: PaperOrder, symbol: str) -> None:
    data: dict[str, Any] = {
        "type": NOTIFICATION_TYPE, "v": 1, "order_id": order.id, "symbol": symbol, "side": order.side.value,
        "qty": order.qty, "status": order.status.value,
        "price": str(order.fill_price) if order.fill_price is not None else None,
        "amount": str(order.amount) if order.amount is not None else None,
        "fee": str(order.fee) if order.fee is not None else None,
        "realized_pnl": str(order.realized_pnl) if order.realized_pnl is not None else None,
        "reason": order.reject_reason,
    }
    db.add(Notification(user_id=user_id, channel=NotificationChannel.telegram, message=_fill_text(data), data=data))


def _fill(db: AsyncSession, portfolio: PaperPortfolio, order: PaperOrder, position: PaperPosition | None,
          quote_price: Decimal, quote_ts: datetime, now: datetime) -> PaperPosition | None:
    """Fill (or reject) one pending order inside the portfolio's transaction. Returns the position."""
    _release(portfolio, order, position)
    price = execution_price(quote_price, order.side)
    amount = money(price * order.qty)
    fee = fee_for(amount)
    order.quote_ts = quote_ts
    order.closed_at = now

    if order.side is PaperOrderSide.buy:
        if portfolio.cash - portfolio.reserved_cash < amount + fee:
            order.status, order.reject_reason = PaperOrderStatus.rejected, "insufficient_cash"
            return position
        if position is None:
            position = PaperPosition(portfolio_id=portfolio.id, stock_id=order.stock_id, qty=0, reserved_qty=0,
                                     avg_cost=Decimal(0), realized_pnl=Decimal(0))
            db.add(position)
        total_cost = position.avg_cost * position.qty + amount + fee
        position.qty += order.qty
        position.avg_cost = (total_cost / position.qty).quantize(TICK, rounding=ROUND_HALF_UP)
        portfolio.cash -= amount + fee
        db.add(PaperCashLedger(portfolio_id=portfolio.id, kind=PaperLedgerKind.buy, amount=-amount, order_id=order.id))
    else:
        if position is None or position.qty < order.qty:  # cannot happen while sells reserve shares
            order.status, order.reject_reason = PaperOrderStatus.rejected, "insufficient_shares"
            return position
        realized = money(amount - fee - position.avg_cost * order.qty)
        position.qty -= order.qty
        position.realized_pnl += realized
        portfolio.realized_pnl += realized
        portfolio.cash += amount - fee
        order.realized_pnl = realized
        db.add(PaperCashLedger(portfolio_id=portfolio.id, kind=PaperLedgerKind.sell, amount=amount, order_id=order.id))
    db.add(PaperCashLedger(portfolio_id=portfolio.id, kind=PaperLedgerKind.fee, amount=-fee, order_id=order.id))
    order.status = PaperOrderStatus.filled
    order.fill_price, order.amount, order.fee = price, amount, fee
    return position


async def _expire(session_factory: async_sessionmaker[AsyncSession], now: datetime, summary: FillSummary,
                  only: uuid.UUID | None = None) -> None:
    """Pending orders past expires_at: expired, reservation released, user notified."""
    async with session_factory() as db:
        ids = list(
            await db.scalars(
                select(PaperOrder.portfolio_id)
                .where(PaperOrder.status == PaperOrderStatus.pending, PaperOrder.expires_at <= now,
                       *([PaperOrder.portfolio_id == only] if only else []))
                .distinct()
                .limit(settings.PAPER_FILL_BATCH_SIZE)
            )
        )
    for portfolio_id in ids:
        async with session_factory() as db, db.begin():
            portfolio = await db.get(PaperPortfolio, portfolio_id, with_for_update=True, populate_existing=True)
            if portfolio is None:
                continue
            orders = (
                await db.execute(
                    select(PaperOrder, Stock.symbol)
                    .join(Stock, Stock.id == PaperOrder.stock_id)
                    .where(PaperOrder.portfolio_id == portfolio_id, PaperOrder.status == PaperOrderStatus.pending,
                           PaperOrder.expires_at <= now)
                    .with_for_update(of=PaperOrder)
                    .execution_options(populate_existing=True)
                )
            ).all()
            for order, symbol in orders:
                position = await db.get(PaperPosition, (portfolio.id, order.stock_id), with_for_update=True)
                _release(portfolio, order, position)
                order.status, order.reject_reason, order.closed_at = PaperOrderStatus.expired, "no_fresh_quote", now
                _notify(db, portfolio.user_id, order, symbol)
                summary.expired += 1


async def fill_paper_orders(
    session_factory: async_sessionmaker[AsyncSession], fetch: QuoteFetcher, *, now: datetime | None = None,
    portfolio_id: uuid.UUID | None = None,
) -> FillSummary:
    """Fill due pending orders at the first fresh quote at or after their fill_after.

    `portfolio_id` limits the run to one portfolio (the development fill script uses it)."""
    started = time.monotonic()
    now = now or utcnow()
    cal = calendar()
    summary = FillSummary(market_open=cal.is_open(now))
    await _expire(session_factory, now, summary, portfolio_id)
    if not summary.market_open:
        summary.duration_ms = int((time.monotonic() - started) * 1000)
        return summary

    async with session_factory() as db:
        due = (
            await db.execute(
                select(PaperOrder.id, PaperOrder.portfolio_id, Stock.symbol)
                .join(Stock, Stock.id == PaperOrder.stock_id)
                .where(PaperOrder.status == PaperOrderStatus.pending, PaperOrder.fill_after <= now,
                       *([PaperOrder.portfolio_id == portfolio_id] if portfolio_id else []))
                .order_by(PaperOrder.id)
                .limit(settings.PAPER_FILL_BATCH_SIZE)
            )
        ).all()
    summary.due = len(due)
    symbols = sorted({row.symbol for row in due})
    summary.symbols = len(symbols)
    results = await asyncio.gather(*(fetch(symbol) for symbol in symbols), return_exceptions=True)
    quotes: dict[str, Fetched[Quote]] = {}
    for symbol, result in zip(symbols, results, strict=True):
        if isinstance(result, BaseException):
            summary.quote_errors += 1
            logger.warning("fill_paper_orders: no quote for %s: %s", symbol, result)
        elif not result.stale and result.value.price and result.value.price > 0:
            quotes[symbol] = result  # stale (last-known-good) quotes are never used for a fill

    by_portfolio: dict[uuid.UUID, list[tuple[int, str]]] = defaultdict(list)
    for row in due:
        by_portfolio[row.portfolio_id].append((row.id, row.symbol))

    for pid, orders in by_portfolio.items():
        if not any(symbol in quotes for _, symbol in orders):
            summary.waiting += len(orders)
            continue
        try:
            async with session_factory() as db, db.begin():
                portfolio = await db.get(PaperPortfolio, pid, with_for_update=True, populate_existing=True)
                if portfolio is None or portfolio.status is not PaperPortfolioStatus.active:
                    continue
                for order_id, symbol in orders:
                    order = await db.get(PaperOrder, order_id, with_for_update=True, populate_existing=True)
                    if order is None or order.status is not PaperOrderStatus.pending:
                        continue  # cancelled (or filled by another worker) since we listed it
                    fetched = quotes.get(symbol)
                    quote_ts = (fetched.value.ts or fetched.as_of) if fetched else None
                    if fetched is None or quote_ts is None or as_utc(quote_ts) < as_utc(order.fill_after):
                        summary.waiting += 1
                        continue
                    position = await db.get(PaperPosition, (portfolio.id, order.stock_id), with_for_update=True)
                    position = _fill(db, portfolio, order, position, to_decimal(fetched.value.price),
                                     as_utc(quote_ts), now)
                    if position is not None and position.qty == 0 and position.reserved_qty == 0:
                        await db.delete(position)
                    await db.flush()
                    _notify(db, portfolio.user_id, order, symbol)
                    if order.status is PaperOrderStatus.filled:
                        summary.filled += 1
                    else:
                        summary.rejected += 1
        except Exception:  # one bad portfolio must not stop the others
            logger.exception("fill_paper_orders: portfolio %s failed", pid)
    summary.duration_ms = int((time.monotonic() - started) * 1000)
    return summary


async def run_fill_paper_orders(
    session_factory: async_sessionmaker[AsyncSession], redis: Redis, fetch: QuoteFetcher,
    *, min_interval: float | None = None,
) -> FillSummary | None:
    """fill_paper_orders under a Redis lock (one run at a time, no catch-up bursts)."""
    if settings.PAPER_TRADING_ENABLED == "off":
        # Pending orders from before it was turned off wait; nothing is filled or expired.
        return None
    token = uuid.uuid4().hex
    if not await redis.set(RUN_LOCK_KEY, token, nx=True, ex=max(settings.PAPER_FILL_SECONDS * 5, 300)):
        logger.info("fill_paper_orders: previous run still in progress, skipping")
        return None
    interval = settings.PAPER_FILL_SECONDS / 2 if min_interval is None else min_interval
    if interval >= 1 and not await redis.set(LAST_RUN_KEY, "1", nx=True, ex=int(interval)):
        await redis.delete(RUN_LOCK_KEY)
        return None
    try:
        summary = await fill_paper_orders(session_factory, fetch)
        await _record_stats(redis, summary)
        logger.info("%s", summary)
        return summary
    finally:
        if await redis.get(RUN_LOCK_KEY) == token:
            await redis.delete(RUN_LOCK_KEY)


async def _record_stats(redis: Redis, summary: FillSummary) -> None:
    """For /admin: the last run's summary."""
    await redis.set("paper:fill:last", f"{utcnow().isoformat()} {summary}", ex=86400)


# ============================================================================ admin numbers


async def admin_stats(db: AsyncSession, now: datetime | None = None) -> dict[str, int]:
    """Paper trading numbers for /admin, the bot's /stats and the daily report (last 24 h)."""
    now = now or utcnow()
    since = now - timedelta(hours=24)

    async def count(*where: Any) -> int:
        return int(await db.scalar(select(func.count()).select_from(PaperOrder).where(*where)) or 0)

    return {
        "portfolios": int(await db.scalar(
            select(func.count()).select_from(PaperPortfolio).where(PaperPortfolio.status == PaperPortfolioStatus.active)
        ) or 0),
        "orders_24h": await count(PaperOrder.submitted_at >= since),
        "fills_24h": await count(PaperOrder.status == PaperOrderStatus.filled, PaperOrder.closed_at >= since),
        "rejects_24h": await count(PaperOrder.status == PaperOrderStatus.rejected, PaperOrder.closed_at >= since),
        "expired_24h": await count(PaperOrder.status == PaperOrderStatus.expired, PaperOrder.closed_at >= since),
        "pending": await count(PaperOrder.status == PaperOrderStatus.pending),
        "resets_24h": int(await db.scalar(
            select(func.count()).select_from(PaperPortfolio).where(PaperPortfolio.archived_at >= since)
        ) or 0),
    }


# ============================================================================ quotes for valuation


def cached_prices(market: Any, max_fetches: int = 5) -> PriceLookup:
    """Prices for marking positions: the shared cache first (fresh, else last-known-good); at most
    `max_fetches` symbols without any fresh entry are fetched from the provider per request."""

    async def lookup(symbols: list[str]) -> dict[str, Fetched[Quote]]:
        found: dict[str, Fetched[Quote]] = {}
        missing: list[str] = []
        for symbol in symbols:
            peeked = await market.peek_quote(symbol)
            if peeked is not None:
                found[symbol] = peeked
            if peeked is None or peeked.stale:
                missing.append(symbol)
        fetch_now = missing[:max_fetches]
        results = await asyncio.gather(*(market.get_quote(s) for s in fetch_now), return_exceptions=True)
        for symbol, result in zip(fetch_now, results, strict=True):
            if not isinstance(result, BaseException):
                found[symbol] = result
        return found

    return lookup
