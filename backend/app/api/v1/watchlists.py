"""Watchlist routes (prefix /watchlists). Logic lives in app.services.watchlists."""

import uuid

from fastapi import APIRouter, Depends, Response, status

from app.api.deps import CurrentUser, DbSession, MarketData, Symbol, market_rate_limit
from app.schemas.features import (
    WatchlistCreate,
    WatchlistDetail,
    WatchlistItemCreate,
    WatchlistItemOut,
    WatchlistOut,
    WatchlistReorder,
    WatchlistsResponse,
    WatchlistUpdate,
)
from app.services import watchlists as service

router = APIRouter(prefix="/watchlists", tags=["watchlists"], dependencies=[Depends(market_rate_limit)])


def _out(watchlist: object, item_count: int) -> WatchlistOut:
    return WatchlistOut.model_validate(watchlist).model_copy(update={"item_count": item_count})


@router.get("", response_model=WatchlistsResponse)
async def list_watchlists(user: CurrentUser, db: DbSession) -> WatchlistsResponse:
    """Your watchlists with item counts. A first call creates "My Watchlist"."""
    summaries = await service.list_watchlists(db, user)
    return WatchlistsResponse(items=[_out(s.watchlist, s.item_count) for s in summaries])


@router.post("", response_model=WatchlistOut, status_code=status.HTTP_201_CREATED)
async def create_watchlist(data: WatchlistCreate, user: CurrentUser, db: DbSession) -> WatchlistOut:
    """Create a watchlist (max 10)."""
    return _out(await service.create_watchlist(db, user, data.name), 0)


@router.get("/{watchlist_id}", response_model=WatchlistDetail)
async def get_watchlist(
    watchlist_id: uuid.UUID, user: CurrentUser, db: DbSession, market: MarketData
) -> WatchlistDetail:
    """Items with quotes. An item whose quote failed has quote=null."""
    watchlist, entries = await service.get_entries(db, user, watchlist_id, market)
    base = _out(watchlist, len(entries))
    return WatchlistDetail(
        **base.model_dump(),
        items=[WatchlistItemOut(**vars(e)) for e in entries],
    )


@router.patch("/{watchlist_id}", response_model=WatchlistOut)
async def update_watchlist(
    watchlist_id: uuid.UUID, data: WatchlistUpdate, user: CurrentUser, db: DbSession
) -> WatchlistOut:
    """Rename or move a watchlist."""
    watchlist = await service.update_watchlist(db, user, watchlist_id, data.name, data.sort_order)
    return _out(watchlist, await service.item_count(db, watchlist.id))


@router.delete("/{watchlist_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_watchlist(watchlist_id: uuid.UUID, user: CurrentUser, db: DbSession) -> Response:
    """Delete a watchlist and its items."""
    await service.delete_watchlist(db, user, watchlist_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{watchlist_id}/items", status_code=status.HTTP_201_CREATED)
async def add_item(
    watchlist_id: uuid.UUID, data: WatchlistItemCreate, user: CurrentUser, db: DbSession
) -> dict[str, str]:
    """Add a stock (max 50 per watchlist)."""
    stock = await service.add_item(db, user, watchlist_id, data.symbol)
    return {"symbol": stock.symbol, "name": stock.name}


@router.put("/{watchlist_id}/items/order", status_code=status.HTTP_204_NO_CONTENT)
async def reorder_items(
    watchlist_id: uuid.UUID, data: WatchlistReorder, user: CurrentUser, db: DbSession
) -> Response:
    """Set the item order. Symbols not listed keep their order after the listed ones."""
    await service.reorder_items(db, user, watchlist_id, data.symbols)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/{watchlist_id}/items/{symbol}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_item(watchlist_id: uuid.UUID, symbol: Symbol, user: CurrentUser, db: DbSession) -> Response:
    """Remove a stock from the watchlist."""
    await service.remove_item(db, user, watchlist_id, symbol)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
