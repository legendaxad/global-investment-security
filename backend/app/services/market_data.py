"""Market data service: the only module routes call for market data.

Cache-aside in Redis (JSON) with:
  * versioned keys            md:v1:<kind>:<key>
  * request coalescing        one provider call per key, however many requests miss at once
  * a "last known good" copy  md:v1:lkg:<kind>:<key>, served with stale=True if the provider fails
"""

import asyncio
import json
import logging
import re
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any, Generic, TypeVar

from pydantic import BaseModel, TypeAdapter
from redis.asyncio import Redis
from sqlalchemy import case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import stats
from app.core.config import Settings, settings
from app.models.base import as_utc, utcnow
from app.models.market import Exchange, Stock
from app.providers.base import CompanyProfile, DividendEvent, EarningsEvent, KeyMetrics, NewsItem, Quote, SymbolMatch
from app.providers.errors import ProviderError, ProviderNotConfigured, ProviderRateLimited, SymbolNotFound
from app.providers.registry import Providers
from app.services import candles as candle_store
from app.services.candles import CandleSeries
from app.services.heatmap_universe import HEATMAP_STOCKS, MOVERS_COUNT

logger = logging.getLogger(__name__)

DISCLAIMER = "Delayed data. Educational information, not financial advice."
CACHE_VERSION = "v1"
SYMBOL_RE = re.compile(r"^[A-Z0-9.\-]{1,16}$")
OVERVIEW_SYMBOLS: tuple[tuple[str, str], ...] = (
    ("SPY", "S&P 500 (SPY)"),
    ("QQQ", "Nasdaq-100 (QQQ)"),
    ("DIA", "Dow Jones (DIA)"),
)
PROFILE_REFRESH_AFTER = timedelta(hours=24)
MARKET_NEWS_LIMIT = 20
COMPANY_NEWS_LIMIT = 10
COMPANY_NEWS_DAYS = 7
EARNINGS_AHEAD_DAYS = 14
SYMBOL_EARNINGS_BACK_DAYS = 120
SYMBOL_EARNINGS_AHEAD_DAYS = 120
DIVIDEND_HISTORY_DAYS = 5 * 366  # five years of payments: enough for history, growth and frequency
LOCK_TTL_MS = 15_000
LOCK_WAIT_SECONDS = 8.0

T = TypeVar("T")


def normalize_symbol(raw: str) -> str:
    """Uppercase a symbol and check it against SYMBOL_RE, or raise ValueError."""
    symbol = raw.strip().upper()
    if not SYMBOL_RE.fullmatch(symbol):
        raise ValueError("Invalid symbol")
    return symbol


def search_rank(query: str, symbol: str, name: str) -> tuple[int, int]:
    """Lower is better: exact symbol, symbol prefix, name prefix, a word in the name
    starting with the query, anything else; then shorter names first."""
    q, sym, nm = query.strip().lower(), symbol.lower(), name.lower()
    if sym == q:
        tier = 0
    elif sym.startswith(q):
        tier = 1
    elif nm.startswith(q):
        tier = 2
    elif f" {q}" in nm:
        tier = 3
    else:
        tier = 4
    return tier, len(name)


@dataclass
class Fetched(Generic[T]):
    """A value plus where it came from."""

    value: T
    cached: bool
    stale: bool
    as_of: datetime


class OverviewItem(BaseModel):
    """One index proxy in the market overview."""

    symbol: str
    label: str
    quote: Quote | None = None
    stale: bool = False


class HeatmapItem(BaseModel):
    """One heatmap tile. market_cap (USD) sizes the tile; quote is None if it failed."""

    symbol: str
    name: str
    sector: str
    market_cap: float
    quote: Quote | None = None
    stale: bool = False


class Heatmap(BaseModel):
    """The tiles, plus the biggest gainers and losers among them (by % change)."""

    items: list[HeatmapItem]
    gainers: list[HeatmapItem]
    losers: list[HeatmapItem]


