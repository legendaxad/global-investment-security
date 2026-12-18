"""Paper trading routes (prefix /paper): a virtual-money simulator. Logic: app.services.paper."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response, status

from app.api.deps import Client, CurrentUser, DbSession, MarketData, RedisClient, market_rate_limit
from app.core import rate_limit
from app.core.config import settings
from app.core.errors import AppError
from app.models.paper import PaperOrderStatus
from app.schemas.paper import (
    EstimateOut,
    LeaderboardJoin,
    LeaderboardOut,
    OrderCreate,
    OrderOut,
    OrderPreview,
    OrdersResponse,
    PaperStatus,
    PortfolioOut,
    ResetRequest,
)
from app.services import paper as service
from app.services import paper_leaderboard

router = APIRouter(prefix="/paper", tags=["paper trading"], dependencies=[Depends(market_rate_limit)])


@router.get("/status", response_model=PaperStatus)
async def paper_status(user: CurrentUser) -> PaperStatus:
    """Whether paper trading is open to you (PAPER_TRADING_ENABLED)."""
    return PaperStatus(enabled=settings.paper_enabled_for(user.role.value))


@router.get("/portfolio", response_model=PortfolioOut)
async def get_portfolio(user: CurrentUser, db: DbSession, market: MarketData) -> PortfolioOut:
    """Your virtual portfolio (created with $100,000 virtual on first use), marked to cached quotes."""
    return PortfolioOut.from_view(await service.portfolio_view(db, user, service.cached_prices(market)))


@router.post("/orders/preview", response_model=EstimateOut)
async def preview_order(data: OrderPreview, user: CurrentUser, db: DbSession, market: MarketData) -> EstimateOut:
    """What an order would cost at the current quote, with fee and slippage. Nothing is saved."""
    est = await service.preview_order(db, user, market.get_quote, symbol=data.symbol, side=data.side, qty=data.qty)
    return EstimateOut.from_estimate(est)


@router.post("/orders", response_model=OrderOut, status_code=status.HTTP_201_CREATED)
async def place_order(
    data: OrderCreate, user: CurrentUser, db: DbSession, market: MarketData, response: Response
) -> OrderOut:
    """Place a pending market order (whole shares, long only, US stocks). Filled by the worker after
    the fill delay at the first fresh quote. A repeated client_order_id returns the first order (200)."""
    view, created = await service.place_order(
        db, user, market.get_quote, symbol=data.symbol, side=data.side, qty=data.qty,
        client_order_id=data.client_order_id,
    )
    if not created:
        response.status_code = status.HTTP_200_OK
    return OrderOut.from_view(view)


@router.get("/orders", response_model=OrdersResponse)
async def list_orders(
    user: CurrentUser,
    db: DbSession,
    status_: Annotated[PaperOrderStatus | None, Query(alias="status")] = None,
    cursor: Annotated[int | None, Query(ge=1)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> OrdersResponse:
    """Your orders, newest first. Pass next_cursor as cursor for the next page."""
    items, next_cursor = await service.list_orders(db, user, status=status_, before_id=cursor, limit=limit)
    return OrdersResponse(items=[OrderOut.from_view(o) for o in items], next_cursor=next_cursor)


@router.delete("/orders/{order_id}", response_model=OrderOut)
async def cancel_order(order_id: int, user: CurrentUser, db: DbSession) -> OrderOut:
    """Cancel a pending order; its reserved cash or shares are released."""
    return OrderOut.from_view(await service.cancel_order(db, user, order_id))


@router.post("/portfolio/reset", response_model=PortfolioOut)
async def reset_portfolio(
    data: ResetRequest, user: CurrentUser, db: DbSession, redis: RedisClient, client: Client, market: MarketData
) -> PortfolioOut:
    """Archive the portfolio and start again with the starting cash (3 times per 30 days)."""
    key = f"paper:reset:user:{user.id}"
    if await rate_limit.hit(redis, key, 60) > 5:  # double-clicks; the real limit is per 30 days
        raise AppError(429, "Too many requests", code="rate_limited")
    await service.reset_portfolio(db, user, ip=client.ip, user_agent=client.user_agent, channel="web")
    return PortfolioOut.from_view(await service.portfolio_view(db, user, service.cached_prices(market)))


@router.get("/leaderboard", response_model=LeaderboardOut)
async def get_leaderboard(user: CurrentUser, db: DbSession, redis: RedisClient, market: MarketData) -> LeaderboardOut:
    """Opt-in ranking by return since each player's current virtual portfolio started."""
    return LeaderboardOut.model_validate(await paper_leaderboard.leaderboard(db, redis, market, user))


@router.put("/leaderboard/profile", response_model=LeaderboardOut)
async def join_leaderboard(
    data: LeaderboardJoin, user: CurrentUser, db: DbSession, redis: RedisClient, market: MarketData
) -> LeaderboardOut:
    """Join (or rename) with a public nickname, or leave with null. Your email is never shown."""
    user = await paper_leaderboard.set_nickname(db, redis, user, data.nickname)
    return LeaderboardOut.model_validate(await paper_leaderboard.leaderboard(db, redis, market, user))
