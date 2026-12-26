"""Deleting an account (soft delete) and purging old security records.

Deleting keeps the users row (so audit logs keep a valid user_id) but removes everything
personal: email and name are replaced, the password and 2FA secret become unusable,
sessions are revoked, Telegram is unlinked, and watchlists, alerts, notifications, recovery
codes and everything in the community (profile, posts, follows) are deleted. The email can then be used to register again.
"""

import logging
import secrets
from datetime import datetime, timedelta

from redis.asyncio import Redis
from sqlalchemy import delete, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.errors import AppError
from app.core.security import hash_password, verify_password
from app.models.community import CommunityFollow, CommunityPost, CommunityProfile, CommunityReport
from app.models.features import Alert, Notification, Watchlist
from app.models.paper import PaperPortfolio
from app.models.user import AuditEvent, AuditLog, PasswordResetToken, RecoveryCode, Session, User
from app.services.audit import write_audit
from app.services.auth_service import ClientInfo
from app.services.two_factor import TwoFactorService
from app.models.base import utcnow

logger = logging.getLogger(__name__)

DELETED_NAME = "Deleted user"


def deleted_email(user: User) -> str:
    return f"deleted-{user.id}@deleted.invalid"


async def delete_account(
    db: AsyncSession, redis: Redis, user: User, client: ClientInfo, *, password: str, code: str | None
) -> None:
    """Soft-delete `user` after checking the password (and a 2FA code if 2FA is on)."""
    if not verify_password(user.password_hash, password):
        await write_audit(db, AuditEvent.login_failed, user_id=user.id, ip=client.ip, user_agent=client.user_agent,
                          details={"reason": "bad_password", "stage": "delete_account"})
        await db.commit()
        raise AppError(401, "Invalid password")
    if user.is_2fa_enabled:
        if not code:
            raise AppError(422, "A two-factor code is required", code="code_required")
        await TwoFactorService(db, redis, client).check_code(user, code, stage="delete_account")

    user_id = user.id
    had_telegram = user.telegram_id is not None
    now = utcnow()
    await db.execute(update(Session).where(Session.user_id == user_id, Session.revoked_at.is_(None)).values(revoked_at=now))
    await db.execute(delete(Notification).where(Notification.user_id == user_id))
    await db.execute(delete(Alert).where(Alert.user_id == user_id))
    await db.execute(delete(Watchlist).where(Watchlist.user_id == user_id))  # items cascade
    await db.execute(delete(RecoveryCode).where(RecoveryCode.user_id == user_id))
    # Paper trading: orders, positions and the cash ledger cascade with their portfolio.
    await db.execute(delete(PaperPortfolio).where(PaperPortfolio.user_id == user_id))
    # Community: comments and reports on the user's posts cascade with the posts.
    await db.execute(delete(CommunityReport).where(CommunityReport.user_id == user_id))
    await db.execute(delete(CommunityPost).where(CommunityPost.user_id == user_id))
    await db.execute(delete(CommunityFollow).where(
        (CommunityFollow.follower_id == user_id) | (CommunityFollow.followee_id == user_id)))
    await db.execute(delete(CommunityProfile).where(CommunityProfile.user_id == user_id))
    await db.execute(delete(PasswordResetToken).where(PasswordResetToken.user_id == user_id))

    user.email = deleted_email(user)
    user.display_name = DELETED_NAME
    user.password_hash = hash_password(secrets.token_urlsafe(32))  # nobody knows it
    user.totp_secret_enc = None
    user.is_2fa_enabled = False
    user.totp_last_used_step = None
    user.telegram_id = None
    user.leaderboard_nickname = None
    user.is_active = False
    user.deleted_at = now
    await write_audit(db, AuditEvent.account_deleted, user_id=user_id, ip=client.ip, user_agent=client.user_agent,
                      details={"telegram_unlinked": had_telegram})
    await db.commit()
    logger.info("account deleted: user=%s", user_id)


async def purge_old_records(db: AsyncSession, now: datetime | None = None) -> tuple[int, int]:
    """Delete audit logs older than AUDIT_LOG_RETENTION_DAYS and dead sessions older than
    SESSION_RETENTION_DAYS. Returns (audit_logs, sessions) deleted."""
    now = now or utcnow()
    audit_cutoff = now - timedelta(days=settings.AUDIT_LOG_RETENTION_DAYS)
    session_cutoff = now - timedelta(days=settings.SESSION_RETENTION_DAYS)
    no_sync = {"synchronize_session": False}
    audits = await db.execute(delete(AuditLog).where(AuditLog.created_at < audit_cutoff).execution_options(**no_sync))
    sessions = await db.execute(
        delete(Session).where(
            (Session.expires_at < session_cutoff) | (Session.revoked_at < session_cutoff)
        ).execution_options(**no_sync)
    )
    await db.commit()
    return audits.rowcount or 0, sessions.rowcount or 0
