"""Watchlists and their items. Every query is scoped to the owner.

Another user's watchlist is reported as 404, never 403, so its existence is not revealed.
"""

import asyncio
import uuid
from dataclasses import dataclass

from sqlalchemy import case, delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.errors import AppError, not_found
from app.models.features import Watchlist, WatchlistItem
from app.models.market import Exchange, Stock
from app.models.user import User
from app.providers.base import Quote
from app.services.market_data import MarketDataService, normalize_symbol

DEFAULT_WATCHLIST_NAME = "My Watchlist"
WATCHLIST_NOT_FOUND = "Watchlist not found"


@dataclass
class WatchlistSummary:
    """A watchlist with its item count."""

    watchlist: Watchlist
    item_count: int


@dataclass
class WatchlistEntry:
    """One stock in a watchlist, with a quote when one could be fetched."""

    symbol: str
    name: str
    exchange: str
    sort_order: int
    quote: Quote | None
    stale: bool


async def get_owned(db: AsyncSession, user: User, watchlist_id: uuid.UUID) -> Watchlist:
    """Load a watchlist owned by the user, or raise 404."""
    watchlist = await db.scalar(
        select(Watchlist).where(Watchlist.id == watchlist_id, Watchlist.user_id == user.id)
    )
    if watchlist is None:
        raise not_found(WATCHLIST_NOT_FOUND)
    return watchlist


async def find_stock(db: AsyncSession, symbol: str) -> Stock:
    """Find an active stock by symbol on any exchange, or raise 404."""
    stock = await db.scalar(
        select(Stock)
        .where(Stock.symbol == symbol)
        .order_by(case((Stock.is_active.is_(True), 0), else_=1), Stock.id)
        .limit(1)
    )
    if stock is None:
        raise not_found("Symbol not found", code="symbol_not_found")
    return stock


async def list_watchlists(db: AsyncSession, user: User) -> list[WatchlistSummary]:
    """The user's watchlists with item counts. Creates "My Watchlist" if there are none."""
    stmt = (
        select(Watchlist, func.count(WatchlistItem.stock_id))
        .outerjoin(WatchlistItem, WatchlistItem.watchlist_id == Watchlist.id)
        .where(Watchlist.user_id == user.id)
        .group_by(Watchlist.id)
        .order_by(Watchlist.sort_order, Watchlist.created_at)
    )
    rows = (await db.execute(stmt)).all()
    if not rows:
        db.add(Watchlist(user_id=user.id, name=DEFAULT_WATCHLIST_NAME, sort_order=0))
        await db.commit()
        rows = (await db.execute(stmt)).all()
    return [WatchlistSummary(w, count) for w, count in rows]


async def get_default(db: AsyncSession, user: User) -> Watchlist:
    """The user's first watchlist (created if there are none). The bot uses this one."""
    return (await list_watchlists(db, user))[0].watchlist


async def create_watchlist(db: AsyncSession, user: User, name: str) -> Watchlist:
    """Create a watchlist at the end of the user's list (max MAX_WATCHLISTS_PER_USER)."""
    count, max_order = (
        await db.execute(
            select(func.count(Watchlist.id), func.max(Watchlist.sort_order)).where(Watchlist.user_id == user.id)
        )
    ).one()
    if count >= settings.MAX_WATCHLISTS_PER_USER:
        raise AppError(409, f"You can have at most {settings.MAX_WATCHLISTS_PER_USER} watchlists")
    watchlist = Watchlist(user_id=user.id, name=name, sort_order=(max_order + 1) if max_order is not None else 0)
    db.add(watchlist)
    await db.commit()
    return watchlist


async def update_watchlist(
    db: AsyncSession, user: User, watchlist_id: uuid.UUID, name: str | None, sort_order: int | None
) -> Watchlist:
    """Rename and/or move a watchlist."""
    watchlist = await get_owned(db, user, watchlist_id)
    if name is not None:
        watchlist.name = name
    if sort_order is not None:
        watchlist.sort_order = sort_order
    await db.commit()
    return watchlist


async def delete_watchlist(db: AsyncSession, user: User, watchlist_id: uuid.UUID) -> None:
    """Delete a watchlist and its items."""
    watchlist = await get_owned(db, user, watchlist_id)
    await db.execute(delete(WatchlistItem).where(WatchlistItem.watchlist_id == watchlist.id))
    await db.delete(watchlist)
    await db.commit()


async def item_count(db: AsyncSession, watchlist_id: uuid.UUID) -> int:
    """Number of items in a watchlist."""
    return await db.scalar(
        select(func.count()).select_from(WatchlistItem).where(WatchlistItem.watchlist_id == watchlist_id)
    ) or 0


