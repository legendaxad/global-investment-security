"""Upcoming earnings for the stocks in the user's watchlists."""

from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.api.deps import CurrentUser, DbSession, MarketData, market_rate_limit
from app.services.earnings import UpcomingEarnings, upcoming_for_user
from app.services.market_data import DISCLAIMER

router = APIRouter(prefix="/earnings", tags=["earnings"], dependencies=[Depends(market_rate_limit)])


class UpcomingEarningsResponse(BaseModel):
    items: list[UpcomingEarnings]
    stale: bool
    as_of: datetime
    disclaimer: str = DISCLAIMER


@router.get("/upcoming", response_model=UpcomingEarningsResponse)
async def upcoming(user: CurrentUser, db: DbSession, service: MarketData) -> UpcomingEarningsResponse:
    """Watchlist stocks that report in the next 14 days, soonest first."""
    items, stale, as_of = await upcoming_for_user(db, service, user.id)
    return UpcomingEarningsResponse(items=items, stale=stale, as_of=as_of)
