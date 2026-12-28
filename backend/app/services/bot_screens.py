"""Data for the Telegram bot's screens: home, stock card, movers, calendar, activity, settings.

Each function answers one screen with one call, so a button press costs one request. Everything
comes from the same services, caches and limits as the website; optional parts (a chart, key
metrics) are left out when their provider fails, never made up.
"""

import asyncio
import logging
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.base import as_utc, utcnow
from app.models.features import Alert, Notification, WatchlistItem
from app.models.market import Stock
from app.models.paper import PaperOrder, PaperOrderStatus, PaperPortfolio, PaperPortfolioStatus, PaperPosition
from app.models.user import User
from app.providers.errors import ProviderError, SymbolNotFound
from app.schemas.bot import (
    ActivityItem,
    BotActivityOut,
    BotCalendarOut,
    BotFeatures,
    BotHomeOut,
    BotMoversOut,
    BotSettingsOut,
    BotStockOut,
    CalendarItem,
    MoverOut,
)
from app.schemas.market import QuoteResponse
from app.schemas.paper import MarketStatus
from app.services import dividends, earnings, notifications, telegram_sender, watchlists
from app.services.market_calendar import calendar
from app.services.market_data import MarketDataService

logger = logging.getLogger(__name__)

CANDLE_RANGE = "3M"
CHART_POINTS = 30  # closes in the card's small chart
CHART_TIMEOUT_SECONDS = 6.0  # the chart is a nicety: the card doesn't wait longer for it
CALENDAR_DAYS = 30
CALENDAR_ITEMS = 12
ACTIVITY_ITEMS = 8


def features(user: User) -> BotFeatures:
    return BotFeatures(assistant=settings.assistant_enabled, paper_trading=settings.paper_enabled_for(user.role.value))


async def _count(db: AsyncSession, model: Any, *conditions: Any) -> int:
    return await db.scalar(select(func.count()).select_from(model).where(*conditions)) or 0


async def _optional(name: str, call: Any) -> Any:
    """The result of a provider call, or None if the provider can't answer right now."""
    try:
        return await call
    except (ProviderError, SymbolNotFound) as exc:
        logger.info("bot screen: %s unavailable: %s", name, type(exc).__name__)
        return None


async def home(db: AsyncSession, market: MarketDataService, user: User) -> BotHomeOut:
    default = await watchlists.get_default(db, user)  # the list /watchlist shows
    watching = await _count(db, WatchlistItem, WatchlistItem.watchlist_id == default.id)
    active = await _count(db, Alert, Alert.user_id == user.id, Alert.is_active.is_(True))
    overview = await _optional("overview", market.get_overview())
    return BotHomeOut(
        display_name=user.display_name,
        market=MarketStatus.model_validate(calendar().status(utcnow())),
        overview=overview.value if overview else [],
        stale=bool(overview and overview.stale),
        as_of=overview.as_of if overview else None,
        watchlist_count=watching,
        active_alerts=active,
        features=features(user),
    )


async def _closes(market: MarketDataService, symbol: str) -> list[float]:
    """Recent daily closes, oldest first; empty when they can't be had quickly."""
    try:
        async with asyncio.timeout(CHART_TIMEOUT_SECONDS):
            series = await market.get_candles(symbol, CANDLE_RANGE)
    except (ProviderError, SymbolNotFound, TimeoutError) as exc:
        logger.info("bot screen: chart unavailable: %s", type(exc).__name__)
        return []
    return [c.close for c in series.value.candles][-CHART_POINTS:]


