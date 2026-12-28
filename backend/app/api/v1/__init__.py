"""Version 1 API router."""

from fastapi import APIRouter

from app.api.v1 import (
    access_requests,
    admin,
    alerts,
    assistant,
    auth,
    community,
    dividends,
    earnings,
    internal_telegram,
    internal_telegram_screens,
    market,
    notifications,
    paper,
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
api_router.include_router(earnings.router)
api_router.include_router(dividends.router)
api_router.include_router(alerts.router)
api_router.include_router(notifications.router)
api_router.include_router(paper.router)
api_router.include_router(assistant.router)
api_router.include_router(community.router)
api_router.include_router(telegram.router)
api_router.include_router(access_requests.router)
# Superadmin only; everyone else gets a plain 404 (app.api.admin_deps).
api_router.include_router(admin.router)
# Bot-only routes. Nginx must block /api/v1/internal/ from the internet (Week 5).
api_router.include_router(internal_telegram.router)
api_router.include_router(internal_telegram_screens.router)
