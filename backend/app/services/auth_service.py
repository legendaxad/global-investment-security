"""Auth business logic: register, login, refresh-token rotation and logout."""

import uuid
from dataclasses import dataclass
from datetime import timedelta

from redis.asyncio import Redis
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import rate_limit
from app.core.config import settings
from app.core.errors import AppError
from app.core.security import (
    DUMMY_PASSWORD_HASH,
    create_access_token,
    create_mfa_token,
    generate_refresh_token,
    hash_password,
    hash_refresh_token,
    password_needs_rehash,
    verify_password,
)
from app.models.base import as_utc, utcnow
from app.models.user import AuditEvent, Session, User
from app.schemas.auth import LoginRequest, MfaRequiredResponse, RegisterRequest, TokenResponse
from app.services import admin_notify, captcha, invites
from app.services.audit import write_audit

INVALID_CREDENTIALS = "Invalid email or password"
INVALID_REFRESH = "Invalid or expired refresh token"
TOO_MANY_ATTEMPTS = "Too many failed login attempts. Try again later."
EMAIL_TAKEN = "This email cannot be used to register"
REGISTRATION_CLOSED = "Registration is closed"
INVITE_INVALID = "A valid invite code is required to register"
SIGNUPS_PAUSED = "Sign-ups are paused for a moment. Please try again later."
TOO_MANY_SIGNUPS = "Too many sign-up attempts. Try again later."
SIGNUP_GLOBAL_KEY = "signup:global"


@dataclass(frozen=True)
class ClientInfo:
    """Who is calling: used for sessions, rate limiting and audit logs."""

    ip: str | None
    user_agent: str | None


class AuthError(AppError):
    """An auth failure the API turns into an HTTP error response."""


def _login_keys(ip: str | None, email: str) -> tuple[str, str]:
    """Rate-limit keys: one per (ip, email) and one per ip."""
    ip_part = ip or "unknown"
    return f"login:ip_email:{ip_part}:{email}", f"login:ip:{ip_part}"


async def _signup_limits(db: AsyncSession, redis: Redis, client: ClientInfo) -> None:
    """Per-IP attempts (SIGNUPS_PER_IP_PER_HOUR) and the global cap (SIGNUPS_GLOBAL_PER_HOUR).

    The global cap counts accounts created in the current hour. Reaching it answers 429
    signups_paused to everyone, writes one audit row and alerts the superadmin (once an hour).
    """
    ip_key = f"signup:ip:{client.ip or 'unknown'}"
    if await rate_limit.hit(redis, ip_key, 3600) > settings.SIGNUPS_PER_IP_PER_HOUR:
        _, retry = await rate_limit.get_count(redis, ip_key)
        raise AuthError(429, TOO_MANY_SIGNUPS, {"Retry-After": str(max(retry, 1))}, code="rate_limited")
    count, retry = await rate_limit.get_count(redis, SIGNUP_GLOBAL_KEY)
    if count >= settings.SIGNUPS_GLOBAL_PER_HOUR:
        if await redis.set("signup:cap_audited", "1", nx=True, ex=max(retry, 60)):
            await write_audit(db, AuditEvent.signup_cap_reached, ip=client.ip, user_agent=client.user_agent,
                              details={"cap": settings.SIGNUPS_GLOBAL_PER_HOUR})
            await db.commit()
        await admin_notify.signup_cap(redis, cap=settings.SIGNUPS_GLOBAL_PER_HOUR)
        raise AuthError(429, SIGNUPS_PAUSED, {"Retry-After": str(max(retry, 60))}, code="signups_paused")


