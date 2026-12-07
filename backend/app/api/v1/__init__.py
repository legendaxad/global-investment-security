"""Version 1 API router."""

from fastapi import APIRouter

from app.api.v1 import auth, market, users

api_router = APIRouter()
api_router.include_router(auth.router)
api_router.include_router(users.router)
api_router.include_router(market.stocks_router)
api_router.include_router(market.market_router)