async def get_entries(
    db: AsyncSession, user: User, watchlist_id: uuid.UUID, market: MarketDataService
) -> tuple[Watchlist, list[WatchlistEntry]]:
    """Items with quotes, fetched concurrently. A failed quote gives quote=None for that item."""
    watchlist = await get_owned(db, user, watchlist_id)
    rows = (
        await db.execute(
            select(Stock.symbol, Stock.name, Exchange.code, WatchlistItem.sort_order)
            .join(Stock, Stock.id == WatchlistItem.stock_id)
            .join(Exchange, Exchange.id == Stock.exchange_id)
            .where(WatchlistItem.watchlist_id == watchlist.id)
            .order_by(WatchlistItem.sort_order, WatchlistItem.added_at)
        )
    ).all()
    # get_quote uses the Redis cache and the provider limiter; errors stay per item.
    quotes = await asyncio.gather(*(market.get_quote(r.symbol) for r in rows), return_exceptions=True)
    entries: list[WatchlistEntry] = []
    for row, quote in zip(rows, quotes, strict=True):
        ok = not isinstance(quote, BaseException)
        entries.append(
            WatchlistEntry(
                symbol=row.symbol,
                name=row.name,
                exchange=row.code,
                sort_order=row.sort_order,
                quote=quote.value if ok else None,  # type: ignore[union-attr]
                stale=quote.stale if ok else False,  # type: ignore[union-attr]
            )
        )
    return watchlist, entries


async def add_item(db: AsyncSession, user: User, watchlist_id: uuid.UUID, raw_symbol: str) -> Stock:
    """Add a stock (must exist in stocks) to the end of a watchlist."""
    watchlist = await get_owned(db, user, watchlist_id)
    stock = await find_stock(db, normalize_symbol(raw_symbol))
    exists = await db.scalar(
        select(WatchlistItem.stock_id).where(
            WatchlistItem.watchlist_id == watchlist.id, WatchlistItem.stock_id == stock.id
        )
    )
    if exists is not None:
        raise AppError(409, f"{stock.symbol} is already in this watchlist", code="already_in_watchlist")
    count, max_order = (
        await db.execute(
            select(func.count(), func.max(WatchlistItem.sort_order)).where(WatchlistItem.watchlist_id == watchlist.id)
        )
    ).one()
    if count >= settings.MAX_WATCHLIST_ITEMS:
        raise AppError(
            409, f"A watchlist can hold at most {settings.MAX_WATCHLIST_ITEMS} stocks", code="watchlist_full"
        )
    db.add(
        WatchlistItem(
            watchlist_id=watchlist.id,
            stock_id=stock.id,
            sort_order=(max_order + 1) if max_order is not None else 0,
        )
    )
    try:
        await db.commit()
    except IntegrityError as exc:  # a concurrent request added it first
        await db.rollback()
        raise AppError(409, f"{stock.symbol} is already in this watchlist", code="already_in_watchlist") from exc
    return stock


async def _items_by_symbol(db: AsyncSession, watchlist_id: uuid.UUID) -> dict[str, WatchlistItem]:
    rows = await db.execute(
        select(Stock.symbol, WatchlistItem)
        .join(Stock, Stock.id == WatchlistItem.stock_id)
        .where(WatchlistItem.watchlist_id == watchlist_id)
    )
    return {symbol: item for symbol, item in rows.all()}


async def remove_item(db: AsyncSession, user: User, watchlist_id: uuid.UUID, raw_symbol: str) -> None:
    """Remove a stock from a watchlist (404 if it is not in it)."""
    watchlist = await get_owned(db, user, watchlist_id)
    item = (await _items_by_symbol(db, watchlist.id)).get(normalize_symbol(raw_symbol))
    if item is None:
        raise not_found("Symbol is not in this watchlist", code="not_in_watchlist")
    await db.delete(item)
    await db.commit()


async def reorder_items(db: AsyncSession, user: User, watchlist_id: uuid.UUID, symbols: list[str]) -> None:
    """Put items in the given order. Items not listed keep their order, after the listed ones."""
    watchlist = await get_owned(db, user, watchlist_id)
    items = await _items_by_symbol(db, watchlist.id)
    wanted = [normalize_symbol(s) for s in symbols]
    unknown = [s for s in wanted if s not in items]
    if unknown:
        raise AppError(422, f"Not in this watchlist: {', '.join(unknown)}")
    rest = sorted((s for s in items if s not in set(wanted)), key=lambda s: items[s].sort_order)
    for position, symbol in enumerate(wanted + rest):
        items[symbol].sort_order = position
    await db.commit()
