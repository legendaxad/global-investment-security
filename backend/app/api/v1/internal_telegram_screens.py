"""Internal API for the bot's button screens (same prefix, secret and per-user limit as
app.api.v1.internal_telegram, which describes the security rules)."""

from fastapi import APIRouter, Depends, Request

from app.api.deps import DbSession, MarketData, RedisClient, Symbol, verify_bot_secret
from app.api.v1.internal_telegram import BotUser, _remember_prefs
from app.core.config import settings
from app.core.errors import AppError
from app.schemas.bot import (
    BotActivityOut,
    BotAskRequest,
    BotCalendarOut,
    BotConfigOut,
    BotHomeOut,
    BotMoversOut,
    BotSearchIn,
    BotSettingsOut,
    BotSettingsUpdate,
    BotStockOut,
)
from app.schemas.market import NewsResponse, SearchResponse
from app.services import admin_bot, assistant, bot_screens
from app.services.users import update_profile, update_reminders

router = APIRouter(
    prefix="/internal/telegram", tags=["internal"], dependencies=[Depends(verify_bot_secret)], include_in_schema=False
)
SEARCH_RESULTS = 6


@router.get("/config", response_model=BotConfigOut)
async def config() -> BotConfigOut:
    """The website's address, for the buttons shown before an account is linked."""
    return BotConfigOut(site_url=settings.SITE_URL.rstrip("/"))


@router.get("/home", response_model=BotHomeOut)
async def home(user: BotUser, db: DbSession, market: MarketData) -> BotHomeOut:
    return await bot_screens.home(db, market, user)


@router.post("/search", response_model=SearchResponse)
async def search(body: BotSearchIn, _: BotUser, market: MarketData) -> SearchResponse:
    """What someone typed in the chat: in the body, so it stays out of the access log."""
    return SearchResponse(query=body.query, results=await market.search(body.query, SEARCH_RESULTS))


@router.get("/stock/{symbol}", response_model=BotStockOut)
async def stock(symbol: Symbol, user: BotUser, db: DbSession, market: MarketData) -> BotStockOut:
    return await bot_screens.stock_card(db, market, user, symbol)


@router.get("/movers", response_model=BotMoversOut)
async def movers(_: BotUser, market: MarketData) -> BotMoversOut:
    return await bot_screens.movers(market)


@router.get("/news", response_model=NewsResponse)
async def market_news(_: BotUser, market: MarketData) -> NewsResponse:
    return NewsResponse.from_fetched(await market.get_market_news())


@router.get("/news/{symbol}", response_model=NewsResponse)
async def stock_news(symbol: Symbol, _: BotUser, market: MarketData) -> NewsResponse:
    return NewsResponse.from_fetched(await market.get_company_news(symbol), symbol)


@router.get("/calendar", response_model=BotCalendarOut)
async def calendar(user: BotUser, db: DbSession, market: MarketData) -> BotCalendarOut:
    return await bot_screens.calendar_events(db, market, user)


@router.get("/activity", response_model=BotActivityOut)
async def activity(user: BotUser, db: DbSession) -> BotActivityOut:
    return await bot_screens.activity(db, user)


@router.get("/settings", response_model=BotSettingsOut)
async def read_settings(user: BotUser) -> BotSettingsOut:
    return bot_screens.settings_view(user)


@router.patch("/settings", response_model=BotSettingsOut)
async def update_settings(data: BotSettingsUpdate, request: Request, user: BotUser, db: DbSession) -> BotSettingsOut:
    """Any subset of the user's own settings; the same services as the website's Settings page."""
    if data.language is not None or data.timezone is not None:
        user = await update_profile(db, user, display_name=None, language=data.language, timezone=data.timezone)
    if data.announcements is not None:
        user = await admin_bot.set_announcements(db, user, data.announcements, channel="telegram")
    user = await update_reminders(db, user, earnings=data.earnings_reminders, dividends=data.dividend_reminders)
    _remember_prefs(request, user)
    return bot_screens.settings_view(user)


@router.post("/assistant", response_model=assistant.ChatResult)
async def ask(data: BotAskRequest, user: BotUser, db: DbSession, redis: RedisClient, market: MarketData) -> assistant.ChatResult:
    """One question to the AI assistant: the website's rules, daily limit and deadline."""
    message = data.message.strip()
    if not message or len(message) > settings.AI_MAX_MESSAGE_CHARS:
        raise AppError(422, "Empty or too long question", code="assistant_bad_message")
    return await assistant.ask(db, redis, market, user, data.history, message)
