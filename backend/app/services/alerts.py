"""Price alerts: CRUD (owner-scoped, 404 for others' alerts) and the check_alerts run.

check_alerts is plain async code so it can be tested without arq:
  1. load the DISTINCT symbols that have active alerts
  2. fetch each quote ONCE through MarketDataService (Redis cache + provider limiter)
  3. per alert, in its own transaction, lock the row (FOR UPDATE SKIP LOCKED on
     PostgreSQL), re-check cooldown and condition, then set last_triggered_at and
     queue a notification
"""

import asyncio
import logging
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal

from redis.asyncio import Redis
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import settings
from app.core.errors import AppError, not_found
from app.models.base import as_utc, utcnow
from app.models.features import (
    Alert,
    AlertCondition,
    Notification,
    NotificationChannel,
    NotificationStatus,
)
from app.models.market import Stock
from app.models.user import User
from app.providers.base import Quote
from app.providers.errors import ProviderError, SymbolNotFound
from app.services.market_data import Fetched, MarketDataService
from app.services.watchlists import find_stock

logger = logging.getLogger(__name__)

PRICE_CONDITIONS = {AlertCondition.price_above, AlertCondition.price_below}
PCT_CONDITIONS = {AlertCondition.pct_change_up, AlertCondition.pct_change_down}
PRICE_MIN, PRICE_MAX = Decimal("0.01"), Decimal("1000000")
PCT_MIN, PCT_MAX = Decimal("0.1"), Decimal("50")
NOTIFICATION_DISCLAIMER = "Delayed data. Not financial advice."
RUN_LOCK_KEY = "lock:check_alerts"
LAST_RUN_KEY = "check_alerts:recent_run"


# ---------------------------------------------------------------------------- validation


def threshold_error(condition: AlertCondition, threshold: Decimal) -> str | None:
    """Return why a threshold is invalid for a condition, or None if it is fine."""
    if threshold <= 0:
        return "threshold must be greater than 0"
    if condition in PCT_CONDITIONS and not PCT_MIN <= threshold <= PCT_MAX:
        return f"percentage threshold must be between {PCT_MIN} and {PCT_MAX}"
    if condition in PRICE_CONDITIONS and not PRICE_MIN <= threshold <= PRICE_MAX:
        return f"price threshold must be between {PRICE_MIN} and {PRICE_MAX:,}"
    return None


# ---------------------------------------------------------------------------- CRUD


@dataclass
class AlertView:
    """An alert with its symbol and, when available, the current price."""

    alert: Alert
    symbol: str
    current_price: float | None = None


async def _active_count(db: AsyncSession, user: User) -> int:
    return await db.scalar(
        select(func.count()).select_from(Alert).where(Alert.user_id == user.id, Alert.is_active.is_(True))
    ) or 0


def _check_active_limit(count: int) -> None:
    if count >= settings.MAX_ACTIVE_ALERTS_PER_USER:
        raise AppError(
            409, f"You can have at most {settings.MAX_ACTIVE_ALERTS_PER_USER} active alerts", code="alert_limit"
        )


async def get_owned(db: AsyncSession, user: User, alert_id: uuid.UUID) -> tuple[Alert, str]:
    """Load an alert owned by the user (with its symbol), or raise 404."""
    row = (
        await db.execute(
            select(Alert, Stock.symbol)
            .join(Stock, Stock.id == Alert.stock_id)
            .where(Alert.id == alert_id, Alert.user_id == user.id)
        )
    ).first()
    if row is None:
        raise not_found("Alert not found", code="alert_not_found")
    return row[0], row[1]


async def list_alerts(
    db: AsyncSession, user: User, market: MarketDataService, active: bool | None = None
) -> list[AlertView]:
    """The user's alerts, newest first, with current prices (one quote per symbol)."""
    stmt = (
        select(Alert, Stock.symbol)
        .join(Stock, Stock.id == Alert.stock_id)
        .where(Alert.user_id == user.id)
        .order_by(Alert.created_at.desc())
    )
    if active is not None:
        stmt = stmt.where(Alert.is_active.is_(active))
    rows = (await db.execute(stmt)).all()
    symbols = sorted({symbol for _, symbol in rows})
    quotes = await asyncio.gather(*(market.get_quote(s) for s in symbols), return_exceptions=True)
    prices = {
        s: q.value.price for s, q in zip(symbols, quotes, strict=True) if not isinstance(q, BaseException)
    }
    return [AlertView(alert, symbol, prices.get(symbol)) for alert, symbol in rows]


async def create_alert(
    db: AsyncSession,
    user: User,
    *,
    symbol: str,
    condition: AlertCondition,
    threshold: Decimal,
    channel: NotificationChannel,
    cooldown_minutes: int,
) -> AlertView:
    """Create an active alert on a known stock (max MAX_ACTIVE_ALERTS_PER_USER active)."""
    if (error := threshold_error(condition, threshold)) is not None:
        raise AppError(422, error, code="invalid_threshold")
    stock = await find_stock(db, symbol)
    _check_active_limit(await _active_count(db, user))
    alert = Alert(
        user_id=user.id,
        stock_id=stock.id,
        condition=condition,
        threshold=threshold,
        channel=channel,
        cooldown_minutes=cooldown_minutes,
        is_active=True,
    )
    db.add(alert)
    await db.commit()
    return AlertView(alert, stock.symbol)


