"""TOTP two-factor authentication: setup, verify, disable, recovery codes, code checks.

* The TOTP secret is stored encrypted with Fernet (TOTP_ENCRYPTION_KEY), never in plain text.
* A TOTP code is accepted at most once: its time step must be newer than
  users.totp_last_used_step (blocks replay within the 90-second validity window).
* Recovery codes (format XXXX-XXXX) are shown once and stored only as Argon2 hashes.
* Code attempts are rate limited per user (and per mfa_token during login).
"""

import hmac
import re
import secrets
import time
import uuid
from dataclasses import dataclass

import pyotp
from cryptography.fernet import Fernet, InvalidToken
from redis.asyncio import Redis
from sqlalchemy import delete, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import rate_limit
from app.core.config import settings
from app.core.errors import AppError
from app.core.security import TokenError, decode_mfa_token, hash_password, verify_password
from app.models.base import utcnow
from app.models.user import AuditEvent, RecoveryCode, Session, User
from app.services.audit import write_audit
from app.schemas.auth import TokenResponse
from app.services.auth_service import ClientInfo, issue_tokens

RECOVERY_CODE_COUNT = 10
# No 0/O or 1/I/L, so codes are easy to read and type.
RECOVERY_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
TOTP_RE = re.compile(r"^\d{6}$")
RECOVERY_RE = re.compile(rf"^[{RECOVERY_ALPHABET}]{{4}}-?[{RECOVERY_ALPHABET}]{{4}}$")
TOTP_VALID_WINDOW = 1  # accept the previous, current and next 30-second step

INVALID_CODE = "Invalid code"
TOO_MANY_CODE_ATTEMPTS = "Too many code attempts. Try again later."


def _not_configured() -> AppError:
    return AppError(503, "Two-factor authentication is not configured")


def _fernet() -> Fernet:
    if settings.TOTP_ENCRYPTION_KEY is None:
        raise _not_configured()
    return Fernet(settings.TOTP_ENCRYPTION_KEY.get_secret_value())


def encrypt_secret(secret: str) -> bytes:
    """Encrypt a base32 TOTP secret for storage."""
    return _fernet().encrypt(secret.encode("ascii"))


def decrypt_secret(token: bytes) -> str:
    """Decrypt a stored TOTP secret."""
    try:
        return _fernet().decrypt(token).decode("ascii")
    except InvalidToken as exc:  # wrong key or tampered data
        raise _not_configured() from exc


def generate_recovery_codes() -> list[str]:
    """10 random codes like 'K7QF-M2XA' (40 bits each)."""
    def part() -> str:
        return "".join(secrets.choice(RECOVERY_ALPHABET) for _ in range(4))

    return [f"{part()}-{part()}" for _ in range(RECOVERY_CODE_COUNT)]


def normalize_recovery_code(code: str) -> str:
    """Uppercase, remove spaces, and put the dash back: 'k7qf m2xa' -> 'K7QF-M2XA'."""
    compact = re.sub(r"[\s-]", "", code).upper()
    return f"{compact[:4]}-{compact[4:]}"


