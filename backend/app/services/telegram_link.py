"""Linking a Telegram account to a user, and the bot's per-telegram_id limits.

Flow: the logged-in user asks for a link code (web / app) -> opens the t.me deep link ->
the bot sends the code with the user's telegram_id to /internal/telegram/link.

Codes are 8 characters from an alphabet without 0/O/1/I, live in Redis for
LINK_CODE_TTL_SECONDS and work once (GETDEL). Nothing about the code is stored in the DB.
"""

import logging
import re
import secrets
import uuid
from dataclasses import dataclass

from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import rate_limit
from app.core.config import settings
from app.core.errors import AppError
from app.models.user import AuditEvent, User
from app.services.audit import write_audit

logger = logging.getLogger(__name__)

CODE_ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"  # no 0, O, 1, I
CODE_LENGTH = 8
CODE_RE = re.compile(rf"^[{CODE_ALPHABET}]{{{CODE_LENGTH}}}$")
CODE_KEY = "tg:link_code:"
NOT_LINKED = "Telegram account is not linked"
INVALID_CODE = "Invalid or expired link code"


@dataclass(frozen=True)
class LinkCode:
    code: str
    expires_in: int
    deep_link: str | None


def generate_code() -> str:
    """A random 8-character code (32^8, about 10^12 possibilities)."""
    return "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))


def normalize_code(raw: str) -> str | None:
    """Upper-case and strip a code; None if it can't be one of ours."""
    code = raw.strip().upper().replace("-", "").replace(" ", "")
    return code if CODE_RE.fullmatch(code) else None


def _too_many(detail: str, retry_after: int, code: str = "rate_limited") -> AppError:
    return AppError(429, detail, headers={"Retry-After": str(max(retry_after, 1))}, code=code)


async def create_link_code(redis: Redis, user: User) -> LinkCode:
    """Issue a single-use code (max LINK_CODES_PER_HOUR per user)."""
    key = f"tg:link_codes:user:{user.id}"
    if await rate_limit.hit(redis, key, 3600) > settings.LINK_CODES_PER_HOUR:
        _, retry_after = await rate_limit.get_count(redis, key)
        raise _too_many("Too many link codes. Try again later.", retry_after)
    code = generate_code()
    await redis.set(CODE_KEY + code, str(user.id), ex=settings.LINK_CODE_TTL_SECONDS)
    username = settings.TELEGRAM_BOT_USERNAME.lstrip("@")
    deep_link = f"https://t.me/{username}?start={code}" if username else None
    return LinkCode(code=code, expires_in=settings.LINK_CODE_TTL_SECONDS, deep_link=deep_link)


async def check_bot_rate_limit(redis: Redis, telegram_id: int) -> None:
    """At most BOT_REQUESTS_PER_MINUTE internal requests per telegram_id (fixed window)."""
    key = f"tg:requests:{telegram_id}"
    if await rate_limit.hit(redis, key, 60) > settings.BOT_REQUESTS_PER_MINUTE:
        _, retry_after = await rate_limit.get_count(redis, key)
        raise _too_many("Too many requests. Try again in a minute.", retry_after)


async def get_linked_user(db: AsyncSession, telegram_id: int) -> User:
    """The active user linked to this telegram_id, or 401 "not linked"."""
    user = await db.scalar(select(User).where(User.telegram_id == telegram_id))
    if user is None or not user.is_active or user.deleted_at is not None:
        raise AppError(401, NOT_LINKED, code="not_linked")
    return user


async def link(
    db: AsyncSession, redis: Redis, raw_code: str, telegram_id: int, telegram_username: str | None
) -> User:
    """Consume a link code and attach telegram_id to its user.

    409 if this telegram_id already belongs to another user. Linking the same pair again
    is a no-op success. A user who links a new Telegram account replaces the old one.
    """
    attempts_key = f"tg:link_attempts:{telegram_id}"
    if await rate_limit.hit(redis, attempts_key, settings.LINK_ATTEMPT_WINDOW_SECONDS) > (
        settings.LINK_ATTEMPTS_PER_TELEGRAM_ID
    ):
        _, retry_after = await rate_limit.get_count(redis, attempts_key)
        raise _too_many("Too many link attempts. Try again later.", retry_after)

    code = normalize_code(raw_code)
    stored = await redis.get(CODE_KEY + code) if code else None
    if stored is None:
        raise AppError(400, INVALID_CODE, code="invalid_code")
    user = await db.get(User, uuid.UUID(stored))
    if user is None or not user.is_active or user.deleted_at is not None:
        await redis.delete(CODE_KEY + code)
        raise AppError(400, INVALID_CODE, code="invalid_code")

    owner = await db.scalar(select(User.id).where(User.telegram_id == telegram_id))
    if owner is not None and owner != user.id:
        # Checked before consuming the code, so the user can still use it after unlinking
        # the other account.
        raise AppError(409, "This Telegram account is linked to another user", code="already_linked")

    # Single use: whoever deletes the key first wins.
    if await redis.getdel(CODE_KEY + code) is None:
        raise AppError(400, INVALID_CODE, code="invalid_code")

    if user.telegram_id != telegram_id:
        previous = user.telegram_id
        user.telegram_id = telegram_id
        details: dict[str, object] = {"telegram_id": telegram_id}
        if telegram_username:
            details["telegram_username"] = telegram_username[:64]
        if previous is not None:
            details["replaced_telegram_id"] = previous
        await write_audit(db, AuditEvent.telegram_linked, user_id=user.id, details=details)
        try:
            await db.commit()
        except IntegrityError as exc:  # a concurrent link took this telegram_id
            await db.rollback()
            raise AppError(409, "This Telegram account is linked to another user", code="already_linked") from exc
    await rate_limit.reset(redis, attempts_key)
    logger.info("telegram linked: user=%s telegram_id=%s", user.id, telegram_id)
    return user


async def unlink(db: AsyncSession, user: User, *, reason: str) -> bool:
    """Remove the user's telegram_id. Returns False if nothing was linked."""
    if user.telegram_id is None:
        return False
    telegram_id = user.telegram_id
    user.telegram_id = None
    await write_audit(
        db, AuditEvent.telegram_unlinked, user_id=user.id, details={"telegram_id": telegram_id, "reason": reason}
    )
    await db.commit()
    logger.info("telegram unlinked: user=%s telegram_id=%s reason=%s", user.id, telegram_id, reason)
    return True
