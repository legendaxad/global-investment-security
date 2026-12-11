"""Superadmin authentication: the role, the separate admin password, admin sessions, lockouts.

Layers, all required for /admin (web):
  1. logged in as THE superadmin (users.role; at most one, set by CLI only)
  2. 2FA enabled on that account
  3. the admin password (its own Argon2id hash in admin_credentials, set by CLI only, never
     equal to the login password) AND a current TOTP code (step-up: proves the phone is here
     now, whatever the age of the login). On success the session row gets admin_until =
     now + ADMIN_SESSION_MINUTES: fixed, never extended, copied unchanged on refresh, cleared
     on logout and "lock".
ADMIN_MAX_FAILURES wrong attempts within an hour lock /admin for ADMIN_LOCK_SECONDS, write an
audit event and alert the superadmin on Telegram.

Telegram (bot commands): the message must come from the superadmin's linked telegram_id, then
/admin is unlocked with the current TOTP code (ADMIN_BOT_UNLOCK=totp, same replay protection
as login) or the admin password, for ADMIN_BOT_UNLOCK_MINUTES (fixed). ADMIN_BOT_MAX_FAILURES
wrong codes per hour lock it for ADMIN_LOCK_SECONDS. The unlock state lives in Redis, server
side: the bot only relays.
"""

import html
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta

from redis.asyncio import Redis
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import rate_limit
from app.core.config import settings
from app.core.errors import AppError
from app.core.security import DUMMY_PASSWORD_HASH, hash_password, verify_password
from app.models.base import as_utc, utcnow
from app.models.user import AdminCredential, AuditEvent, Session, User, UserRole
from app.services import admin_notify
from app.services.audit import write_audit
from app.services.auth_service import ClientInfo
from app.services.two_factor import TwoFactorService

MIN_ADMIN_PASSWORD_LENGTH = 16
MAX_ADMIN_PASSWORD_LENGTH = 256

TWO_FA_REQUIRED = AppError(403, "2FA required", code="2fa_required")
ADMIN_PASSWORD_REQUIRED = AppError(403, "Enter the admin password", code="admin_password_required")
ADMIN_PASSWORD_NOT_SET = AppError(
    403, "No admin password yet: set it on the server with scripts/admin.sh set-password", code="admin_password_not_set"
)
INVALID_ADMIN_CREDENTIALS = "Wrong admin password or code"


def _locked(retry_after: int) -> AppError:
    return AppError(
        429, "Admin access is locked. Try again later.", {"Retry-After": str(max(retry_after, 1))}, code="admin_locked"
    )


def is_superadmin(user: User | None) -> bool:
    return user is not None and user.role == UserRole.superadmin and user.is_active and user.deleted_at is None


# --- role and password (CLI only) ------------------------------------------------------------


class AdminSetupError(ValueError):
    """A CLI request that can't be done (message is for the operator)."""


async def get_superadmin(db: AsyncSession) -> User | None:
    return await db.scalar(select(User).where(User.role == UserRole.superadmin))


async def promote(db: AsyncSession, email: str, *, replace: bool = False) -> tuple[User, User | None]:
    """Make the user with this email THE superadmin. Returns (new, replaced or None).

    Refuses if a different superadmin exists, unless replace=True (they become a normal user
    in the same transaction). The partial unique index guarantees one even under races.
    """
    user = await db.scalar(select(User).where(User.email == email.strip().lower(), User.deleted_at.is_(None)))
    if user is None:
        raise AdminSetupError("no account with that email (register on the site first)")
    if not user.is_active:
        raise AdminSetupError("that account is disabled")
    current = await get_superadmin(db)
    if current is not None and current.id == user.id:
        raise AdminSetupError("that account is already the superadmin")
    if current is not None and not replace:
        raise AdminSetupError("a superadmin already exists; use --replace to hand the role over")
    if current is not None:
        current.role = UserRole.user
        await _end_admin_sessions(db, current.id)
        await db.execute(  # its admin password goes too: the new superadmin sets their own
            AdminCredential.__table__.delete().where(AdminCredential.user_id == current.id)
        )
        await write_audit(db, AuditEvent.admin_role_changed, user_id=current.id,
                          details={"role": "user", "by": "cli", "replaced_by": str(user.id)})
        await db.flush()
    user.role = UserRole.superadmin
    await write_audit(db, AuditEvent.admin_role_changed, user_id=user.id, details={"role": "superadmin", "by": "cli"})
    try:
        await db.commit()
    except IntegrityError as exc:  # another promote won the race
        await db.rollback()
        raise AdminSetupError("a superadmin already exists") from exc
    return user, current


async def demote(db: AsyncSession) -> User:
    """Remove the superadmin role (and admin password). Nobody is superadmin afterwards."""
    user = await get_superadmin(db)
    if user is None:
        raise AdminSetupError("there is no superadmin")
    user.role = UserRole.user
    await _end_admin_sessions(db, user.id)
    await db.execute(AdminCredential.__table__.delete().where(AdminCredential.user_id == user.id))
    await write_audit(db, AuditEvent.admin_role_changed, user_id=user.id, details={"role": "user", "by": "cli"})
    await db.commit()
    return user