async def register(db: AsyncSession, redis: Redis, data: RegisterRequest, client: ClientInfo) -> User:
    """Create a new user, or raise AuthError(409) if the email is already used.

    Order: REGISTRATION_MODE closed (403), the CAPTCHA (when Turnstile is configured), the
    per-IP and global sign-up limits (429), then the invite. invite mode: 403 unless
    data.invite_code is a usable invite; it is checked BEFORE the email, so people without an
    invite can't probe which emails have accounts, and used up in the same transaction that
    creates the user. A new account is counted for the global cap and reported to the
    superadmin (ADMIN_NOTIFY_SIGNUPS).
    """
    mode = settings.registration_mode
    if mode == "closed":
        raise AuthError(403, REGISTRATION_CLOSED, code="registration_closed")
    await captcha.verify(data.captcha_token, "register", client.ip)
    await _signup_limits(db, redis, client)
    invite = None
    if mode == "invite":
        invite = await invites.find_usable(db, data.invite_code)
        if invite is None:
            raise AuthError(403, INVITE_INVALID, code="invite_invalid")
    elif data.invite_code:
        # Open sign-up doesn't need a code, but a valid one is still used up, so the admin's
        # invite list stays truthful. An invalid one is ignored.
        invite = await invites.find_usable(db, data.invite_code)

    email = str(data.email).lower()
    existing = await db.scalar(select(User.id).where(User.email == email))
    if existing is not None:
        raise AuthError(409, EMAIL_TAKEN)

    user = User(
        email=email,
        password_hash=hash_password(data.password),
        display_name=data.display_name,
        language=data.language,
    )
    db.add(user)
    try:
        await db.flush()
    except IntegrityError as exc:  # lost a race with a concurrent registration
        await db.rollback()
        raise AuthError(409, EMAIL_TAKEN) from exc

    if invite is not None and not await invites.claim(db, invite, user.id):
        await db.rollback()  # someone else registered with this code a moment earlier
        raise AuthError(403, INVITE_INVALID, code="invite_invalid")

    await write_audit(
        db, AuditEvent.register, user_id=user.id, ip=client.ip, user_agent=client.user_agent,
        details={"invite_id": str(invite.id)} if invite is not None else None,
    )
    await db.commit()
    await db.refresh(user)
    await rate_limit.hit(redis, SIGNUP_GLOBAL_KEY, 3600)
    await admin_notify.new_signup(redis, display_name=user.display_name, email=user.email,
                                  language=user.language.value, invited=invite is not None)
    return user


async def _issue_session(db: AsyncSession, user: User, client: ClientInfo) -> tuple[Session, str]:
    """Create a session row and return it with the plain refresh token (stored only hashed)."""
    token = generate_refresh_token()
    session = Session(
        id=uuid.uuid4(),
        user_id=user.id,
        refresh_token_hash=hash_refresh_token(token),
        ip=client.ip,
        user_agent=client.user_agent[:255] if client.user_agent else None,
        expires_at=utcnow() + timedelta(days=settings.REFRESH_TOKEN_DAYS),
    )
    db.add(session)
    return session, token


def _token_response(user: User, refresh_token: str, session: Session) -> TokenResponse:
    """Build the token payload returned to the client."""
    return TokenResponse(
        access_token=create_access_token(str(user.id), session_id=str(session.id)),
        refresh_token=refresh_token,
        expires_in=settings.ACCESS_TOKEN_MINUTES * 60,
    )


async def login(
    db: AsyncSession, redis: Redis, data: LoginRequest, client: ClientInfo
) -> TokenResponse | MfaRequiredResponse:
    """Check credentials (with rate limiting); start a session or ask for the 2FA code."""
    email = str(data.email).lower()
    ip_email_key, ip_key = _login_keys(client.ip, email)

    # 1. Rate limit: block once either counter has reached its maximum.
    limits = (
        (ip_email_key, settings.LOGIN_MAX_ATTEMPTS),
        (ip_key, settings.LOGIN_MAX_ATTEMPTS_PER_IP),
    )
    for key, max_attempts in limits:
        count, retry_after = await rate_limit.get_count(redis, key)
        if count >= max_attempts:
            await write_audit(
                db,
                AuditEvent.login_rate_limited,
                ip=client.ip,
                user_agent=client.user_agent,
                details={"scope": "ip_email" if key == ip_email_key else "ip"},
            )
            await db.commit()
            retry = retry_after or settings.LOGIN_WINDOW_SECONDS
            raise AuthError(429, TOO_MANY_ATTEMPTS, {"Retry-After": str(retry)})

    # 2. Verify. Always run Argon2 so unknown emails take about as long as wrong passwords.
    user = await db.scalar(select(User).where(User.email == email))
    password_ok = verify_password(user.password_hash if user else DUMMY_PASSWORD_HASH, data.password)
    usable = user is not None and user.is_active and user.deleted_at is None

    if not (password_ok and usable):
        await rate_limit.hit(redis, ip_email_key, settings.LOGIN_WINDOW_SECONDS)
        ip_failures = await rate_limit.hit(redis, ip_key, settings.LOGIN_WINDOW_SECONDS)
        threshold = settings.FAILED_LOGIN_ALERT_THRESHOLD
        if ip_failures >= threshold and client.ip:
            await admin_notify.failed_logins(redis, scope="ip", subject=client.ip, count=ip_failures, ip=client.ip)
        if user is not None:
            # Per account, from any IP: only counted for alerting (the limits above block).
            account_failures = await rate_limit.hit(redis, f"login:account:{user.id}", settings.LOGIN_WINDOW_SECONDS)
            if account_failures >= threshold:
                await admin_notify.failed_logins(redis, scope="account", subject=user.email,
                                                 count=account_failures, ip=client.ip)
        reason = "unknown_email" if user is None else ("bad_password" if not password_ok else "inactive")
        await write_audit(
            db,
            AuditEvent.login_failed,
            user_id=user.id if user else None,
            ip=client.ip,
            user_agent=client.user_agent,
            details={"reason": reason},
        )
        await db.commit()
        raise AuthError(401, INVALID_CREDENTIALS)

    assert user is not None  # narrowed by `usable`
    await rate_limit.reset(redis, ip_email_key)

    # 3. Upgrade the hash if the Argon2 parameters have changed since it was made.
    if password_needs_rehash(user.password_hash):
        user.password_hash = hash_password(data.password)

    # 4. With 2FA on, the password alone gives only a short-lived mfa_token.
    if user.is_2fa_enabled:
        await db.commit()
        return MfaRequiredResponse(mfa_token=create_mfa_token(str(user.id)))

    return await issue_tokens(db, user, client)


