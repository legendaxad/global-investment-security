"""Self-service "Forgot password?" (v1.2.0). The reset link goes to the account's linked Telegram
chat only; nothing is emailed.

* The website's answer is always the same (202), whether or not the account exists, is linked or
  hit a limit, so the form can't be used to find accounts. Unknown emails are not stored.
* Limits: FORGOT_PASSWORD_PER_IP_PER_HOUR per IP (429, says nothing about the email) and
  FORGOT_PASSWORD_PER_EMAIL_PER_HOUR per email (silently not sent). Turnstile when configured.
* The link is a PasswordResetToken (SHA-256 hash stored) that works once, for
  FORGOT_PASSWORD_MINUTES; a new one cancels older unused links. Using it ends every session
  (app.services.password_reset.complete), is audited and the superadmin is told.
* The API never calls Telegram itself (and never in the request: no timing hint). The link waits
  in Redis, under a key that expires with the link, and the worker's send_admin_messages job
  sends it (within ~10 s). It is never written to the notifications table.
* The superadmin's own account is excluded: use the server CLI for it.
* The bot's /forgot (linked users) gets the link straight back in the chat (issue_for_bot).
"""

import hashlib
import html
import json
import logging
import secrets
import uuid
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

from redis.asyncio import Redis
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core import rate_limit
from app.core.config import settings
from app.core.errors import AppError
from app.models.base import utcnow
from app.models.user import AuditEvent, PasswordResetToken, User, UserRole
from app.services.audit import write_audit
from app.services.reset_tokens import hash_token, reset_link
from app.services.telegram_sender import SendResult, TelegramSender

if TYPE_CHECKING:
    from app.services.auth_service import ClientInfo

# The worker imports this module (deliver), so nothing here may import app.core.security
# (see app.services.reset_tokens); ClientInfo is only needed for type hints.

logger = logging.getLogger(__name__)

OUTBOX = "forgot:outbox"
ENTRY = "forgot:entry:"
OUTBOX_MAX = 200

MESSAGES: dict[str, dict[str, str]] = {
    "en": {
        "title": "Password reset",
        "body": "Open this link within {minutes} minutes to set a new password (it works once):",
        "footer": "Didn't ask for this? Ignore this message: your password stays the same. "
                  "Never share this link.",
    },
    "uz": {
        "title": "Parolni tiklash",
        "body": "Yangi parol o‘rnatish uchun bu havolani {minutes} daqiqa ichida oching (bir marta ishlaydi):",
        "footer": "Siz so‘ramaganmisiz? Bu xabarga e’tibor bermang: parolingiz o‘zgarmaydi. "
                  "Havolani hech kimga bermang.",
    },
    "ko": {
        "title": "비밀번호 재설정",
        "body": "{minutes}분 안에 이 링크를 열어 새 비밀번호를 설정하세요 (한 번만 사용 가능):",
        "footer": "요청하지 않으셨나요? 이 메시지를 무시하세요. 비밀번호는 바뀌지 않습니다. "
                  "이 링크를 다른 사람과 공유하지 마세요.",
    },
    "ru": {
        "title": "Сброс пароля",
        "body": "Откройте эту ссылку в течение {minutes} минут, чтобы задать новый пароль (работает один раз):",
        "footer": "Не запрашивали? Просто проигнорируйте сообщение: пароль останется прежним. "
                  "Никому не передавайте эту ссылку.",
    },
}


def message(link: str, language: str | None) -> str:
    """The Telegram HTML text in the user's language. The link is plain text (Telegram makes it
    clickable): a URL button would be refused for a non-public host such as localhost."""
    t = MESSAGES.get(language or "", MESSAGES["en"])
    text = (f"\U0001f511 <b>{html.escape(t['title'])}</b>\n"
            f"{html.escape(t['body'].format(minutes=settings.FORGOT_PASSWORD_MINUTES))}\n"
            f"{html.escape(link)}\n\n<i>{html.escape(t['footer'])}</i>")
    return text


def _email_key(email: str) -> str:
    # Hashed: the Redis key never holds the address itself.
    return "forgot:email:" + hashlib.sha256(email.encode()).hexdigest()[:32]


async def _issue(db: AsyncSession, user: User, now: datetime) -> str:
    """A new 15-minute single-use token for `user`; older unused links stop working."""
    await db.execute(
        update(PasswordResetToken)
        .where(PasswordResetToken.user_id == user.id, PasswordResetToken.used_at.is_(None),
               PasswordResetToken.expires_at > now)
        .values(expires_at=now)
    )
    token = secrets.token_urlsafe(32)
    db.add(PasswordResetToken(user_id=user.id, token_hash=hash_token(token),
                              expires_at=now + timedelta(minutes=settings.FORGOT_PASSWORD_MINUTES)))
    return token


