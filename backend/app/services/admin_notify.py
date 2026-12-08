"""Telegram messages to the superadmin: new access requests, lockouts and monitoring alerts.

The API process never calls Telegram itself: it puts the message in a small Redis list (the
outbox) and the worker delivers it every NOTIFY_INTERVAL_SECONDS (job send_admin_messages),
to the superadmin's linked Telegram chat. No linked chat = messages wait (at most OUTBOX_MAX,
oldest dropped) and are delivered once Telegram is linked.

Alerts go through `alert_once`: at most one message per issue per ADMIN_ALERT_COOLDOWN_SECONDS.
Message text is English and HTML-escaped by the callers; it never contains secrets, codes or
passwords (an invite link is only ever sent as a reply to the superadmin's own command).

Email is not sent anywhere yet (no SMTP). A future email sender would be another delivery
function reading the same outbox entries.
"""

import json
import logging
from typing import Any

from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import settings
from app.models.user import User, UserRole
from app.services.telegram_sender import SendResult, TelegramSender

logger = logging.getLogger(__name__)

OUTBOX = "admin:outbox"
OUTBOX_MAX = 50
ALERTED = "admin:alerted:"

Buttons = list[list[dict[str, str]]]


async def queue(redis: Redis, text: str, buttons: Buttons | None = None) -> None:
    """Add a message for the superadmin to the outbox."""
    entry: dict[str, Any] = {"text": text}
    if buttons:
        entry["reply_markup"] = {"inline_keyboard": buttons}
    async with redis.pipeline(transaction=True) as pipe:
        pipe.rpush(OUTBOX, json.dumps(entry))
        pipe.ltrim(OUTBOX, -OUTBOX_MAX, -1)
        await pipe.execute()


async def alert_once(redis: Redis, issue: str, text: str, cooldown: int | None = None) -> bool:
    """Queue an alert unless the same issue was alerted within the cooldown. True if queued."""
    ttl = cooldown if cooldown is not None else settings.ADMIN_ALERT_COOLDOWN_SECONDS
    if not await redis.set(ALERTED + issue, "1", nx=True, ex=ttl):
        return False
    await queue(redis, text)
    return True


async def superadmin_chat(db: AsyncSession) -> int | None:
    """The superadmin's Telegram chat id (their telegram_id), if linked and active."""
    user = await db.scalar(select(User).where(User.role == UserRole.superadmin))
    if user is None or not user.is_active or user.deleted_at is not None:
        return None
    return user.telegram_id


async def deliver(
    session_factory: async_sessionmaker[AsyncSession], redis: Redis, sender: TelegramSender | None, limit: int = 10
) -> int:
    """Send up to `limit` queued messages to the superadmin. Returns how many were sent."""
    if sender is None or not await redis.llen(OUTBOX):
        return 0
    async with session_factory() as db:
        chat_id = await superadmin_chat(db)
    if chat_id is None:
        return 0
    sent = 0
    for _ in range(limit):
        raw = await redis.lpop(OUTBOX)
        if raw is None:
            break
        entry = json.loads(raw)
        outcome = await sender.send_message(chat_id, entry["text"], reply_markup=entry.get("reply_markup"))
        if outcome.result == SendResult.sent:
            sent += 1
            continue
        if outcome.result in (SendResult.rate_limited, SendResult.error):
            await redis.lpush(OUTBOX, raw)  # keep it for the next run
        logger.warning("admin message not delivered: %s %s", outcome.result, outcome.reason)
        break
    return sent