def pick_movers(items: list[HeatmapItem], count: int = MOVERS_COUNT) -> tuple[list[HeatmapItem], list[HeatmapItem]]:
    """Top `count` gainers (largest % rise first) and losers (largest % fall first).
    A stock that did not move the right way is never listed as a gainer or loser."""
    priced = [i for i in items if i.quote is not None and i.quote.change_pct is not None]
    by_pct = sorted(priced, key=lambda i: (i.quote.change_pct, i.symbol))  # type: ignore[union-attr]
    gainers = [i for i in reversed(by_pct) if i.quote.change_pct > 0][:count]  # type: ignore[union-attr,operator]
    losers = [i for i in by_pct if i.quote.change_pct < 0][:count]  # type: ignore[union-attr,operator]
    return gainers, losers


class _KeyLocks:
    """One asyncio.Lock per cache key, removed again when nobody holds or waits for it."""

    def __init__(self) -> None:
        self._locks: dict[str, tuple[asyncio.Lock, int]] = {}

    @asynccontextmanager
    async def hold(self, key: str) -> AsyncIterator[None]:
        lock, users = self._locks.get(key, (asyncio.Lock(), 0))
        self._locks[key] = (lock, users + 1)
        try:
            async with lock:
                yield
        finally:
            lock, users = self._locks[key]
            if users <= 1:
                del self._locks[key]
            else:
                self._locks[key] = (lock, users - 1)


_local_locks = _KeyLocks()


async def _record_provider_error(redis: Redis, exc: ProviderError) -> None:
    """For /admin: the provider's last error, and how often it rate-limited us (per minute)."""
    if isinstance(exc, ProviderNotConfigured):
        return
    await stats.set_status(
        redis, f"provider:{exc.provider}:last_error",
        {"at": utcnow().isoformat(), "error": str(exc)[:160], "kind": type(exc).__name__},
        ttl=7 * 86400,
    )
    if isinstance(exc, ProviderRateLimited):
        await stats.incr(redis, f"provider_rate_limited:{exc.provider}")


def _key(kind: str, key: str) -> str:
    return f"md:{CACHE_VERSION}:{kind}:{key}"


def _lkg_key(kind: str, key: str) -> str:
    return f"md:{CACHE_VERSION}:lkg:{kind}:{key}"