async def update_alert(
    db: AsyncSession,
    user: User,
    alert_id: uuid.UUID,
    *,
    threshold: Decimal | None = None,
    cooldown_minutes: int | None = None,
    is_active: bool | None = None,
) -> AlertView:
    """Change threshold, cooldown or is_active. Re-activating counts against the limit."""
    alert, symbol = await get_owned(db, user, alert_id)
    if threshold is not None:
        if (error := threshold_error(alert.condition, threshold)) is not None:
            raise AppError(422, error)
        alert.threshold = threshold
    if cooldown_minutes is not None:
        alert.cooldown_minutes = cooldown_minutes
    if is_active is not None and is_active != alert.is_active:
        if is_active:
            _check_active_limit(await _active_count(db, user))
        alert.is_active = is_active
    await db.commit()
    return AlertView(alert, symbol)


async def delete_alert(db: AsyncSession, user: User, alert_id: uuid.UUID) -> None:
    """Delete an alert. Its notifications stay (alert_id becomes NULL)."""
    alert, _ = await get_owned(db, user, alert_id)
    await db.delete(alert)
    await db.commit()


# ---------------------------------------------------------------------------- evaluation


def is_triggered(condition: AlertCondition, threshold: Decimal, quote: Quote) -> bool:
    """Evaluate one alert condition against a quote (boundaries inclusive)."""
    price = Decimal(str(quote.price))
    if condition is AlertCondition.price_above:
        return price >= threshold
    if condition is AlertCondition.price_below:
        return price <= threshold
    if quote.change_pct is None:
        return False
    pct = Decimal(str(quote.change_pct))
    if condition is AlertCondition.pct_change_up:
        return pct >= threshold
    return pct <= -threshold  # pct_change_down


def _money(value: Decimal | float) -> str:
    return f"${Decimal(str(value)):,.2f}"


def build_message(symbol: str, condition: AlertCondition, threshold: Decimal, quote: Quote) -> str:
    """Human-readable notification text, always ending with the disclaimer."""
    change = f" ({quote.change_pct:+.1f}% today)" if quote.change_pct is not None else ""
    price = _money(quote.price)
    if condition is AlertCondition.price_above:
        text = f"{symbol} is {price}, above your alert at {_money(threshold)}{change}."
    elif condition is AlertCondition.price_below:
        text = f"{symbol} is {price}, below your alert at {_money(threshold)}{change}."
    elif condition is AlertCondition.pct_change_up:
        text = f"{symbol} is up {quote.change_pct:.1f}% today (at {price}), past your +{threshold:.1f}% alert."
    else:
        text = f"{symbol} is down {abs(quote.change_pct or 0):.1f}% today (at {price}), past your -{threshold:.1f}% alert."
    return f"{text} {NOTIFICATION_DISCLAIMER}"


@dataclass
class CheckSummary:
    """Counts from one check_alerts run."""

    symbols_checked: int = 0
    alerts_evaluated: int = 0
    triggered: int = 0
    skipped_cooldown: int = 0
    skipped_stale: int = 0
    skipped_no_new_data: int = 0
    skipped_locked: int = 0
    errors: int = 0
    error_symbols: list[str] = field(default_factory=list)
    duration_ms: int = 0

    def __str__(self) -> str:
        return (
            f"check_alerts: symbols={self.symbols_checked} evaluated={self.alerts_evaluated} "
            f"triggered={self.triggered} skipped(cooldown={self.skipped_cooldown} "
            f"stale={self.skipped_stale} no_new_data={self.skipped_no_new_data} "
            f"locked={self.skipped_locked}) errors={self.errors}"
            f"{' ' + ','.join(self.error_symbols) if self.error_symbols else ''} in {self.duration_ms}ms"
        )


QuoteFetcher = Callable[[str], Awaitable[Fetched[Quote]]]