def check_admin_password_rules(user: User, password: str) -> None:
    """At least 16 characters, and never the account's login password."""
    if len(password) < MIN_ADMIN_PASSWORD_LENGTH:
        raise AdminSetupError(f"the admin password must be at least {MIN_ADMIN_PASSWORD_LENGTH} characters")
    if len(password) > MAX_ADMIN_PASSWORD_LENGTH:
        raise AdminSetupError(f"the admin password must be at most {MAX_ADMIN_PASSWORD_LENGTH} characters")
    if verify_password(user.password_hash, password):
        raise AdminSetupError("the admin password must be different from the login password")


async def set_admin_password(db: AsyncSession, password: str) -> User:
    """Set (or replace) the superadmin's admin password. Ends any open admin session."""
    user = await get_superadmin(db)
    if user is None:
        raise AdminSetupError("there is no superadmin: run `scripts/admin.sh promote --email ...` first")
    check_admin_password_rules(user, password)
    credential = await db.get(AdminCredential, user.id)
    if credential is None:
        db.add(AdminCredential(user_id=user.id, password_hash=hash_password(password)))
    else:
        credential.password_hash = hash_password(password)
    await _end_admin_sessions(db, user.id)
    await write_audit(db, AuditEvent.admin_password_set, user_id=user.id, details={"by": "cli"})
    await db.commit()
    return user


async def _end_admin_sessions(db: AsyncSession, user_id: uuid.UUID) -> None:
    await db.execute(
        update(Session).where(Session.user_id == user_id, Session.admin_until.is_not(None)).values(admin_until=None)
    )


# --- lockout -----------------------------------------------------------------------------------


def _fail_key(user_id: uuid.UUID, channel: str) -> str:
    return f"admin:fail:{channel}:{user_id}"


def _lock_key(user_id: uuid.UUID, channel: str) -> str:
    return f"ratelimit:admin:lock:{channel}:{user_id}"


async def locked_for(redis: Redis, user_id: uuid.UUID, channel: str) -> int:
    """Seconds until the lock ends (0 = not locked)."""
    return max(await redis.ttl(_lock_key(user_id, channel)), 0)


async def _record_failure(
    db: AsyncSession, redis: Redis, user: User, client: ClientInfo, *, channel: str, reason: str
) -> None:
    """Count a failed attempt; at the limit, lock, audit and alert. Then raise 401 (or 429)."""
    max_failures = settings.ADMIN_MAX_FAILURES if channel == "web" else settings.ADMIN_BOT_MAX_FAILURES
    count = await rate_limit.hit(redis, _fail_key(user.id, channel), 3600)
    event = AuditEvent.admin_login_failed if channel == "web" else AuditEvent.admin_bot_unlock_failed
    await write_audit(db, event, user_id=user.id, ip=client.ip, user_agent=client.user_agent,
                      details={"reason": reason, "attempt": count})
    if count >= max_failures:
        await redis.set(_lock_key(user.id, channel), "1", ex=settings.ADMIN_LOCK_SECONDS)
        await rate_limit.reset(redis, _fail_key(user.id, channel))
        await _end_admin_sessions(db, user.id)
        await redis.delete(_bot_key(user.id))
        await write_audit(db, AuditEvent.admin_locked, user_id=user.id, ip=client.ip, user_agent=client.user_agent,
                          details={"channel": channel, "failures": count, "seconds": settings.ADMIN_LOCK_SECONDS})
        await db.commit()
        where = "the website (/admin)" if channel == "web" else "Telegram"
        await admin_notify.queue(
            redis,
            f"\U0001f6a8 <b>Admin locked</b>\n{count} failed admin attempts on {where}. Admin access is locked "
            f"for {settings.ADMIN_LOCK_SECONDS // 60} minutes."
            + (f"\nLast attempt from IP {html.escape(client.ip)}" if client.ip else "")
            + "\nIf this wasn't you, change your login password and the admin password.",
        )
        raise _locked(settings.ADMIN_LOCK_SECONDS)
    await db.commit()
    raise AppError(401, INVALID_ADMIN_CREDENTIALS, code="admin_invalid")


# --- web admin session -------------------------------------------------------------------------


@dataclass(frozen=True)
class AdminState:
    two_factor_enabled: bool
    password_set: bool
    unlocked: bool
    expires_at: datetime | None
    locked_seconds: int


async def _session(db: AsyncSession, session_id: uuid.UUID | None) -> Session | None:
    return await db.get(Session, session_id) if session_id is not None else None


def session_unlocked(session: Session | None, now: datetime | None = None) -> bool:
    if session is None or session.revoked_at is not None or session.admin_until is None:
        return False
    return as_utc(session.admin_until) > (now or utcnow())


