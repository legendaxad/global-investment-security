"""The superadmin's Telegram dashboard (v1.1.1): user details, actions behind a [Confirm] button,
announcements (/broadcast).

Every action goes through two calls, both checked by the backend (superadmin's linked chat,
bot unlocked):
  1. prepare(): stores {action, target, admin} under a random token in Redis for
     ADMIN_CONFIRM_SECONDS and returns the token; the bot puts it in the [Confirm] button.
  2. confirm(token): takes the entry (GETDEL: a token works once), checks it was made by the
     same superadmin, and runs the action, which writes its own audit row.
So a forged or replayed callback can do nothing: without a token prepared by this superadmin a
moment ago there is no action to run, and the token decides what is run, not the button text.

Nothing returned here contains a password hash, a TOTP secret, recovery codes or a Telegram id.
"""

import json
import secrets
import uuid
from dataclasses import dataclass
from typing import Any, Literal

from redis.asyncio import Redis
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import rate_limit
from app.core.config import settings
from app.core.errors import AppError, not_found
from app.models.base import as_utc, utcnow
from app.models.features import Alert, Notification, NotificationChannel, NotificationStatus, Watchlist
from app.models.user import AuditEvent, AuditLog, Session, User
from app.services import admin_ops, password_reset
from app.services.auth_service import ClientInfo

Action = Literal["disable", "enable", "revoke", "reset", "broadcast"]
CONFIRM_PREFIX = "admin:confirm:"
BROADCASTS_KEY = "admin:broadcasts"
TOKEN_RE = r"^[A-Za-z0-9_-]{16}$"

CONFIRM_EXPIRED = AppError(410, "This confirmation has expired. Start again.", code="confirm_expired")


# --- users -----------------------------------------------------------------------------------


async def user_detail(db: AsyncSession, user: User) -> dict[str, Any]:
    now = utcnow()
    sessions = await db.scalar(
        select(func.count()).select_from(Session).where(
            Session.user_id == user.id, Session.revoked_at.is_(None), Session.expires_at > now
        )
    ) or 0
    alerts = await db.scalar(select(func.count()).select_from(Alert).where(Alert.user_id == user.id)) or 0
    watchlists = await db.scalar(select(func.count()).select_from(Watchlist).where(Watchlist.user_id == user.id)) or 0
    return admin_ops.user_out(user) | {
        "language": user.language.value,
        "timezone": user.timezone,
        "announcements_enabled": user.announcements_enabled,
        "active_sessions": sessions,
        "alerts": alerts,
        "watchlists": watchlists,
    }


async def find_by_email(db: AsyncSession, email: str) -> User:
    user = await db.scalar(select(User).where(User.email == email.strip().lower(), User.deleted_at.is_(None)))
    if user is None:
        raise not_found("User not found", code="user_not_found")
    return user


async def get_user(db: AsyncSession, user_id: uuid.UUID) -> User:
    user = await db.get(User, user_id)
    if user is None or user.deleted_at is not None:
        raise not_found("User not found", code="user_not_found")
    return user


# --- confirmations ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Prepared:
    token: str
    action: Action
    expires_in: int
    summary: dict[str, Any]


async def _store(redis: Redis, admin: User, action: Action, payload: dict[str, Any]) -> str:
    token = secrets.token_urlsafe(12)  # 16 characters: fits Telegram's 64-byte callback data
    entry = {"admin": str(admin.id), "action": action, **payload}
    await redis.set(CONFIRM_PREFIX + token, json.dumps(entry), ex=settings.ADMIN_CONFIRM_SECONDS)
    return token


async def prepare_user_action(db: AsyncSession, redis: Redis, admin: User, action: Action, user_id: uuid.UUID) -> Prepared:
    """Step 1 for disable / enable / revoke / reset: checks the target, stores the intent."""
    if action not in ("disable", "enable", "revoke", "reset"):
        raise AppError(422, "Unknown action", code="invalid_action")
    target = await get_user(db, user_id)
    if target.id == admin.id and action in ("disable", "reset"):
        raise AppError(400, "Not for your own account", code="cannot_target_self")
    token = await _store(redis, admin, action, {"user_id": str(target.id)})
    return Prepared(token, action, settings.ADMIN_CONFIRM_SECONDS,
                    {"email": target.email, "display_name": target.display_name, "is_active": target.is_active})


