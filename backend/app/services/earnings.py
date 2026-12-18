"""Earnings calendar for a user's watchlists, and the evening-before Telegram reminder.

Both read one shared, cached market-wide calendar (MarketDataService.get_earnings_calendar),
so the number of provider calls does not grow with the number of users.
"""

import logging
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from pydantic import BaseModel
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.base import utcnow
from app.models.features import Notification, NotificationChannel, NotificationStatus, Watchlist, WatchlistItem
from app.models.market import Stock
from app.models.user import User
from app.providers.base import EarningsEvent
from app.services.earnings_messages import render_earnings
from app.services.market_calendar import Calendar, calendar
from app.services.market_data import MarketDataService

logger = logging.getLogger(__name__)

REMINDER_LOCAL_HOUR = 17  # 5 PM New York time: after the close, the evening before
REMINDED_TTL = 4 * 86400


class UpcomingEarnings(EarningsEvent):
    """An earnings event plus the company name from our stocks table."""

    name: str | None = None


async def watch_symbols(db: AsyncSession, user_id: uuid.UUID) -> dict[str, str]:
    """{symbol: name} for every stock in the user's watchlists."""
    rows = await db.execute(
        select(Stock.symbol, Stock.name)
        .join(WatchlistItem, WatchlistItem.stock_id == Stock.id)
        .join(Watchlist, Watchlist.id == WatchlistItem.watchlist_id)
        .where(Watchlist.user_id == user_id)
        .distinct()
    )
    return {symbol: name for symbol, name in rows.all()}


async def upcoming_for_user(db: AsyncSession, service: MarketDataService, user_id: uuid.UUID) -> tuple[list[UpcomingEarnings], bool, datetime]:
    """The user's watchlist stocks that report in the next two weeks, soonest first.
    Returns (events, stale, as_of). Without watchlist stocks no provider call is made."""
    symbols = await watch_symbols(db, user_id)
    if not symbols:
        return [], False, utcnow()
    cal = await service.get_earnings_calendar()
    events = [UpcomingEarnings(**e.model_dump(), name=symbols[e.symbol]) for e in cal.value if e.symbol in symbols]
    return events, cal.stale, cal.as_of


def next_trading_day(cal: Calendar, day: date) -> date:
    nxt = day + timedelta(days=1)
    for _ in range(10):
        if cal.is_trading_day(nxt):
            return nxt
        nxt += timedelta(days=1)
    return nxt


@dataclass
class ReminderSummary:
    due: bool = False
    target: date | None = None
    events: int = 0
    queued: int = 0
    skipped: int = 0
    symbols: set[str] = field(default_factory=set)

    def __str__(self) -> str:
        if not self.due:
            return "earnings reminders: not due"
        return f"earnings reminders for {self.target}: events={self.events} queued={self.queued} already_sent={self.skipped}"


async def queue_reminders(db: AsyncSession, redis: Redis, service: MarketDataService, now: datetime | None = None,
                          cal: Calendar | None = None) -> ReminderSummary:
    """Hourly job: at 5 PM New York time on a trading day, queue one Telegram message per
    user listing their watchlist stocks that report on the next trading day.

    Only users with Telegram linked, the setting on and an active account. A Redis key per
    user and date makes it at most one message, however often the job runs.
    """
    now = now or utcnow()
    cal = cal or calendar()
    local = now.astimezone(cal.tz)
    summary = ReminderSummary()
    if local.hour != REMINDER_LOCAL_HOUR or not cal.is_trading_day(local.date()):
        return summary
    summary.due = True
    target = summary.target = next_trading_day(cal, local.date())

    events = [e for e in (await service.get_earnings_calendar()).value if e.date == target]
    summary.events = len(events)
    if not events:
        return summary
    by_symbol = {e.symbol: e for e in events}

    rows = await db.execute(
        select(User.id, User.language, Stock.symbol)
        .join(Watchlist, Watchlist.user_id == User.id)
        .join(WatchlistItem, WatchlistItem.watchlist_id == Watchlist.id)
        .join(Stock, Stock.id == WatchlistItem.stock_id)
        .where(
            Stock.symbol.in_(list(by_symbol)),
            User.telegram_id.is_not(None),
            User.earnings_reminders.is_(True),
            User.is_active.is_(True),
        )
        .distinct()
    )
    per_user: dict[uuid.UUID, set[str]] = defaultdict(set)
    for user_id, _language, symbol in rows.all():
        per_user[user_id].add(symbol)

    for user_id, symbols in per_user.items():
        key = f"earnings:reminded:{user_id}:{target.isoformat()}"
        if not await redis.set(key, "1", nx=True, ex=REMINDED_TTL):
            summary.skipped += 1
            continue
        data = {
            "type": "earnings",
            "v": 1,
            "date": target.isoformat(),
            "items": [{"symbol": s, "hour": by_symbol[s].hour} for s in sorted(symbols)],
        }
        db.add(Notification(user_id=user_id, channel=NotificationChannel.telegram, message=render_earnings(data, "en"),
                            data=data, status=NotificationStatus.queued))
        summary.queued += 1
        summary.symbols |= symbols
    await db.commit()
    return summary