async def web_state(db: AsyncSession, redis: Redis, user: User, session_id: uuid.UUID | None) -> AdminState:
    session = await _session(db, session_id)
    unlocked = user.is_2fa_enabled and session_unlocked(session)
    return AdminState(
        two_factor_enabled=user.is_2fa_enabled,
        password_set=await db.get(AdminCredential, user.id) is not None,
        unlocked=unlocked,
        expires_at=as_utc(session.admin_until) if unlocked and session and session.admin_until else None,
        locked_seconds=await locked_for(redis, user.id, "web"),
    )


async def unlock_web(
    db: AsyncSession, redis: Redis, user: User, session_id: uuid.UUID | None, password: str, code: str,
    client: ClientInfo,
) -> AdminState:
    """Admin password + TOTP code -> /admin unlocked for ADMIN_SESSION_MINUTES on this session."""
    if not user.is_2fa_enabled:
        raise TWO_FA_REQUIRED
    if (retry := await locked_for(redis, user.id, "web")) > 0:
        raise _locked(retry)
    session = await _session(db, session_id)
    if session is None or session.revoked_at is not None:
        raise AppError(401, "Log in again", code="session_expired")
    credential = await db.get(AdminCredential, user.id)
    if credential is None:
        raise ADMIN_PASSWORD_NOT_SET
    # Always run Argon2 once, so a wrong password costs the same time as a right one.
    password_ok = verify_password(credential.password_hash if credential else DUMMY_PASSWORD_HASH, password)
    if not password_ok:
        await _record_failure(db, redis, user, client, channel="web", reason="password")
    try:
        await TwoFactorService(db, redis, client).check_code(user, code, stage="admin", allow_recovery=False)
    except AppError as exc:
        if exc.status_code != 401:
            raise  # e.g. 429: too many 2FA codes
        await _record_failure(db, redis, user, client, channel="web", reason="code")
    session.admin_until = utcnow() + timedelta(minutes=settings.ADMIN_SESSION_MINUTES)
    await rate_limit.reset(redis, _fail_key(user.id, "web"))
    await write_audit(db, AuditEvent.admin_login_success, user_id=user.id, ip=client.ip, user_agent=client.user_agent,
                      details={"minutes": settings.ADMIN_SESSION_MINUTES})
    await db.commit()
    await admin_notify.admin_login(redis, channel="web", ip=client.ip)
    return await web_state(db, redis, user, session_id)


async def lock_web(db: AsyncSession, user: User, session_id: uuid.UUID | None, client: ClientInfo) -> None:
    """End the admin session on this login session (the "Lock" button)."""
    session = await _session(db, session_id)
    if session is not None and session.admin_until is not None:
        session.admin_until = None
        await write_audit(db, AuditEvent.admin_logout, user_id=user.id, ip=client.ip, user_agent=client.user_agent)
        await db.commit()


# --- Telegram unlock ---------------------------------------------------------------------------


def _bot_key(user_id: uuid.UUID) -> str:
    return f"admin:bot:unlocked:{user_id}"


async def bot_unlocked_seconds(redis: Redis, user: User) -> int:
    return max(await redis.ttl(_bot_key(user.id)), 0)


async def unlock_bot(db: AsyncSession, redis: Redis, user: User, secret: str) -> int:
    """Check the TOTP code (or admin password) sent to the bot. Returns seconds unlocked."""
    client = ClientInfo(ip=None, user_agent="telegram")
    if not user.is_2fa_enabled:
        raise TWO_FA_REQUIRED
    if (retry := await locked_for(redis, user.id, "bot")) > 0:
        raise _locked(retry)
    if settings.ADMIN_BOT_UNLOCK == "password":
        credential = await db.get(AdminCredential, user.id)
        if credential is None:
            raise ADMIN_PASSWORD_NOT_SET
        if not verify_password(credential.password_hash, secret):
            await _record_failure(db, redis, user, client, channel="bot", reason="password")
    else:
        try:
            await TwoFactorService(db, redis, client).check_code(
                user, secret, stage="admin_bot", allow_recovery=False
            )
        except AppError as exc:
            if exc.status_code != 401:
                raise
            await _record_failure(db, redis, user, client, channel="bot", reason="code")
    seconds = settings.ADMIN_BOT_UNLOCK_MINUTES * 60
    await redis.set(_bot_key(user.id), "1", ex=seconds)  # fixed: never extended
    await rate_limit.reset(redis, _fail_key(user.id, "bot"))
    await write_audit(db, AuditEvent.admin_bot_unlock, user_id=user.id, user_agent="telegram",
                      details={"method": settings.ADMIN_BOT_UNLOCK, "minutes": settings.ADMIN_BOT_UNLOCK_MINUTES})
    await db.commit()
    await admin_notify.admin_login(redis, channel="telegram", ip=None)
    return seconds


async def lock_bot(db: AsyncSession, redis: Redis, user: User) -> None:
    if await redis.delete(_bot_key(user.id)):
        await write_audit(db, AuditEvent.admin_bot_lock, user_id=user.id, user_agent="telegram")
        await db.commit()