class MarketDataService:
    """Quotes, search, profiles, metrics, candles and the overview, cached in Redis."""

    def __init__(
        self, redis: Redis, db: AsyncSession, providers: Providers, cfg: Settings = settings
    ) -> None:
        self.redis = redis
        self.db = db
        self.providers = providers
        self.cfg = cfg

    # ---------------------------------------------------------------- cache core

    async def _read(self, key: str, adapter: TypeAdapter[T]) -> tuple[T, datetime] | None:
        """Read a cache entry. A cached "not found" re-raises SymbolNotFound."""
        raw = await self.redis.get(key)
        if raw is None:
            return None
        try:
            entry = json.loads(raw)
            if entry.get("not_found"):
                raise SymbolNotFound(entry.get("symbol", ""))
            return adapter.validate_python(entry["data"]), datetime.fromisoformat(entry["as_of"])
        except (ValueError, KeyError, TypeError):
            logger.warning("dropping unreadable cache entry %s", key)
            await self.redis.delete(key)
            return None

    async def _write(self, kind: str, key: str, value: Any, adapter: TypeAdapter[Any], ttl: int, as_of: datetime) -> None:
        entry = json.dumps({"as_of": as_of.isoformat(), "data": adapter.dump_python(value, mode="json")})
        async with self.redis.pipeline(transaction=False) as pipe:
            pipe.set(_key(kind, key), entry, ex=ttl)
            pipe.set(_lkg_key(kind, key), entry, ex=self.cfg.CACHE_TTL_LAST_KNOWN_GOOD)
            await pipe.execute()

    @asynccontextmanager
    async def _redis_lock(self, name: str) -> AsyncIterator[bool]:
        """A short cross-process lock. Yields False if another process holds it."""
        lock_key, token = f"{name}:lock", uuid.uuid4().hex
        acquired = bool(await self.redis.set(lock_key, token, nx=True, px=LOCK_TTL_MS))
        try:
            yield acquired
        finally:
            if acquired and await self.redis.get(lock_key) == token:
                await self.redis.delete(lock_key)

    async def _cached(
        self,
        kind: str,
        key: str,
        ttl: int | Callable[[T], int],
        fetch: Callable[[], Awaitable[T]],
        adapter: TypeAdapter[T],
        *,
        cache_if: Callable[[T], bool] = lambda _: True,
        on_fresh: Callable[[T], Awaitable[None]] | None = None,
    ) -> Fetched[T]:
        """Cache-aside with coalescing and a last-known-good fallback."""
        fresh_key = _key(kind, key)
        if (hit := await self._read(fresh_key, adapter)) is not None:
            if kind == "quote":
                await stats.incr(self.redis, "quote_cache_hits")
            return Fetched(hit[0], cached=True, stale=False, as_of=hit[1])

        # Coalesce: concurrent misses in this process queue on one asyncio lock, and
        # other processes are held back by a short Redis lock.
        async with _local_locks.hold(fresh_key):
            if (hit := await self._read(fresh_key, adapter)) is not None:
                return Fetched(hit[0], cached=True, stale=False, as_of=hit[1])

            async with self._redis_lock(fresh_key) as acquired:
                if not acquired:
                    waited = await self._wait_for_other_process(fresh_key, adapter)
                    if waited is not None:
                        return waited

                try:
                    value = await fetch()
                except SymbolNotFound as exc:
                    marker = json.dumps({"not_found": True, "symbol": exc.symbol})
                    await self.redis.set(fresh_key, marker, ex=self.cfg.CACHE_TTL_NOT_FOUND)
                    raise
                except ProviderError as exc:
                    await _record_provider_error(self.redis, exc)
                    if (old := await self._read(_lkg_key(kind, key), adapter)) is not None:
                        logger.info("serving stale %s:%s after provider error: %s", kind, key, exc)
                        return Fetched(old[0], cached=True, stale=True, as_of=old[1])
                    raise

                as_of = utcnow()
                if cache_if(value):
                    seconds = ttl(value) if callable(ttl) else ttl
                    await self._write(kind, key, value, adapter, seconds, as_of)
                if on_fresh is not None:
                    await on_fresh(value)
                return Fetched(value, cached=False, stale=False, as_of=as_of)

    async def _wait_for_other_process(self, key: str, adapter: TypeAdapter[T]) -> Fetched[T] | None:
        """Poll the cache while another process fetches the same key."""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + LOCK_WAIT_SECONDS
        while loop.time() < deadline:
            await asyncio.sleep(0.1)
            if (hit := await self._read(key, adapter)) is not None:
                return Fetched(hit[0], cached=True, stale=False, as_of=hit[1])
        return None  # the other process is slow or died; fetch ourselves

    # ---------------------------------------------------------------- public API

    async def get_quote(self, symbol: str) -> Fetched[Quote]:
        """Latest quote (cached CACHE_TTL_QUOTE)."""
        symbol = normalize_symbol(symbol)
        return await self._cached(
            "quote",
            symbol,
            self.cfg.CACHE_TTL_QUOTE,
            lambda: self.providers.require_quotes().get_quote(symbol),
            TypeAdapter(Quote),
        )

    async def _peek(self, kind: str, key: str, adapter: TypeAdapter[T]) -> Fetched[T] | None:
        """A cached value without calling a provider: fresh, else last-known-good (stale), else None."""
        try:
            if (hit := await self._read(_key(kind, key), adapter)) is not None:
                return Fetched(hit[0], cached=True, stale=False, as_of=hit[1])
            if (old := await self._read(_lkg_key(kind, key), adapter)) is not None:
                return Fetched(old[0], cached=True, stale=True, as_of=old[1])
        except SymbolNotFound:
            return None
        return None

    async def peek_quote(self, symbol: str) -> Fetched[Quote] | None:
        """The cached quote without calling a provider: fresh, else last-known-good (stale), else None."""
        return await self._peek("quote", normalize_symbol(symbol), TypeAdapter(Quote))

    async def get_profile(self, symbol: str) -> Fetched[CompanyProfile]:
        """Company profile (cached CACHE_TTL_PROFILE); a fresh fetch also updates stocks."""
        symbol = normalize_symbol(symbol)
        return await self._cached(
            "profile",
            symbol,
            self.cfg.CACHE_TTL_PROFILE,
            lambda: self.providers.require_quotes().get_profile(symbol),
            TypeAdapter(CompanyProfile),
            on_fresh=self._update_stock_from_profile,
        )

    async def get_metrics(self, symbol: str) -> Fetched[KeyMetrics]:
        """Key metrics (cached CACHE_TTL_METRICS)."""
        symbol = normalize_symbol(symbol)
        return await self._cached(
            "metrics",
            symbol,
            self.cfg.CACHE_TTL_METRICS,
            lambda: self.providers.require_quotes().get_metrics(symbol),
            TypeAdapter(KeyMetrics),
        )

    async def get_stock_detail(
        self, symbol: str
    ) -> tuple[Fetched[CompanyProfile], Fetched[KeyMetrics] | None]:
        """Profile and metrics together. Metrics are optional: a failure there gives None."""
        profile, metrics = await asyncio.gather(
            self.get_profile(symbol), self.get_metrics(symbol), return_exceptions=True
        )
        if isinstance(profile, BaseException):
            raise profile
        if isinstance(metrics, BaseException):
            if not isinstance(metrics, (ProviderError, SymbolNotFound)):
                raise metrics
            logger.info("metrics unavailable for %s: %s", symbol, metrics)
            metrics = None
        return profile, metrics

    async def get_candles(self, symbol: str, range_: str) -> Fetched[CandleSeries]:
        """Daily candles for a range (response cached CACHE_TTL_CANDLES, not when stale)."""
        symbol = normalize_symbol(symbol)

        async def fetch() -> CandleSeries:
            return await candle_store.get_daily_candles(
                self.db,
                self.redis,
                self.providers.candles,
                symbol,
                range_,
                max_history_days=self.cfg.MASSIVE_MAX_HISTORY_DAYS,
            )

        result = await self._cached(
            "candles",
            f"{symbol}:{range_}:1d",
            self.cfg.CACHE_TTL_CANDLES,
            fetch,
            TypeAdapter(CandleSeries),
            cache_if=lambda series: not series.stale,
        )
        if result.value.stale:
            result.stale = True
        return result

    async def search(self, query: str, limit: int = 10) -> list[SymbolMatch]:
        """Search our stocks table; if it finds fewer than 3, add Finnhub /search hits that
        are also in our table. Only supported (NASDAQ/NYSE) symbols are ever returned."""
        query = query.strip()
        results = await self._search_db(query, limit)
        if len(results) >= 3 or self.providers.quotes is None:
            return results

        try:
            remote = await self._cached(
                "search",
                query.lower(),
                self.cfg.CACHE_TTL_SEARCH,
                lambda: self.providers.require_quotes().search(query),
                TypeAdapter(list[SymbolMatch]),
            )
        except ProviderError as exc:
            logger.info("remote search failed, returning local results only: %s", exc)
            return results

        # Finnhub only helps find symbols (e.g. "google" -> GOOGL, whose name is "Alphabet").
        # Keep only the ones in our stocks table (active NASDAQ/NYSE listings) and describe
        # them from our own rows; OTC and other venues are dropped.
        seen = {m.symbol for m in results}
        wanted = [
            m.symbol for m in remote.value if m.symbol not in seen and SYMBOL_RE.fullmatch(m.symbol)
        ]
        results.extend(await self._stocks_by_symbol(wanted))
        results.sort(key=lambda m: search_rank(query, m.symbol, m.name))
        return results[:limit]

    async def _stocks_by_symbol(self, symbols: list[str]) -> list[SymbolMatch]:
        """Active stocks among `symbols`, as SymbolMatch with our name, type and exchange."""
        if not symbols:
            return []
        rows = await self.db.execute(
            select(Stock.symbol, Stock.name, Stock.asset_type, Exchange.code)
            .join(Exchange, Stock.exchange_id == Exchange.id)
            .where(Stock.is_active.is_(True), Stock.symbol.in_(symbols))
        )
        return [SymbolMatch(symbol=s, name=n, type=t, exchange=code) for s, n, t, code in rows.all()]

    async def _search_db(self, query: str, limit: int) -> list[SymbolMatch]:
        """ILIKE on symbol and name, ranked like search_rank (best first)."""
        escaped = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        upper = query.upper()
        rows = await self.db.execute(
            select(Stock.symbol, Stock.name, Stock.asset_type, Exchange.code)
            .join(Exchange, Stock.exchange_id == Exchange.id)
            .where(
                Stock.is_active.is_(True),
                or_(
                    Stock.symbol.ilike(f"%{escaped}%", escape="\\"),
                    Stock.name.ilike(f"%{escaped}%", escape="\\"),
                ),
            )
            .order_by(
                case(
                    (Stock.symbol == upper, 0),
                    (Stock.symbol.ilike(f"{escaped}%", escape="\\"), 1),
                    (Stock.name.ilike(f"{escaped}%", escape="\\"), 2),
                    (Stock.name.ilike(f"% {escaped}%", escape="\\"), 3),
                    else_=4,
                ),
                func.length(Stock.name),
                Stock.symbol,
            )
            .limit(limit)
        )
        return [
            SymbolMatch(symbol=s, name=n, type=t, exchange=code) for s, n, t, code in rows.all()
        ]

    async def get_overview(self) -> Fetched[list[OverviewItem]]:
        """SPY, QQQ and DIA quotes, fetched concurrently (each through the limiter)."""

        async def fetch() -> list[OverviewItem]:
            results = await asyncio.gather(
                *(self.get_quote(symbol) for symbol, _ in OVERVIEW_SYMBOLS), return_exceptions=True
            )
            items: list[OverviewItem] = []
            errors: list[BaseException] = []
            for (symbol, label), res in zip(OVERVIEW_SYMBOLS, results, strict=True):
                if isinstance(res, BaseException):
                    if not isinstance(res, (ProviderError, SymbolNotFound)):
                        raise res
                    errors.append(res)
                    items.append(OverviewItem(symbol=symbol, label=label))
                else:
                    items.append(OverviewItem(symbol=symbol, label=label, quote=res.value, stale=res.stale))
            if len(errors) == len(OVERVIEW_SYMBOLS):
                raise errors[0]
            return items

        return await self._cached(
            "overview",
            "us",
            self.cfg.CACHE_TTL_OVERVIEW,
            fetch,
            TypeAdapter(list[OverviewItem]),
            cache_if=lambda items: all(i.quote is not None and not i.stale for i in items),
        )

    async def get_heatmap(self) -> Fetched[Heatmap]:
        """Quotes for the HEATMAP_STOCKS, sized by market cap, plus top movers.

        Cached CACHE_TTL_HEATMAP as a whole (each quote is also cached on its own). A quote
        that fails leaves a grey tile; only if every quote fails is it an error.
        """

        async def fetch() -> Heatmap:
            caps = await self._market_caps([s.symbol for s in HEATMAP_STOCKS])
            results = await asyncio.gather(
                *(self.get_quote(s.symbol) for s in HEATMAP_STOCKS), return_exceptions=True
            )
            items: list[HeatmapItem] = []
            errors: list[BaseException] = []
            for stock, res in zip(HEATMAP_STOCKS, results, strict=True):
                item = HeatmapItem(
                    symbol=stock.symbol,
                    name=stock.name,
                    sector=stock.sector,
                    market_cap=caps.get(stock.symbol) or stock.approx_cap_b * 1e9,
                )
                if isinstance(res, BaseException):
                    if not isinstance(res, (ProviderError, SymbolNotFound)):
                        raise res
                    errors.append(res)
                else:
                    item.quote, item.stale = res.value, res.stale
                items.append(item)
            if len(errors) == len(HEATMAP_STOCKS):
                raise errors[0]
            gainers, losers = pick_movers(items)
            return Heatmap(items=items, gainers=gainers, losers=losers)

        def ttl(h: Heatmap) -> int:
            # An incomplete map is still cached, briefly: never caching it would refetch
            # every quote each time a quote expires (30 s) and use up the Finnhub budget.
            complete = all(i.quote is not None and not i.stale for i in h.items)
            return self.cfg.CACHE_TTL_HEATMAP if complete else min(60, self.cfg.CACHE_TTL_HEATMAP)

        return await self._cached("heatmap", "us", ttl, fetch, TypeAdapter(Heatmap))

    async def _market_caps(self, symbols: list[str]) -> dict[str, float]:
        """Market caps we already know from company profiles (stocks.market_cap)."""
        rows = await self.db.execute(
            select(Stock.symbol, Stock.market_cap).where(
                Stock.symbol.in_(symbols), Stock.is_active.is_(True), Stock.market_cap.is_not(None)
            )
        )
        return {sym: float(cap) for sym, cap in rows.all() if cap and cap > 0}

    async def get_market_news(self) -> Fetched[list[NewsItem]]:
        """Latest general market headlines (cached CACHE_TTL_NEWS)."""

        async def fetch() -> list[NewsItem]:
            return (await self.providers.require_news().get_market_news())[:MARKET_NEWS_LIMIT]

        return await self._cached("news", "general", self.cfg.CACHE_TTL_NEWS, fetch, TypeAdapter(list[NewsItem]))

    async def get_company_news(self, symbol: str) -> Fetched[list[NewsItem]]:
        """Headlines about one company from the last COMPANY_NEWS_DAYS days (cached CACHE_TTL_NEWS)."""
        symbol = normalize_symbol(symbol)

        async def fetch() -> list[NewsItem]:
            end = utcnow().date()
            start = end - timedelta(days=COMPANY_NEWS_DAYS)
            news = await self.providers.require_news().get_company_news(symbol, start, end)
            return news[:COMPANY_NEWS_LIMIT]

        return await self._cached("news", symbol, self.cfg.CACHE_TTL_NEWS, fetch, TypeAdapter(list[NewsItem]))

    async def get_earnings_calendar(self) -> Fetched[list[EarningsEvent]]:
        """Every US earnings date from today to EARNINGS_AHEAD_DAYS ahead: one provider call
        for all users (cached CACHE_TTL_EARNINGS, keyed by the start date)."""
        start = utcnow().date()
        end = start + timedelta(days=EARNINGS_AHEAD_DAYS)

        async def fetch() -> list[EarningsEvent]:
            return await self.providers.require_news().get_earnings_calendar(start, end)

        return await self._cached(
            "earnings", f"all:{start.isoformat()}", self.cfg.CACHE_TTL_EARNINGS, fetch, TypeAdapter(list[EarningsEvent])
        )

    async def get_symbol_earnings(self, symbol: str) -> Fetched[list[EarningsEvent]]:
        """One company's recent and upcoming earnings (about four months each way)."""
        symbol = normalize_symbol(symbol)
        today = utcnow().date()

        async def fetch() -> list[EarningsEvent]:
            return await self.providers.require_news().get_earnings_calendar(
                today - timedelta(days=SYMBOL_EARNINGS_BACK_DAYS),
                today + timedelta(days=SYMBOL_EARNINGS_AHEAD_DAYS),
                symbol,
            )

        return await self._cached(
            "earnings", f"{symbol}:{today.isoformat()}", self.cfg.CACHE_TTL_EARNINGS, fetch, TypeAdapter(list[EarningsEvent])
        )

    async def get_dividends(self, symbol: str) -> Fetched[list[DividendEvent]]:
        """Cash dividends of the last five years plus declared future ones, newest first
        (Massive, cached CACHE_TTL_DIVIDENDS). A stock that pays none gives an empty list."""
        symbol = normalize_symbol(symbol)

        async def fetch() -> list[DividendEvent]:
            since = utcnow().date() - timedelta(days=DIVIDEND_HISTORY_DAYS)
            return await self.providers.require_dividends().get_dividends(symbol, since)

        return await self._cached(
            "dividends", symbol, self.cfg.CACHE_TTL_DIVIDENDS, fetch, TypeAdapter(list[DividendEvent])
        )

    async def peek_dividends(self, symbol: str) -> Fetched[list[DividendEvent]] | None:
        """Cached dividends without calling the provider (fresh, else last-known-good), else None."""
        return await self._peek("dividends", normalize_symbol(symbol), TypeAdapter(list[DividendEvent]))

    # ---------------------------------------------------------------- DB side effects

    async def _update_stock_from_profile(self, profile: CompanyProfile) -> None:
        """Copy profile fields onto the stocks row, at most once per 24h.

        A row that was never enriched (no logo and no market cap yet, e.g. just loaded by
        load_us_stocks) is updated straight away.
        """
        stock = await candle_store.find_us_stock(self.db, profile.symbol)
        if stock is None:
            return
        never_enriched = stock.logo_url is None and stock.market_cap is None
        if not never_enriched and as_utc(stock.updated_at) > utcnow() - PROFILE_REFRESH_AFTER:
            return
        stock.name = profile.name[:255]
        if profile.industry:
            stock.industry = profile.industry[:100]
        if profile.market_cap is not None:
            stock.market_cap = Decimal(str(round(profile.market_cap, 2)))
        if profile.logo_url:
            stock.logo_url = profile.logo_url[:500]
        stock.updated_at = datetime.now(UTC)
        await self.db.commit()
