"""Deliver queued alert notifications to Telegram (arq job send_telegram_notifications).

One run:
  1. pick up to NOTIFY_BATCH_SIZE queued telegram notifications whose user has a
     telegram_id, oldest first (ids only, no lock)
  2. per notification, in its own transaction: lock it (FOR UPDATE SKIP LOCKED, so two
     workers never send the same row), re-check it is still queued, send, record the result
  3. outcome:  sent -> status sent  |  429 -> pause all sending for retry_after, leave queued
               403 (bot blocked) -> failed + unlink  |  other -> attempts += 1 with backoff,
               failed after NOTIFY_MAX_ATTEMPTS
Before each batch, queued Telegram notifications older than NOTIFY_MAX_AGE_HOURS become
"expired" and are never sent. Notifications of users without a telegram_id are not
selected: they stay queued (until they expire) and never count as failures. Text is
rendered in the user's language at send time (app.services.alert_messages). Sending is capped globally at
TELEGRAM_MESSAGES_PER_SECOND by the shared Redis limiter.
"""

import html
import logging
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any

import httpx
from redis.asyncio import Redis
from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import settings
from app.core.provider_limiter import ProviderLimiter
from app.models.base import utcnow
from app.models.features import Notification, NotificationChannel, NotificationStatus
from app.models.user import AuditEvent, User
from app.providers.errors import ProviderRateLimited
from app.providers.http import get_http_client, redact
from app.services.alert_messages import announcement_parts, is_announcement, notification_text, pause_label, symbols_in
from app.services.dividend_messages import dividend_title, is_dividend, render_dividend
from app.services.earnings_messages import earnings_title, is_earnings, render_earnings
from app.services.paper_messages import is_paper, render_paper
from app.services.paper_messages import title as paper_title
from app.services.alert_messages import title as alert_title
from app.services.audit import write_audit

logger = logging.getLogger(__name__)

RUN_LOCK_KEY = "lock:send_telegram"
PAUSE_KEY = "telegram:paused"  # set while Telegram asked us to back off (429)
LIMITER_NAME = "telegram"
MAX_SYMBOL_BUTTONS = 3


class SendResult(StrEnum):
    sent = "sent"
    rate_limited = "rate_limited"
    blocked = "blocked"
    error = "error"


@dataclass
class SendOutcome:
    result: SendResult
    retry_after: int = 0
    reason: str = ""


class TelegramSender:
    """Minimal Bot API client: sendMessage only (with optional inline buttons). The token never reaches the logs."""

    def __init__(self, token: str, client: httpx.AsyncClient) -> None:
        self._token = token
        self._client = client

    async def send_message(self, chat_id: int, text: str, reply_markup: dict[str, Any] | None = None) -> SendOutcome:
        body: dict[str, Any] = {
            "chat_id": chat_id, "text": text, "parse_mode": "HTML", "link_preview_options": {"is_disabled": True},
        }
        if reply_markup is not None:
            body["reply_markup"] = reply_markup
        try:
            response = await self._client.post(f"/bot{self._token}/sendMessage", json=body)
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            return SendOutcome(SendResult.error, reason=type(exc).__name__)
        status = response.status_code
        if status == 200:
            return SendOutcome(SendResult.sent)
        try:
            body = response.json()
        except ValueError:
            body = {}
        if status == 429:
            retry_after = (body.get("parameters") or {}).get("retry_after") or 5
            return SendOutcome(SendResult.rate_limited, retry_after=int(retry_after))
        if status == 403:
            return SendOutcome(SendResult.blocked, reason="forbidden")
        # Telegram's description is about our request (e.g. "chat not found"); redact anyway.
        description = redact(str(body.get("description", "")), self._token)[:120]
        return SendOutcome(SendResult.error, reason=f"HTTP {status} {description}".strip())


def describe(notification: Notification, language: str | None) -> tuple[str, str, str]:
    """(icon, title, plain text) in `language`; not escaped.

    Rows with structured `data` are rendered in `language`; older rows give their stored text.
    """
    data = notification.data or {}
    if is_announcement(notification.data):
        title, body, _ = announcement_parts(data, language)
        return "\U0001f4e2", title, body
    for matches, renderer, title_for, icon in (
        (is_earnings, render_earnings, earnings_title, "\U0001f4c5"),
        (is_dividend, render_dividend, dividend_title, "\U0001f4b0"),
        (is_paper, render_paper, paper_title, "\U0001f9ea"),
    ):
        if matches(notification.data):
            try:
                body = renderer(data, language)
            except (KeyError, ValueError, TypeError):
                body = notification.message
            return icon, title_for(language), body
    return "\U0001f514", alert_title(language), notification_text(notification.message, notification.data, language)


