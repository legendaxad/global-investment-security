"""Daily candles: price_candles is the store, Massive fills in only the missing dates."""

import logging
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Literal

from redis.asyncio import Redis
from sqlalchemy import case, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.base import as_utc
from app.models.market import CandleInterval, Exchange, PriceCandle, Stock
from app.providers.base import Candle, CandleProvider
from app.providers.errors import ProviderError, ProviderNotConfigured, SymbolNotFound
from app.providers.massive import NAME as MASSIVE, day_start_utc

logger = logging.getLogger(__name__)

CandleRange = Literal["1M", "3M", "6M", "1Y", "2Y"]
RANGE_DAYS: dict[str, int] = {"1M": 31, "3M": 92, "6M": 183, "1Y": 366, "2Y": 731}
US_EXCHANGES = ("NASDAQ", "NYSE")

# A gap at the start of the range smaller than this is weekends/holidays, not missing data.
HEAD_GAP_TOLERANCE_DAYS = 4
# Redis markers that stop us re-asking Massive for dates it has no bars for.
FLOOR_KEY = "md:v1:candles_floor:{symbol}"  # earliest date already requested
CHECKED_KEY = "md:v1:candles_checked:{symbol}"  # latest trading day already requested
CHECKED_TTL = 3600
FLOOR_TTL = 30 * 86400


@dataclass
class CandleSeries:
    """Candles for a symbol, oldest first. stale=True: the provider failed, DB data only."""

    symbol: str
    candles: list[Candle]
    stale: bool = False


@dataclass
class SyncResult:
    """What one sync run fetched and stored."""

    fetched: int = 0
    inserted: int = 0
    ranges: list[tuple[date, date]] | None = None


def us_market_today() -> date:
    """Today's date in New York, close enough without time-zone data (UTC-5)."""
    return (datetime.now(UTC) - timedelta(hours=5)).date()


def last_complete_trading_day(today: date) -> date:
    """The most recent weekday before today. Its daily bar should be final by now."""
    day = today - timedelta(days=1)
    while day.weekday() >= 5:
        day -= timedelta(days=1)
    return day


async def find_us_stock(db: AsyncSession, symbol: str) -> Stock | None:
    """Find a NASDAQ/NYSE stock by symbol, preferring active rows."""
    return await db.scalar(
        select(Stock)
        .join(Exchange, Stock.exchange_id == Exchange.id)
        .where(Stock.symbol == symbol, Exchange.code.in_(US_EXCHANGES))
        .order_by(case((Stock.is_active.is_(True), 0), else_=1))
        .limit(1)
    )


async def load_candles(db: AsyncSession, stock_id: int, start: date, end: date) -> list[Candle]:
    """Read stored daily candles between two dates (inclusive), oldest first."""
    rows = await db.scalars(
        select(PriceCandle)
        .where(
            PriceCandle.stock_id == stock_id,
            PriceCandle.interval == CandleInterval.one_day,
            PriceCandle.ts >= day_start_utc(start),
            PriceCandle.ts <= day_start_utc(end),
        )
        .order_by(PriceCandle.ts)
    )
    return [
        Candle(
            ts=as_utc(r.ts),
            open=float(r.open),
            high=float(r.high),
            low=float(r.low),
            close=float(r.close),
            volume=int(r.volume),
        )
        for r in rows
    ]


async def upsert_candles(db: AsyncSession, stock_id: int, candles: list[Candle]) -> int:
    """Insert candles, skipping ones that already exist. Returns rows inserted."""
    if not candles:
        return 0
    dialect = (await db.connection()).dialect.name
    if dialect == "postgresql":
        from sqlalchemy.dialects.postgresql import insert
    else:
        from sqlalchemy.dialects.sqlite import insert

    rows = [
        {
            "stock_id": stock_id,
            "interval": CandleInterval.one_day,
            "ts": c.ts,
            "open": Decimal(str(c.open)),
            "high": Decimal(str(c.high)),
            "low": Decimal(str(c.low)),
            "close": Decimal(str(c.close)),
            "volume": c.volume,
        }
        for c in candles
    ]
    inserted = 0
    for i in range(0, len(rows), 1000):
        stmt = insert(PriceCandle).values(rows[i : i + 1000]).on_conflict_do_nothing(
            index_elements=["stock_id", "interval", "ts"]
        )
        result = await db.execute(stmt)
        inserted += max(result.rowcount or 0, 0)
    await db.commit()
    return inserted


