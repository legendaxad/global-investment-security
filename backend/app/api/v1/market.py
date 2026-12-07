"""Market data routes (read-only). Thin: everything goes through MarketDataService."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query

from app.api.deps import MarketData, Symbol, market_rate_limit
from app.schemas.market import (
    CandlesResponse,
    OverviewResponse,
    QuoteResponse,
    SearchResponse,
    StockDetailResponse,
)

stocks_router = APIRouter(prefix="/stocks", tags=["stocks"], dependencies=[Depends(market_rate_limit)])
market_router = APIRouter(prefix="/market", tags=["market"], dependencies=[Depends(market_rate_limit)])


@stocks_router.get("/search", response_model=SearchResponse)
async def search_stocks(
    service: MarketData,
    q: Annotated[str, Query(min_length=1, max_length=50)],
    limit: Annotated[int, Query(ge=1, le=50)] = 10,
) -> SearchResponse:
    """Search US stocks by symbol or company name."""
    results = await service.search(q, limit)
    return SearchResponse(query=q, results=results)


@stocks_router.get("/{symbol}", response_model=StockDetailResponse)
async def stock_detail(symbol: Symbol, service: MarketData) -> StockDetailResponse:
    """Company profile and key metrics."""
    profile, metrics = await service.get_stock_detail(symbol)
    parts = [profile] + ([metrics] if metrics else [])
    return StockDetailResponse(
        symbol=symbol,
        profile=profile.value,
        metrics=metrics.value if metrics else None,
        cached=all(p.cached for p in parts),
        stale=any(p.stale for p in parts),
        as_of=min(p.as_of for p in parts),
    )


@stocks_router.get("/{symbol}/quote", response_model=QuoteResponse)
async def stock_quote(symbol: Symbol, service: MarketData) -> QuoteResponse:
    """Latest (delayed) quote."""
    quote = await service.get_quote(symbol)
    return QuoteResponse(
        **quote.value.model_dump(), cached=quote.cached, stale=quote.stale, as_of=quote.as_of
    )


@stocks_router.get("/{symbol}/candles", response_model=CandlesResponse)
async def stock_candles(
    symbol: Symbol,
    service: MarketData,
    range_: Annotated[Literal["1M", "3M", "6M", "1Y", "2Y"], Query(alias="range")] = "1Y",
    interval: Literal["1d"] = "1d",
) -> CandlesResponse:
    """Daily candles, oldest first."""
    result = await service.get_candles(symbol, range_)
    return CandlesResponse(
        symbol=symbol,
        range=range_,
        interval=interval,
        candles=result.value.candles,
        cached=result.cached,
        stale=result.stale,
        as_of=result.as_of,
    )


@market_router.get("/overview", response_model=OverviewResponse)
async def market_overview(service: MarketData) -> OverviewResponse:
    """SPY, QQQ and DIA as proxies for the main US indexes."""
    result = await service.get_overview()
    return OverviewResponse(
        items=result.value, cached=result.cached, stale=result.stale, as_of=result.as_of
    )