async def stock_card(db: AsyncSession, market: MarketDataService, user: User, symbol: str) -> BotStockOut:
    """Everything on a stock card. The quote is required; the rest is best effort."""
    row = (await db.execute(select(Stock.id, Stock.name).where(Stock.symbol == symbol, Stock.is_active.is_(True)))).first()
    enabled = features(user)  # read now: a failed candle fetch rolls back, which expires `user`
    in_watchlist = False
    alerts = held = 0
    if row is not None:
        default = await watchlists.get_default(db, user)
        in_watchlist = bool(await _count(db, WatchlistItem, WatchlistItem.watchlist_id == default.id,
                                         WatchlistItem.stock_id == row.id))
        alerts = await _count(db, Alert, Alert.user_id == user.id, Alert.stock_id == row.id, Alert.is_active.is_(True))
        held = await db.scalar(
            select(PaperPosition.qty).join(PaperPortfolio, PaperPortfolio.id == PaperPosition.portfolio_id)
            .where(PaperPortfolio.user_id == user.id, PaperPortfolio.status == PaperPortfolioStatus.active,
                   PaperPosition.stock_id == row.id)
        ) or 0

    quote = await market.get_quote(symbol)
    detail = await _optional("profile", market.get_stock_detail(symbol))
    profile = detail[0].value if detail else None
    metrics = detail[1].value if detail and detail[1] else None
    # Last: it is the only slow part, and a timeout may cancel it.
    closes = await _closes(market, symbol)
    return BotStockOut(
        quote=QuoteResponse.from_fetched(quote),
        name=(row.name if row is not None else None) or (profile.name if profile else symbol),
        exchange=profile.exchange if profile else None,
        industry=profile.industry if profile else None,
        market_cap=profile.market_cap if profile else None,
        pe=metrics.pe if metrics else None,
        dividend_yield=metrics.dividend_yield if metrics else None,
        week52_high=metrics.week52_high if metrics else None,
        week52_low=metrics.week52_low if metrics else None,
        closes=closes,
        in_watchlist=in_watchlist,
        active_alerts=alerts,
        held_qty=held,
        features=enabled,
    )


async def movers(market: MarketDataService) -> BotMoversOut:
    """Today's biggest moves among the heatmap's ~30 large US stocks."""
    result = await market.get_heatmap()

    def out(items: list[Any]) -> list[MoverOut]:
        return [MoverOut(symbol=i.symbol, name=i.name, price=i.quote.price, change_pct=i.quote.change_pct) for i in items]

    return BotMoversOut(gainers=out(result.value.gainers), losers=out(result.value.losers), universe=len(result.value.items),
                        stale=result.stale, as_of=result.as_of)


async def calendar_events(db: AsyncSession, market: MarketDataService, user: User) -> BotCalendarOut:
    """Earnings (next two weeks) and dividend dates (next 30 days) of watched and held stocks."""
    items: list[CalendarItem] = []
    earnings_result = await _optional("earnings", earnings.upcoming_for_user(db, market, user.id))
    for e in earnings_result[0] if earnings_result else []:
        items.append(CalendarItem(kind="earnings", date=e.date, symbol=e.symbol, name=e.name or e.symbol, hour=e.hour,
                                  eps_estimate=e.eps_estimate))
    dividend_result = await _optional("dividends", dividends.upcoming_dividends(db, market, user, CALENDAR_DAYS))
    today = utcnow().date()
    for d in dividend_result.items if dividend_result else []:
        kind = "ex_dividend" if d.ex_date >= today else "dividend_pay"
        items.append(CalendarItem(kind=kind, date=d.date, symbol=d.symbol, name=d.name, amount=d.amount,
                                  currency=d.currency))
    items.sort(key=lambda i: (i.date, i.symbol))
    return BotCalendarOut(
        items=items[:CALENDAR_ITEMS], more=max(len(items) - CALENDAR_ITEMS, 0), days=CALENDAR_DAYS,
        incomplete=earnings_result is None or dividend_result is None or dividend_result.pending > 0,
    )


async def activity(db: AsyncSession, user: User) -> BotActivityOut:
    """The user's latest messages and a few totals. Only ever this user's own rows."""
    rows, _ = await notifications.list_notifications(db, user, ACTIVITY_ITEMS, None)
    orders = (PaperOrder.portfolio_id.in_(select(PaperPortfolio.id).where(PaperPortfolio.user_id == user.id)),)
    items = []
    for row in rows:
        icon, title, body = telegram_sender.describe(row, user.language.value)
        items.append(ActivityItem(icon=icon, title=title, text=body, status=row.status.value,
                                  created_at=as_utc(row.created_at)))
    return BotActivityOut(
        items=items,
        alerts_active=await _count(db, Alert, Alert.user_id == user.id, Alert.is_active.is_(True)),
        alerts_paused=await _count(db, Alert, Alert.user_id == user.id, Alert.is_active.is_(False)),
        messages_total=await _count(db, Notification, Notification.user_id == user.id),
        orders_filled=await _count(db, PaperOrder, *orders, PaperOrder.status == PaperOrderStatus.filled),
        orders_pending=await _count(db, PaperOrder, *orders, PaperOrder.status == PaperOrderStatus.pending),
        features=features(user),
    )


def settings_view(user: User) -> BotSettingsOut:
    return BotSettingsOut(
        display_name=user.display_name, language=user.language, timezone=user.timezone,
        announcements=user.announcements_enabled, earnings_reminders=user.earnings_reminders,
        dividend_reminders=user.dividend_reminders,
    )