async def _process_alert(
    session_factory: async_sessionmaker[AsyncSession],
    alert_id: uuid.UUID,
    symbol: str,
    quote: Quote,
    now: datetime,
    summary: CheckSummary,
) -> None:
    """Evaluate one alert in its own transaction, under a row lock."""
    async with session_factory() as db, db.begin():
        # SKIP LOCKED: if another worker holds this alert right now, leave it to them.
        # (SQLite, used in tests, ignores FOR UPDATE; the cooldown re-check below still
        # stops a double fire, because it reads last_triggered_at inside the transaction.)
        alert = await db.scalar(
            select(Alert)
            .where(Alert.id == alert_id, Alert.is_active.is_(True))
            .with_for_update(skip_locked=True)
        )
        if alert is None:
            summary.skipped_locked += 1
            return
        summary.alerts_evaluated += 1

        if alert.last_triggered_at is not None:
            last = as_utc(alert.last_triggered_at)
            if now - last < timedelta(minutes=alert.cooldown_minutes):
                summary.skipped_cooldown += 1
                return
            if quote.ts is not None and quote.ts <= last:
                # No trade since we last fired (e.g. market closed): don't repeat it all night.
                summary.skipped_no_new_data += 1
                return

        if not is_triggered(alert.condition, Decimal(alert.threshold), quote):
            return

        alert.last_triggered_at = now
        db.add(
            Notification(
                user_id=alert.user_id,
                alert_id=alert.id,
                channel=alert.channel,
                message=build_message(symbol, alert.condition, Decimal(alert.threshold), quote),
                status=NotificationStatus.queued,
            )
        )
        summary.triggered += 1


async def check_alerts(
    session_factory: async_sessionmaker[AsyncSession],
    fetch_quote: QuoteFetcher,
    *,
    now: datetime | None = None,
) -> CheckSummary:
    """Evaluate every active alert once. One failing symbol never stops the run."""
    started = time.monotonic()
    now = now or utcnow()
    summary = CheckSummary()

    async with session_factory() as db:
        rows = (
            await db.execute(
                select(Alert.id, Stock.symbol)
                .join(Stock, Stock.id == Alert.stock_id)
                .where(Alert.is_active.is_(True))
                .order_by(Stock.symbol)
            )
        ).all()
    alerts_by_symbol: dict[str, list[uuid.UUID]] = {}
    for alert_id, symbol in rows:
        alerts_by_symbol.setdefault(symbol, []).append(alert_id)

    symbols = list(alerts_by_symbol)
    summary.symbols_checked = len(symbols)
    # One quote per symbol, concurrently; each call goes through the cache and the limiter.
    quotes = await asyncio.gather(*(fetch_quote(s) for s in symbols), return_exceptions=True)

    for symbol, result in zip(symbols, quotes, strict=True):
        alert_ids = alerts_by_symbol[symbol]
        if isinstance(result, BaseException):
            if not isinstance(result, (ProviderError, SymbolNotFound)):
                logger.exception("unexpected error fetching %s", symbol, exc_info=result)
            else:
                logger.warning("check_alerts: quote for %s failed: %s", symbol, result)
            summary.errors += 1
            summary.error_symbols.append(symbol)
            continue
        if result.stale:
            summary.skipped_stale += len(alert_ids)
            continue
        for alert_id in alert_ids:
            try:
                await _process_alert(session_factory, alert_id, symbol, result.value, now, summary)
            except Exception:  # noqa: BLE001 - one bad alert must not stop the run
                logger.exception("check_alerts: alert %s (%s) failed", alert_id, symbol)
                summary.errors += 1

    summary.duration_ms = int((time.monotonic() - started) * 1000)
    return summary


async def run_check_alerts(
    session_factory: async_sessionmaker[AsyncSession],
    redis: Redis,
    fetch_quote: QuoteFetcher,
    *,
    lock_seconds: int | None = None,
    min_interval: float | None = None,
) -> CheckSummary | None:
    """check_alerts under a Redis lock. Returns None (and logs) when skipped.

    Skips if another run is in progress, or if a run started less than `min_interval`
    seconds ago (default: half of ALERT_CHECK_SECONDS). The second guard stops arq from
    firing a burst of catch-up runs after the host or container was paused.
    """
    token = uuid.uuid4().hex
    ttl = lock_seconds or max(settings.ALERT_CHECK_SECONDS * 5, 300)
    if not await redis.set(RUN_LOCK_KEY, token, nx=True, ex=ttl):
        logger.info("check_alerts: previous run still in progress, skipping")
        return None
    interval = settings.ALERT_CHECK_SECONDS / 2 if min_interval is None else min_interval
    if interval >= 1 and not await redis.set(LAST_RUN_KEY, "1", nx=True, ex=int(interval)):
        logger.info("check_alerts: a run started less than %ss ago, skipping", int(interval))
        await redis.delete(RUN_LOCK_KEY)
        return None
    try:
        summary = await check_alerts(session_factory, fetch_quote)
        logger.info("%s", summary)
        return summary
    finally:
        if await redis.get(RUN_LOCK_KEY) == token:
            await redis.delete(RUN_LOCK_KEY)


def market_quote_fetcher(redis: Redis, session_factory: async_sessionmaker[AsyncSession]) -> QuoteFetcher:
    """Fetch quotes through MarketDataService (cache, coalescing, limiter, stale flag)."""
    from app.providers.registry import build_providers

    providers = build_providers(redis, max_wait=settings.ALERT_PROVIDER_MAX_WAIT_SECONDS)

    async def fetch(symbol: str) -> Fetched[Quote]:
        async with session_factory() as db:  # get_quote does not touch the DB
            return await MarketDataService(redis, db, providers).get_quote(symbol)

    return fetch