def _eligible(user: User | None) -> str | None:
    """None if a link may be sent to this account, else the (audited) reason it is not."""
    if user is None:
        return "no_account"
    if not user.is_active or user.deleted_at is not None:
        return "inactive"
    if user.role == UserRole.superadmin:
        return "superadmin"
    if user.telegram_id is None:
        return "telegram_not_linked"
    return None


async def request_link(db: AsyncSession, redis: Redis, email: str, client: "ClientInfo") -> None:
    """POST /auth/forgot-password. Returns normally in every case except the per-IP limit (429)."""
    ip_key = f"forgot:ip:{client.ip or 'unknown'}"
    if await rate_limit.hit(redis, ip_key, 3600) > settings.FORGOT_PASSWORD_PER_IP_PER_HOUR:
        _, retry = await rate_limit.get_count(redis, ip_key)
        raise AppError(429, "Too many requests. Try again later.", {"Retry-After": str(max(retry, 1))},
                       code="rate_limited")
    email = email.strip().lower()
    over_email_limit = (
        await rate_limit.hit(redis, _email_key(email), 3600) > settings.FORGOT_PASSWORD_PER_EMAIL_PER_HOUR
    )
    user = await db.scalar(select(User).where(User.email == email))
    reason = "email_limit" if over_email_limit else _eligible(user)
    now = utcnow()
    token = await _issue(db, user, now) if reason is None and user is not None else None
    # Always one audit row (and one commit), so both paths take about as long. An unknown email
    # is recorded without the address.
    await write_audit(
        db, AuditEvent.forgot_password_requested, user_id=user.id if user is not None else None, ip=client.ip,
        user_agent=client.user_agent,
        details={"channel": "web", "sent": token is not None, **({"reason": reason} if reason else {})},
    )
    await db.commit()
    if token is not None and user is not None:
        await _queue(redis, user.id, reset_link(token))


async def issue_for_bot(db: AsyncSession, redis: Redis, user: User) -> tuple[str, int]:
    """The bot's /forgot: a link for the linked account itself, shown in its own chat.

    Returns (link, minutes). Same per-email limit as the website (429)."""
    if await rate_limit.hit(redis, _email_key(user.email.lower()), 3600) > settings.FORGOT_PASSWORD_PER_EMAIL_PER_HOUR:
        raise AppError(429, "Too many reset links. Try again later.", code="rate_limited")
    if user.role == UserRole.superadmin:
        raise AppError(400, "Use the server CLI for the superadmin's own account", code="cannot_reset_superadmin")
    token = await _issue(db, user, utcnow())
    await write_audit(db, AuditEvent.forgot_password_requested, user_id=user.id, ip=None, user_agent=None,
                      details={"channel": "telegram", "sent": True})
    await db.commit()
    return reset_link(token), settings.FORGOT_PASSWORD_MINUTES


async def _queue(redis: Redis, user_id: uuid.UUID, link: str) -> None:
    entry_id = uuid.uuid4().hex
    ttl = settings.FORGOT_PASSWORD_MINUTES * 60
    async with redis.pipeline(transaction=True) as pipe:
        pipe.set(ENTRY + entry_id, json.dumps({"user_id": str(user_id), "link": link}), ex=ttl)
        pipe.rpush(OUTBOX, entry_id)
        pipe.ltrim(OUTBOX, -OUTBOX_MAX, -1)
        await pipe.execute()


async def deliver(
    session_factory: async_sessionmaker[AsyncSession], redis: Redis, sender: TelegramSender | None, limit: int = 20
) -> int:
    """Worker: send queued links to each user's linked chat. Returns how many were sent."""
    if sender is None:
        return 0
    sent = 0
    for _ in range(limit):
        entry_id = await redis.lpop(OUTBOX)
        if entry_id is None:
            break
        key = ENTRY + entry_id
        ttl = await redis.ttl(key)
        raw = await redis.getdel(key)
        if raw is None:  # the link expired before it could be sent
            continue
        entry = json.loads(raw)
        async with session_factory() as db:
            user = await db.get(User, uuid.UUID(entry["user_id"]))
        if user is None or _eligible(user) is not None or user.telegram_id is None:
            continue  # unlinked or disabled since: drop it
        text = message(entry["link"], user.language.value if user.language else None)
        outcome = await sender.send_message(user.telegram_id, text)
        if outcome.result is SendResult.sent:
            sent += 1
            continue
        if outcome.result in (SendResult.rate_limited, SendResult.error) and ttl and ttl > 5:
            await redis.set(key, raw, ex=ttl)  # try again next run, while the link still works
            await redis.lpush(OUTBOX, entry_id)
        logger.warning("reset link not delivered: %s", outcome.result)
        break
    return sent