def render(notification: Notification, language: str | None) -> str:
    """The Telegram HTML message in the user's language. Every dynamic part is escaped."""
    icon, title, body = describe(notification, language)
    text = f"{icon} <b>{html.escape(title)}</b>\n{html.escape(body, quote=False)}"
    if is_announcement(notification.data):
        footer = announcement_parts(notification.data or {}, language)[2]
        text += f"\n\n<i>{html.escape(footer, quote=False)}</i>"
    return text


def buttons(notification: Notification, language: str | None) -> dict[str, Any] | None:
    """Inline buttons under a message: open the stock(s) it is about, pause the alert.

    The callback data is what the bot's keyboards use (bot/app/keyboards.py: StockCb, AlertCb).
    A press is checked by the backend like any other, so old or forged buttons are harmless.
    """
    if is_announcement(notification.data):
        return None
    row = [{"text": f"\U0001f4c8 {symbol}", "callback_data": f"st:new:{symbol}"}
           for symbol in symbols_in(notification.data)[:MAX_SYMBOL_BUTTONS]]
    rows = [row] if row else []
    if notification.alert_id is not None:
        rows.append([{"text": pause_label(language), "callback_data": f"al:mute:{notification.alert_id}"}])
    return {"inline_keyboard": rows} if rows else None


@dataclass
class SendSummary:
    expired: int = 0
    picked: int = 0
    sent: int = 0
    retried: int = 0
    failed: int = 0
    blocked: int = 0
    skipped_locked: int = 0
    rate_limited: bool = False
    duration_ms: int = 0

    def __str__(self) -> str:
        return (
            f"send_telegram: expired={self.expired} picked={self.picked} sent={self.sent} retry={self.retried} "
            f"failed={self.failed} blocked={self.blocked} locked={self.skipped_locked}"
            f"{' rate_limited' if self.rate_limited else ''} in {self.duration_ms}ms"
        )


def _backoff(attempts: int) -> timedelta:
    return timedelta(seconds=settings.NOTIFY_RETRY_BASE_SECONDS * 2 ** (attempts - 1))


async def expire_old(session_factory: async_sessionmaker[AsyncSession], now: datetime) -> int:
    """Mark queued Telegram notifications older than NOTIFY_MAX_AGE_HOURS as expired.

    A day-old price alert is no longer useful, so it is never sent; it stays visible in
    GET /notifications with status "expired". Applies whether or not the user has linked
    Telegram, so nothing waits in the queue forever.
    """
    async with session_factory() as db, db.begin():
        result = await db.execute(
            update(Notification)
            .where(
                Notification.status == NotificationStatus.queued,
                Notification.channel == NotificationChannel.telegram,
                Notification.created_at < now - timedelta(hours=settings.NOTIFY_MAX_AGE_HOURS),
            )
            .values(status=NotificationStatus.expired, next_attempt_at=None)
            .execution_options(synchronize_session=False)
        )
    expired = result.rowcount or 0
    if expired:
        logger.info("send_telegram: expired %s notification(s) older than %sh", expired, settings.NOTIFY_MAX_AGE_HOURS)
    return expired


async def _pending_ids(session_factory: async_sessionmaker[AsyncSession], now: datetime) -> list[int]:
    async with session_factory() as db:
        rows = await db.scalars(
            select(Notification.id)
            .join(User, User.id == Notification.user_id)
            .where(
                Notification.status == NotificationStatus.queued,
                Notification.channel == NotificationChannel.telegram,
                User.telegram_id.is_not(None),
                or_(Notification.next_attempt_at.is_(None), Notification.next_attempt_at <= now),
            )
            .order_by(Notification.id)
            .limit(settings.NOTIFY_BATCH_SIZE)
        )
        return list(rows)


