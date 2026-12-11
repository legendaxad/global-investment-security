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

import html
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


# --- instant event messages (v1.1.1) ---------------------------------------------------------
# Each type can be turned off in the settings (ADMIN_NOTIFY_*). Repeats are rate limited with
# alert_once, so a burst of the same event is one message. Everything shown is HTML-escaped.


def _mask_ip(ip: str | None) -> str:
    return html.escape(ip) if ip else "unknown"


async def new_signup(redis: Redis, *, display_name: str, email: str, language: str, invited: bool) -> None:
    """A new account was created."""
    if not settings.ADMIN_NOTIFY_SIGNUPS:
        return
    how = " (invite)" if invited else ""
    await alert_once(
        redis, f"signup:{email}",
        f"\U0001f464 <b>New sign-up</b>{how}\n{html.escape(display_name)} · {html.escape(email)} · {html.escape(language)}",
        cooldown=settings.ADMIN_SIGNUP_ALERT_COOLDOWN_SECONDS,
    )


async def admin_login(redis: Redis, *, channel: str, ip: str | None) -> None:
    """/admin was unlocked (website: admin password + code; Telegram: code or password)."""
    if not settings.ADMIN_NOTIFY_ADMIN_LOGINS:
        return
    where = "on the website" if channel == "web" else "in Telegram"
    source = f" from IP {_mask_ip(ip)}" if channel == "web" else ""
    await alert_once(
        redis, f"admin_login:{channel}:{ip or '-'}",
        f"\U0001f511 <b>Admin unlocked</b> {where}{source}.\nIf this wasn't you, lock it and change your passwords.",
        cooldown=600,
    )


async def failed_logins(redis: Redis, *, scope: str, subject: str, count: int, ip: str | None) -> None:
    """FAILED_LOGIN_ALERT_THRESHOLD or more failed logins for one account (scope=account) or IP."""
    if not settings.ADMIN_NOTIFY_FAILED_LOGINS:
        return
    minutes = settings.LOGIN_WINDOW_SECONDS // 60
    if scope == "account":
        text = (f"⚠️ <b>{count} failed logins</b> for {html.escape(subject)} in {minutes} min"
                f" (last from IP {_mask_ip(ip)}).")
    else:
        text = f"⚠️ <b>{count} failed logins</b> from IP {_mask_ip(subject)} in {minutes} min."
    await alert_once(redis, f"failed_logins:{scope}:{subject}", text, cooldown=settings.LOGIN_WINDOW_SECONDS)


async def signup_cap(redis: Redis, *, cap: int) -> bool:
    """The global sign-up cap was reached: new sign-ups get 429 until the hour is over."""
    if not settings.ADMIN_NOTIFY_SIGNUP_CAP:
        return False
    return await alert_once(
        redis, "signup_cap",
        f"\U0001f6a7 <b>Sign-up cap reached</b>: {cap} new accounts in the last hour. New sign-ups are paused "
        "until the hour is over. If this is a bot wave, consider REGISTRATION_MODE=invite.",
        cooldown=3600,
    )


async def password_reset_done(redis: Redis, *, email: str, self_service: bool, ip: str | None) -> None:
    """A password was reset with a link (v1.2.0). Always on: it can be an account takeover."""
    how = "via “Forgot password?” (link sent to their Telegram)" if self_service else "with an admin reset link"
    await alert_once(
        redis, f"password_reset:{email}",
        f"\U0001f510 <b>Password reset</b> for {html.escape(email)} {how}, from IP {_mask_ip(ip)}. "
        "All their sessions were ended.",
        cooldown=60,
    )
