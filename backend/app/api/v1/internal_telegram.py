"""Internal API for the Telegram bot (prefix /internal/telegram).

SECURITY: these routes trust the X-Bot-Secret header, not user tokens. They are meant for
the bot container on the Docker network only. In production (Week 5) Nginx MUST block
/api/v1/internal/ from the internet (e.g. `location /api/v1/internal/ { return 404; }`).

Every user-scoped route identifies the user by the X-Telegram-Id header and is rate limited
per telegram_id. Validation and limits are the same services the web app uses: nothing
the bot sends is trusted.
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query, Request, Response, status

from app.api.deps import DbSession, MarketData, RedisClient, Symbol, verify_bot_secret
from app.models.user import User
from app.schemas.features import AlertCreate, AlertOut, AlertsResponse, AlertUpdate, WatchlistDetail, WatchlistItemCreate
from app.schemas.market import OverviewResponse, QuoteResponse
from app.schemas.telegram import (
    LanguageUpdate,
    LinkedUserOut,
    TelegramLinkRequest,
    TelegramUnlinkRequest,
)
from app.services import alerts as alerts_service
from app.services import telegram_link
from app.services import watchlists as watchlists_service
from app.services.users import set_language

router = APIRouter(
    prefix="/internal/telegram",
    tags=["internal"],
    dependencies=[Depends(verify_bot_secret)],  # runs before every other dependency
    include_in_schema=False,
)


def _remember_prefs(request: Request, user: User) -> None:
    """Lets the middleware send X-User-Language / X-User-Timezone, also on error responses."""
    request.state.bot_user_prefs = (user.language.value, user.timezone)


async def bot_user(
    request: Request,
    db: DbSession,
    redis: RedisClient,
    telegram_id: Annotated[int, Header(alias="X-Telegram-Id", gt=0, lt=2**63)],
) -> User:
    """Rate limit per telegram_id, then resolve the linked user (401 "not linked")."""
    await telegram_link.check_bot_rate_limit(redis, telegram_id)
    user = await telegram_link.get_linked_user(db, telegram_id)
    _remember_prefs(request, user)
    return user


BotUser = Annotated[User, Depends(bot_user)]


def _linked(user: User) -> LinkedUserOut:
    return LinkedUserOut(display_name=user.display_name, language=user.language, timezone=user.timezone)


# --- linking ---------------------------------------------------------------------------


@router.post("/link", response_model=LinkedUserOut)
async def link(data: TelegramLinkRequest, request: Request, db: DbSession, redis: RedisClient) -> LinkedUserOut:
    """Link with a code from /auth/telegram/link-code."""
    await telegram_link.check_bot_rate_limit(redis, data.telegram_id)
    user = await telegram_link.link(db, redis, data.code, data.telegram_id, data.telegram_username)
    _remember_prefs(request, user)
    return _linked(user)


@router.post("/unlink", status_code=status.HTTP_204_NO_CONTENT)
async def unlink(data: TelegramUnlinkRequest, db: DbSession, redis: RedisClient) -> Response:
    """Unlink from the bot (/unlink). 401 if this telegram_id is not linked."""
    await telegram_link.check_bot_rate_limit(redis, data.telegram_id)
    user = await telegram_link.get_linked_user(db, data.telegram_id)
    await telegram_link.unlink(db, user, reason="bot")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/me", response_model=LinkedUserOut)
async def me(user: BotUser) -> LinkedUserOut:
    return _linked(user)


@router.put("/language", response_model=LinkedUserOut)
async def update_language(data: LanguageUpdate, request: Request, user: BotUser, db: DbSession) -> LinkedUserOut:
    user = await set_language(db, user, data.language)
    _remember_prefs(request, user)
    return _linked(user)


# --- market data -----------------------------------------------------------------------


@router.get("/quote/{symbol}", response_model=QuoteResponse)
async def quote(symbol: Symbol, _: BotUser, market: MarketData) -> QuoteResponse:
    return QuoteResponse.from_fetched(await market.get_quote(symbol))


@router.get("/market", response_model=OverviewResponse)
async def market_overview(_: BotUser, market: MarketData) -> OverviewResponse:
    return OverviewResponse.from_fetched(await market.get_overview())


# --- default watchlist -----------------------------------------------------------------


@router.get("/watchlist", response_model=WatchlistDetail)
async def watchlist(user: BotUser, db: DbSession, market: MarketData) -> WatchlistDetail:
    default = await watchlists_service.get_default(db, user)
    return WatchlistDetail.build(*await watchlists_service.get_entries(db, user, default.id, market))


@router.post("/watchlist/items", status_code=status.HTTP_201_CREATED)
async def add_to_watchlist(data: WatchlistItemCreate, user: BotUser, db: DbSession) -> dict[str, str]:
    default = await watchlists_service.get_default(db, user)
    stock = await watchlists_service.add_item(db, user, default.id, data.symbol)
    return {"symbol": stock.symbol, "name": stock.name}


@router.delete("/watchlist/items/{symbol}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_from_watchlist(symbol: Symbol, user: BotUser, db: DbSession) -> Response:
    default = await watchlists_service.get_default(db, user)
    await watchlists_service.remove_item(db, user, default.id, symbol)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- alerts ----------------------------------------------------------------------------


@router.get("/alerts", response_model=AlertsResponse)
async def list_alerts(
    user: BotUser, db: DbSession, market: MarketData, active: Annotated[bool | None, Query()] = None
) -> AlertsResponse:
    views = await alerts_service.list_alerts(db, user, market, active)
    return AlertsResponse(items=[AlertOut.from_view(v) for v in views])


@router.post("/alerts", response_model=AlertOut, status_code=status.HTTP_201_CREATED)
async def create_alert(data: AlertCreate, user: BotUser, db: DbSession) -> AlertOut:
    view = await alerts_service.create_alert(
        db,
        user,
        symbol=data.symbol,
        condition=data.condition,
        threshold=data.threshold,
        channel=data.channel,
        cooldown_minutes=data.cooldown_minutes,
    )
    return AlertOut.from_view(view)


@router.patch("/alerts/{alert_id}", response_model=AlertOut)
async def update_alert(alert_id: uuid.UUID, data: AlertUpdate, user: BotUser, db: DbSession) -> AlertOut:
    view = await alerts_service.update_alert(
        db, user, alert_id, threshold=data.threshold, cooldown_minutes=data.cooldown_minutes, is_active=data.is_active
    )
    return AlertOut.from_view(view)


@router.delete("/alerts/{alert_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_alert(alert_id: uuid.UUID, user: BotUser, db: DbSession) -> Response:
    await alerts_service.delete_alert(db, user, alert_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
