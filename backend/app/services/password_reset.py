"""Password reset links. There is no email yet, so the superadmin makes a link (bot: /user ->
[Reset link]) and hands it to the user, who sets a new password on /reset-password.

The token travels in the URL fragment (/reset-password#token=...): browsers never send the
fragment to a server, so it never reaches Nginx or app logs. Only its SHA-256 hash is stored.
A link works once, for PASSWORD_RESET_HOURS; making a new one cancels the older ones. Using it
sets the new password and ends every session of that account (2FA stays as it was).
"""

import hashlib
import secrets
import uuid
from datetime import datetime, timedelta

from redis.asyncio import Redis
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import rate_limit
from app.core.config import settings
from app.core.errors import AppError
from app.core.security import hash_password
from app.models.base import as_utc, utcnow
from app.models.user import AuditEvent, AuditLog, PasswordResetToken, Session, User, UserRole
from app.services import admin_notify
from app.services.audit import write_audit
from app.services.auth_service import ClientInfo

RESET_INVALID = "This reset link is not valid. It may have expired or already been used."
ATTEMPTS_PER_IP_PER_HOUR = 10


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def reset_link(token: str, site_url: str | None = None) -> str:
    return f"{(site_url or settings.SITE_URL).rstrip('/')}/reset-password#token={token}"


async def create_link(
    db: AsyncSession, admin: User, client: ClientInfo, target: User, channel: str = "telegram"
) -> tuple[str, datetime]:
    """A new one-time link for `target` (not the superadmin). Returns (link, expires_at)."""
    if target.role == UserRole.superadmin:
        raise AppError(400, "Use the server CLI for the superadmin's own account", code="cannot_reset_superadmin")
    now = utcnow()
    await db.execute(  # older unused links stop working
        update(PasswordResetToken)
        .where(PasswordResetToken.user_id == target.id, PasswordResetToken.used_at.is_(None),
               PasswordResetToken.expires_at > now)
        .values(expires_at=now)
    )
    token = secrets.token_urlsafe(32)
    expires_at = now + timedelta(hours=settings.PASSWORD_RESET_HOURS)
    db.add(PasswordResetToken(user_id=target.id, token_hash=hash_token(token), expires_at=expires_at,
                              created_by_user_id=admin.id))
    db.add(AuditLog(event=AuditEvent.admin_reset_link_created, user_id=admin.id, ip=client.ip,
                    user_agent=client.user_agent[:255] if client.user_agent else None,
                    details={"target_user_id": str(target.id), "hours": settings.PASSWORD_RESET_HOURS,
                             "channel": channel}))
    await db.commit()
    return reset_link(token), expires_at


async def complete(db: AsyncSession, redis: Redis, token: str, new_password: str, client: ClientInfo) -> None:
    """Set a new password with a reset token, end all sessions. 400 reset_invalid otherwise."""
    key = f"password_reset:ip:{client.ip or 'unknown'}"
    if await rate_limit.hit(redis, key, 3600) > ATTEMPTS_PER_IP_PER_HOUR:
        _, retry = await rate_limit.get_count(redis, key)
        raise AppError(429, "Too many attempts. Try again later.", {"Retry-After": str(max(retry, 1))},
                       code="rate_limited")
    row = await db.scalar(
        select(PasswordResetToken).where(PasswordResetToken.token_hash == hash_token(token)).with_for_update()
    )
    now = utcnow()
    if row is None or row.used_at is not None or as_utc(row.expires_at) <= now:
        raise AppError(400, RESET_INVALID, code="reset_invalid")
    user = await db.get(User, row.user_id)
    if user is None or not user.is_active or user.deleted_at is not None:
        raise AppError(400, RESET_INVALID, code="reset_invalid")
    if new_password.strip().lower() == user.email.lower():
        raise AppError(422, "Password must not be the same as the email address", code="password_is_email")
    user.password_hash = hash_password(new_password)
    row.used_at = now
    revoked = await _end_sessions(db, user.id)
    self_service = row.created_by_user_id is None
    await write_audit(db, AuditEvent.password_reset, user_id=user.id, ip=client.ip, user_agent=client.user_agent,
                      details={"sessions_revoked": revoked, "token_id": str(row.id),
                               "via": "forgot_password" if self_service else "admin_link"})
    await db.commit()
    await admin_notify.password_reset_done(redis, email=user.email, self_service=self_service, ip=client.ip)


async def _end_sessions(db: AsyncSession, user_id: uuid.UUID) -> int:
    result = await db.execute(
        update(Session).where(Session.user_id == user_id, Session.revoked_at.is_(None))
        .values(revoked_at=utcnow(), admin_until=None)
    )
    return result.rowcount or 0  # type: ignore[attr-defined]
