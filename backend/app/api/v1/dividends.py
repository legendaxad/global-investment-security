"""Dividend tracker: income from the (virtual) paper holdings, upcoming payouts, per-stock history.

Watching and analysis only. No real money: "income" is what the simulated positions would receive.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.api.deps import CurrentUser, DbSession, MarketData, Symbol, market_rate_limit
from app.services import dividends
from app.services.market_data import DISCLAIMER

router = APIRouter(prefix="/dividends", tags=["dividends"], dependencies=[Depends(market_rate_limit)])


class PortfolioDividendsResponse(dividends.PortfolioDividends):
    disclaimer: str = DISCLAIMER


class UpcomingDividendsResponse(dividends.UpcomingDividends):
    disclaimer: str = DISCLAIMER


class SymbolDividendsResponse(dividends.SymbolDividends):
    disclaimer: str = DISCLAIMER


# /portfolio and /upcoming are declared before /{symbol} so they are never read as symbols.
@router.get("/portfolio", response_model=PortfolioDividendsResponse)
async def portfolio(user: CurrentUser, db: DbSession, service: MarketData) -> PortfolioDividendsResponse:
    """For each paper holding: annual dividend income, yield on the current price and on cost,
    and the next ex-dividend and pay dates; plus totals. `pending` holdings have no data yet
    (the provider budget is small): ask again in a minute."""
    result = await dividends.portfolio_dividends(db, service, user)
    return PortfolioDividendsResponse(**result.model_dump())


@router.get("/upcoming", response_model=UpcomingDividendsResponse)
async def upcoming(
    user: CurrentUser,
    db: DbSession,
    service: MarketData,
    days: Annotated[int, Query(ge=1, le=dividends.UPCOMING_MAX_DAYS)] = 30,
) -> UpcomingDividendsResponse:
    """Declared ex-dividend and pay dates in the next `days` days for the stocks the user
    holds (paper) or watches, soonest first."""
    result = await dividends.upcoming_dividends(db, service, user, days)
    return UpcomingDividendsResponse(**result.model_dump())


@router.get("/{symbol}", response_model=SymbolDividendsResponse)
async def symbol_dividends(symbol: Symbol, service: MarketData) -> SymbolDividendsResponse:
    """Five years of dividends (newest first, declared ones included) and stats: annual
    dividend, frequency, yield, growth and payout ratio. A stock that pays none answers
    200 with `summary.pays_dividend: false`."""
    result = await dividends.symbol_dividends(service, symbol)
    return SymbolDividendsResponse(**result.model_dump())