async def _get_date(redis: Redis, key: str) -> date | None:
    value = await redis.get(key)
    try:
        return date.fromisoformat(value) if value else None
    except ValueError:
        return None


async def missing_ranges(
    redis: Redis, symbol: str, stored: list[Candle], start: date, last_day: date
) -> list[tuple[date, date]]:
    """Date ranges inside [start, last_day] that we still need to ask the provider for."""
    if start > last_day:
        return []
    floor = await _get_date(redis, FLOOR_KEY.format(symbol=symbol))
    checked = await _get_date(redis, CHECKED_KEY.format(symbol=symbol))
    if not stored:
        if floor is not None and floor <= start and checked is not None and checked >= last_day:
            return []  # asked before, the provider had nothing
        return [(start, last_day)]

    ranges: list[tuple[date, date]] = []
    first, last = stored[0].ts.date(), stored[-1].ts.date()
    if (first - start).days > HEAD_GAP_TOLERANCE_DAYS and (floor is None or start < floor):
        ranges.append((start, first - timedelta(days=1)))
    if last < last_day and (checked is None or checked < last_day):
        ranges.append((last + timedelta(days=1), last_day))
    return ranges


async def sync_daily_candles(
    db: AsyncSession,
    redis: Redis,
    provider: CandleProvider,
    stock: Stock,
    start: date,
    last_day: date,
) -> SyncResult:
    """Fetch only the missing date ranges from the provider and store them."""
    stock_id, symbol = stock.id, stock.symbol
    stored = await load_candles(db, stock_id, start, last_day)
    ranges = await missing_ranges(redis, symbol, stored, start, last_day)
    result = SyncResult(ranges=ranges)
    for range_start, range_end in ranges:
        candles = await provider.get_daily_candles(symbol, range_start, range_end)
        candles = [c for c in candles if range_start <= c.ts.date() <= range_end]
        result.fetched += len(candles)
        result.inserted += await upsert_candles(db, stock_id, candles)

    if ranges:
        floor_key, checked_key = FLOOR_KEY.format(symbol=symbol), CHECKED_KEY.format(symbol=symbol)
        floor = await _get_date(redis, floor_key)
        if floor is None or start < floor:
            await redis.set(floor_key, start.isoformat(), ex=FLOOR_TTL)
        await redis.set(checked_key, last_day.isoformat(), ex=CHECKED_TTL)
    return result


async def get_daily_candles(
    db: AsyncSession,
    redis: Redis,
    provider: CandleProvider | None,
    symbol: str,
    range_: str,
    *,
    max_history_days: int,
    today: date | None = None,
) -> CandleSeries:
    """Daily candles for a range, oldest first. Reads the DB first, fetches only gaps.

    If the provider fails (or is not configured) but we have stored candles, those are
    returned with stale=True. Without any stored candles the error is raised.
    """
    stock = await find_us_stock(db, symbol)
    if stock is None:
        raise SymbolNotFound(symbol)
    stock_id = stock.id  # read now: a rollback below expires the ORM object

    today = today or us_market_today()
    start = max(today - timedelta(days=RANGE_DAYS[range_]), today - timedelta(days=max_history_days))
    last_day = last_complete_trading_day(today)
    stale = False

    try:
        if provider is None:
            if await missing_ranges(redis, symbol, await load_candles(db, stock_id, start, last_day), start, last_day):
                raise ProviderNotConfigured(MASSIVE)
        else:
            await sync_daily_candles(db, redis, provider, stock, start, last_day)
    except (ProviderError, SymbolNotFound) as exc:
        await db.rollback()
        if not await load_candles(db, stock_id, start, today):
            raise
        logger.info("candles for %s served from DB only: %s", symbol, exc)
        stale = True

    candles = await load_candles(db, stock_id, start, today)
    if not candles and provider is not None and not stale:
        raise SymbolNotFound(symbol)
    return CandleSeries(symbol=symbol, candles=candles, stale=stale)
