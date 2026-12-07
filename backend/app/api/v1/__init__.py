"""Version 1 API router."""

from fastapi import APIRouter

from app.api.v1 import (
    alerts,
    auth,
    internal_telegram,
    market,
    notifications,
    telegram,
    two_factor,
    users,
    watchlists,
)

api_router = APIRouter()
api_router.include_router(auth.router)
api_router.include_router(two_factor.router)
api_router.include_router(users.router)
api_router.include_router(market.stocks_router)
api_router.include_router(market.market_router)
api_router.include_router(watchlists.router)
api_router.include_router(alerts.router)
api_router.include_router(notifications.router)
api_router.include_router(telegram.router)
# Bot-only routes. Nginx must block /api/v1/internal/ from the internet (Week 5).
api_router.include_router(internal_telegram.router)