def check_totp(secret: str, code: str, last_used_step: int | None, at: float | None = None) -> int | None:
    """Return the matching time step if `code` is valid and newer than last_used_step."""
    totp = pyotp.TOTP(secret)
    now_step = int((time.time() if at is None else at) // totp.interval)
    for step in range(now_step - TOTP_VALID_WINDOW, now_step + TOTP_VALID_WINDOW + 1):
        if hmac.compare_digest(totp.generate_otp(step), code):
            if last_used_step is not None and step <= last_used_step:
                return None  # replay of an already used code (or an older one)
            return step
    return None


@dataclass
class CodeCheck:
    """Outcome of checking a 2FA code."""

    ok: bool
    used_recovery_code: bool = False


class TwoFactorService:
    """2FA operations for one request."""

    def __init__(self, db: AsyncSession, redis: Redis, client: ClientInfo) -> None:
        self.db = db
        self.redis = redis
        self.client = client

    # ------------------------------------------------------------------ rate limits

    def _limits(self, user: User, mfa_jti: str | None) -> list[tuple[str, int]]:
        limits = [(f"mfa:user:{user.id}", settings.MFA_MAX_ATTEMPTS_PER_USER)]
        if mfa_jti:
            limits.insert(0, (f"mfa:token:{mfa_jti}", settings.MFA_MAX_ATTEMPTS_PER_TOKEN))
        return limits

    async def _check_rate_limit(self, user: User, mfa_jti: str | None) -> None:
        for key, max_attempts in self._limits(user, mfa_jti):
            count, retry_after = await rate_limit.get_count(self.redis, key)
            if count >= max_attempts:
                raise AppError(
                    429,
                    TOO_MANY_CODE_ATTEMPTS,
                    {"Retry-After": str(retry_after or settings.MFA_WINDOW_SECONDS)},
                )

    async def _record_failure(self, user: User, mfa_jti: str | None, stage: str) -> None:
        for key, _ in self._limits(user, mfa_jti):
            await rate_limit.hit(self.redis, key, settings.MFA_WINDOW_SECONDS)
        await write_audit(
            self.db,
            AuditEvent.two_fa_failed,
            user_id=user.id,
            ip=self.client.ip,
            user_agent=self.client.user_agent,
            details={"stage": stage},
        )
        await self.db.commit()

    # ------------------------------------------------------------------ code checks

    async def _use_recovery_code(self, user: User, code: str) -> bool:
        """Mark a matching unused recovery code as used. Returns True on a match."""
        normalized = normalize_recovery_code(code)
        rows = await self.db.scalars(
            select(RecoveryCode).where(RecoveryCode.user_id == user.id, RecoveryCode.used_at.is_(None))
        )
        for row in rows:
            if verify_password(row.code_hash, normalized):
                # Conditional update: a concurrent request cannot use the same code too.
                result = await self.db.execute(
                    update(RecoveryCode)
                    .where(RecoveryCode.id == row.id, RecoveryCode.used_at.is_(None))
                    .values(used_at=utcnow())
                )
                return (result.rowcount or 0) == 1
        return False

    async def _consume_step(self, user: User, step: int) -> bool:
        """Record a used TOTP step atomically; False if a newer or equal step was already used."""
        result = await self.db.execute(
            update(User)
            .where(
                User.id == user.id,
                or_(User.totp_last_used_step.is_(None), User.totp_last_used_step < step),
            )
            .values(totp_last_used_step=step)
            .execution_options(synchronize_session=False)
        )
        if (result.rowcount or 0) != 1:
            return False
        user.totp_last_used_step = step
        return True

    async def check_code(
        self, user: User, code: str, *, stage: str, mfa_jti: str | None = None, allow_recovery: bool = True
    ) -> CodeCheck:
        """Check a TOTP or recovery code with rate limiting; raise 401 on failure.

        On success the TOTP step or recovery code is consumed (caller commits).
        """
        await self._check_rate_limit(user, mfa_jti)
        code = code.strip()
        result = CodeCheck(ok=False)

        if TOTP_RE.fullmatch(code) and user.totp_secret_enc is not None:
            step = check_totp(decrypt_secret(user.totp_secret_enc), code, user.totp_last_used_step)
            if step is not None and await self._consume_step(user, step):
                result = CodeCheck(ok=True)
        elif allow_recovery and RECOVERY_RE.fullmatch(code.upper().replace(" ", "")):
            if await self._use_recovery_code(user, code):
                result = CodeCheck(ok=True, used_recovery_code=True)

        if not result.ok:
            await self._record_failure(user, mfa_jti, stage)
            raise AppError(401, INVALID_CODE)

        if result.used_recovery_code:
            await write_audit(
                self.db,
                AuditEvent.recovery_code_used,
                user_id=user.id,
                ip=self.client.ip,
                user_agent=self.client.user_agent,
                details={"stage": stage},
            )
        return result

    def _require_password(self, user: User, password: str) -> None:
        if not verify_password(user.password_hash, password):
            raise AppError(401, "Invalid password")

    # ------------------------------------------------------------------ operations

    async def _replace_recovery_codes(self, user: User) -> list[str]:
        """Delete all recovery codes and create 10 new ones. Returns them in plain text."""
        await self.db.execute(delete(RecoveryCode).where(RecoveryCode.user_id == user.id))
        codes = generate_recovery_codes()
        self.db.add_all(RecoveryCode(user_id=user.id, code_hash=hash_password(c)) for c in codes)
        return codes

    async def setup(self, user: User) -> tuple[str, str]:
        """Create a new (not yet enabled) secret. Returns (otpauth_uri, secret)."""
        if user.is_2fa_enabled:
            raise AppError(409, "Two-factor authentication is already enabled")
        secret = pyotp.random_base32()
        user.totp_secret_enc = encrypt_secret(secret)
        user.totp_last_used_step = None
        await write_audit(
            self.db, AuditEvent.two_fa_setup_started, user_id=user.id, ip=self.client.ip, user_agent=self.client.user_agent
        )
        await self.db.commit()
        uri = pyotp.TOTP(secret).provisioning_uri(name=user.email, issuer_name=settings.TOTP_ISSUER)
        return uri, secret

    async def verify(self, user: User, code: str) -> list[str]:
        """Confirm setup with a TOTP code, enable 2FA, and return 10 recovery codes."""
        if user.is_2fa_enabled:
            raise AppError(409, "Two-factor authentication is already enabled")
        if user.totp_secret_enc is None:
            raise AppError(400, "Start two-factor setup first")
        await self.check_code(user, code, stage="verify", allow_recovery=False)
        user.is_2fa_enabled = True
        codes = await self._replace_recovery_codes(user)
        await write_audit(
            self.db, AuditEvent.two_fa_enabled, user_id=user.id, ip=self.client.ip, user_agent=self.client.user_agent
        )
        await self.db.commit()
        return codes

    async def disable(self, user: User, password: str, code: str, current_session_id: uuid.UUID | None) -> None:
        """Turn 2FA off (password + code), and revoke every session except this one."""
        if not user.is_2fa_enabled:
            raise AppError(400, "Two-factor authentication is not enabled")
        self._require_password(user, password)
        await self.check_code(user, code, stage="disable")
        user.is_2fa_enabled = False
        user.totp_secret_enc = None
        user.totp_last_used_step = None
        await self.db.execute(delete(RecoveryCode).where(RecoveryCode.user_id == user.id))
        revoke = update(Session).where(Session.user_id == user.id, Session.revoked_at.is_(None))
        if current_session_id is not None:
            revoke = revoke.where(Session.id != current_session_id)
        await self.db.execute(revoke.values(revoked_at=utcnow()))
        await write_audit(
            self.db, AuditEvent.two_fa_disabled, user_id=user.id, ip=self.client.ip, user_agent=self.client.user_agent
        )
        await self.db.commit()

    async def regenerate_recovery_codes(self, user: User, password: str, code: str) -> list[str]:
        """Replace all recovery codes (password + code required)."""
        if not user.is_2fa_enabled:
            raise AppError(400, "Two-factor authentication is not enabled")
        self._require_password(user, password)
        await self.check_code(user, code, stage="regenerate")
        codes = await self._replace_recovery_codes(user)
        await self.db.commit()
        return codes

    async def login(self, mfa_token: str, code: str) -> TokenResponse:
        """Login step 2: exchange an mfa_token plus a code for access + refresh tokens."""
        expired = AppError(401, "Login session expired. Log in again.")
        try:
            payload = decode_mfa_token(mfa_token)
            user_id = uuid.UUID(payload["sub"])
        except (TokenError, ValueError):
            raise expired from None
        jti = str(payload["jti"])
        if await self.redis.exists(f"mfa:used:{jti}"):
            raise expired  # an mfa_token works for one successful login only

        user = await self.db.get(User, user_id)
        if user is None or not user.is_active or user.deleted_at is not None or not user.is_2fa_enabled:
            raise expired

        check = await self.check_code(user, code, stage="login", mfa_jti=jti)
        ttl = settings.MFA_TOKEN_MINUTES * 60 + 60
        if not await self.redis.set(f"mfa:used:{jti}", "1", nx=True, ex=ttl):
            await self.db.rollback()
            raise expired  # a concurrent request already used this token
        return await issue_tokens(
            self.db,
            user,
            self.client,
            details={"mfa": "recovery_code" if check.used_recovery_code else "totp"},
        )