async def _deliver_one(
    session_factory: async_sessionmaker[AsyncSession],
    sender: TelegramSender,
    limiter: ProviderLimiter,
    notification_id: int,
    summary: SendSummary,
) -> SendOutcome | None:
    """Send one notification under a row lock and record the outcome."""
    async with session_factory() as db, db.begin():
        row = (
            await db.execute(
                select(Notification, User)
                .join(User, User.id == Notification.user_id)
                .where(Notification.id == notification_id, Notification.status == NotificationStatus.queued)
                .with_for_update(of=Notification, skip_locked=True)
            )
        ).first()
        if row is None:
            summary.skipped_locked += 1
            return None
        notification, user = row
        if user.telegram_id is None:  # unlinked since we listed it
            return None
        if is_announcement(notification.data) and not (user.announcements_enabled and user.is_active):
            notification.status = NotificationStatus.expired  # turned off (or disabled) since it was queued
            return None

        await limiter.acquire(LIMITER_NAME, max_wait=5)
        outcome = await sender.send_message(
            user.telegram_id, render(notification, user.language.value), buttons(notification, user.language.value)
        )
        now = utcnow()
        if outcome.result is SendResult.sent:
            notification.status = NotificationStatus.sent
            notification.sent_at = now
            notification.next_attempt_at = None
            summary.sent += 1
        elif outcome.result is SendResult.rate_limited:
            pass  # stays queued, attempts unchanged
        elif outcome.result is SendResult.blocked:
            notification.status = NotificationStatus.failed
            telegram_id, user.telegram_id = user.telegram_id, None
            await write_audit(
                db,
                AuditEvent.telegram_unlinked,
                user_id=user.id,
                details={"telegram_id": telegram_id, "reason": "bot_blocked"},
            )
            summary.blocked += 1
            logger.info("send_telegram: user %s blocked the bot; unlinked", user.id)
        else:
            notification.attempts += 1
            if notification.attempts >= settings.NOTIFY_MAX_ATTEMPTS:
                notification.status = NotificationStatus.failed
                summary.failed += 1
            else:
                notification.next_attempt_at = now + _backoff(notification.attempts)
                summary.retried += 1
            logger.warning(
                "send_telegram: notification %s attempt %s failed: %s",
                notification.id, notification.attempts, outcome.reason,
            )
        return outcome


async def send_telegram_notifications(
    session_factory: async_sessionmaker[AsyncSession],
    redis: Redis,
    sender: TelegramSender,
    *,
    now: datetime | None = None,
) -> SendSummary:
    """Deliver one batch. Stops early when Telegram answers 429."""
    started = time.monotonic()
    summary = SendSummary()
    limiter = ProviderLimiter(redis, {LIMITER_NAME: settings.TELEGRAM_MESSAGES_PER_SECOND}, window_seconds=1)
    now = now or utcnow()
    summary.expired = await expire_old(session_factory, now)
    ids = await _pending_ids(session_factory, now)
    summary.picked = len(ids)
    for notification_id in ids:
        try:
            outcome = await _deliver_one(session_factory, sender, limiter, notification_id, summary)
        except ProviderRateLimited:
            break  # our own limiter could not get a slot in time: continue next run
        except Exception:  # noqa: BLE001 - one bad row must not stop the batch
            logger.exception("send_telegram: notification %s failed unexpectedly", notification_id)
            continue
        if outcome is not None and outcome.result is SendResult.rate_limited:
            summary.rate_limited = True
            await redis.set(PAUSE_KEY, "1", ex=max(outcome.retry_after, 1))
            logger.warning("send_telegram: Telegram returned 429; pausing %ss", outcome.retry_after)
            break
    summary.duration_ms = int((time.monotonic() - started) * 1000)
    return summary


async def run_send_telegram(
    session_factory: async_sessionmaker[AsyncSession], redis: Redis, sender: TelegramSender | None
) -> SendSummary | str:
    """The job body: skip when not configured, paused after a 429, or already running."""
    if sender is None:
        expired = await expire_old(session_factory, utcnow())  # nothing waits forever
        return f"skipped: TELEGRAM_BOT_TOKEN not set (expired={expired})"
    if (pause := await redis.ttl(PAUSE_KEY)) > 0:
        return f"skipped: Telegram asked us to wait ({pause}s left)"
    token = uuid.uuid4().hex
    if not await redis.set(RUN_LOCK_KEY, token, nx=True, ex=300):
        return "skipped: previous run still in progress"
    try:
        summary = await send_telegram_notifications(session_factory, redis, sender)
        if summary.picked or summary.expired:
            logger.info("%s", summary)
        return summary
    finally:
        if await redis.get(RUN_LOCK_KEY) == token:
            await redis.delete(RUN_LOCK_KEY)


def build_sender() -> TelegramSender | None:
    """A sender from settings, or None when TELEGRAM_BOT_TOKEN is not set."""
    if settings.TELEGRAM_BOT_TOKEN is None:
        return None
    client = get_http_client("telegram", settings.TELEGRAM_API_BASE)
    return TelegramSender(settings.TELEGRAM_BOT_TOKEN.get_secret_value(), client)