async def issue_tokens(
    db: AsyncSession, user: User, client: ClientInfo, details: dict[str, object] | None = None
) -> TokenResponse:
    """Start a session, audit login_success and return access + refresh tokens."""
    session, refresh_token = await _issue_session(db, user, client)
    user.last_login_at = utcnow()
    await write_audit(
        db,
        AuditEvent.login_success,
        user_id=user.id,
        ip=client.ip,
        user_agent=client.user_agent,
        details=details,
    )
    await db.commit()
    return _token_response(user, refresh_token, session)


async def _revoke_all_sessions(db: AsyncSession, user_id: uuid.UUID) -> None:
    """Revoke every active session of a user."""
    await db.execute(
        update(Session)
        .where(Session.user_id == user_id, Session.revoked_at.is_(None))
        .values(revoked_at=utcnow())
    )


async def refresh(db: AsyncSession, refresh_token: str, client: ClientInfo) -> TokenResponse:
    """Rotate a refresh token. Reusing a revoked token revokes all the user's sessions."""
    token_hash = hash_refresh_token(refresh_token)
    # FOR UPDATE stops two concurrent refreshes of the same token both succeeding (PostgreSQL).
    session = await db.scalar(
        select(Session).where(Session.refresh_token_hash == token_hash).with_for_update()
    )
    if session is None:
        raise AuthError(401, INVALID_REFRESH)

    if session.revoked_at is not None:
        if session.replaced_by_id is None:
            # Revoked by logout, 2FA disable, etc.: just stale, not a sign of theft.
            raise AuthError(401, INVALID_REFRESH)
        # Already rotated: someone kept a copy of this token. Log out everywhere.
        await _revoke_all_sessions(db, session.user_id)
        await write_audit(
            db,
            AuditEvent.refresh_reuse_detected,
            user_id=session.user_id,
            ip=client.ip,
            user_agent=client.user_agent,
            details={"session_id": str(session.id)},
        )
        await db.commit()
        raise AuthError(401, INVALID_REFRESH)

    if as_utc(session.expires_at) <= utcnow():
        raise AuthError(401, INVALID_REFRESH)

    user = await db.get(User, session.user_id)
    if user is None or not user.is_active or user.deleted_at is not None:
        raise AuthError(401, INVALID_REFRESH)

    new_session, new_token = await _issue_session(db, user, client)
    new_session.device_name = session.device_name
    new_session.admin_until = session.admin_until  # the same fixed end time, never extended
    await db.flush()  # insert the new row before pointing the old one at it
    session.revoked_at = utcnow()
    session.replaced_by_id = new_session.id
    await write_audit(
        db, AuditEvent.refresh, user_id=user.id, ip=client.ip, user_agent=client.user_agent
    )
    await db.commit()
    return _token_response(user, new_token, new_session)


async def logout(db: AsyncSession, refresh_token: str, client: ClientInfo) -> None:
    """Revoke the session for this refresh token. Unknown tokens are ignored silently."""
    session = await db.scalar(
        select(Session).where(Session.refresh_token_hash == hash_refresh_token(refresh_token))
    )
    if session is None or session.revoked_at is not None:
        return
    session.revoked_at = utcnow()
    session.admin_until = None
    await write_audit(
        db, AuditEvent.logout, user_id=session.user_id, ip=client.ip, user_agent=client.user_agent
    )
    await db.commit()