async def recipients(db: AsyncSession) -> int:
    return await db.scalar(select(func.count()).select_from(User).where(*_recipient_filter())) or 0


def _recipient_filter() -> tuple[Any, ...]:
    return (User.telegram_id.is_not(None), User.is_active.is_(True), User.deleted_at.is_(None),
            User.announcements_enabled.is_(True))


async def prepare_broadcast(db: AsyncSession, redis: Redis, admin: User, text: str) -> Prepared:
    """Step 1 for /broadcast: the text and how many people would get it."""
    count = await recipients(db)
    token = await _store(redis, admin, "broadcast", {"text": text})
    return Prepared(token, "broadcast", settings.ADMIN_CONFIRM_SECONDS, {"recipients": count, "text": text})


async def cancel(redis: Redis, token: str) -> None:
    await redis.delete(CONFIRM_PREFIX + token)


async def _take(redis: Redis, admin: User, token: str) -> dict[str, Any]:
    raw = await redis.getdel(CONFIRM_PREFIX + token)
    if raw is None:
        raise CONFIRM_EXPIRED
    entry = json.loads(raw)
    if entry.get("admin") != str(admin.id):
        raise CONFIRM_EXPIRED
    return entry


async def confirm(db: AsyncSession, redis: Redis, admin: User, client: ClientInfo, token: str) -> dict[str, Any]:
    """Step 2: run what `token` was prepared for. Returns what happened (for the bot's reply)."""
    entry = await _take(redis, admin, token)
    action: Action = entry["action"]
    if action == "broadcast":
        sent = await broadcast(db, redis, admin, client, entry["text"])
        return {"action": action, "recipients": sent}
    user_id = uuid.UUID(entry["user_id"])
    if action in ("disable", "enable"):
        user = await admin_ops.set_user_active(db, admin, client, user_id, active=action == "enable")
        return {"action": action, "user": await user_detail(db, user)}
    if action == "revoke":
        revoked = await admin_ops.revoke_user_sessions(db, admin, client, user_id)
        user = await get_user(db, user_id)
        return {"action": action, "sessions_revoked": revoked, "user": await user_detail(db, user)}
    # reset
    user = await get_user(db, user_id)
    link, expires_at = await password_reset.create_link(db, admin, client, user)
    return {"action": action, "link": link, "expires_at": as_utc(expires_at).isoformat(),
            "user": await user_detail(db, user)}


# --- announcements ---------------------------------------------------------------------------


async def broadcast(db: AsyncSession, redis: Redis, admin: User, client: ClientInfo, text: str) -> int:
    """Queue one Telegram notification per recipient. The normal delivery job sends them, at its
    own rate (TELEGRAM_MESSAGES_PER_SECOND), in each user's chat; expired after a day like alerts."""
    key = BROADCASTS_KEY
    if await rate_limit.hit(redis, key, 86400) > settings.BROADCASTS_PER_DAY:
        _, retry = await rate_limit.get_count(redis, key)
        raise AppError(429, "Too many announcements today", {"Retry-After": str(max(retry, 1))},
                       code="broadcast_limit")
    user_ids = list(await db.scalars(select(User.id).where(*_recipient_filter())))
    data = {"type": "announcement", "v": 1, "text": text}
    db.add_all(
        Notification(user_id=uid, alert_id=None, channel=NotificationChannel.telegram, message=text, data=data,
                     status=NotificationStatus.queued)
        for uid in user_ids
    )
    db.add(AuditLog(event=AuditEvent.admin_broadcast, user_id=admin.id, ip=client.ip,
                    user_agent=client.user_agent[:255] if client.user_agent else None,
                    details={"recipients": len(user_ids), "length": len(text), "preview": text[:100]}))
    await db.commit()
    return len(user_ids)


async def set_announcements(db: AsyncSession, user: User, enabled: bool, channel: str) -> User:
    """A user's own choice (/notify_off, /notify_on, Settings). Audited when it changes."""
    if user.announcements_enabled != enabled:
        user.announcements_enabled = enabled
        db.add(AuditLog(event=AuditEvent.announcements_changed, user_id=user.id,
                        details={"enabled": enabled, "channel": channel}))
        await db.commit()
        await db.refresh(user)
    return user
