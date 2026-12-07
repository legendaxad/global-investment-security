"""Password hashing, access-token JWTs and opaque refresh tokens."""

import hashlib
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from app.core.config import settings

ACCESS_TOKEN_TYPE = "access"
MFA_TOKEN_TYPE = "mfa"

# argon2-cffi defaults to Argon2id with RFC 9106 "low memory" parameters.
_hasher = PasswordHasher()

# Used when the user does not exist, so a failed login costs the same time either way.
DUMMY_PASSWORD_HASH = _hasher.hash(secrets.token_urlsafe(32))


class TokenError(Exception):
    """Raised when an access token is invalid, expired or of the wrong type."""


def hash_password(password: str) -> str:
    """Hash a password with Argon2id."""
    return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    """Return True if the password matches the hash."""
    try:
        return _hasher.verify(password_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def password_needs_rehash(password_hash: str) -> bool:
    """Return True if the hash was made with outdated Argon2 parameters."""
    return _hasher.check_needs_rehash(password_hash)


def _create_token(subject: str, token_type: str, minutes: int, extra: dict[str, Any] | None = None) -> str:
    """Sign a JWT with the standard claims plus `type`."""
    now = datetime.now(UTC)
    payload: dict[str, Any] = {
        "sub": subject,
        "iat": now,
        "exp": now + timedelta(minutes=minutes),
        "type": token_type,
        "jti": uuid.uuid4().hex,
        **(extra or {}),
    }
    return jwt.encode(payload, settings.JWT_SECRET, algorithm=settings.JWT_ALGORITHM)


def create_access_token(
    subject: str, expires_minutes: int | None = None, session_id: str | None = None
) -> str:
    """Create a short-lived access JWT. `sid` names the session it was issued for."""
    minutes = settings.ACCESS_TOKEN_MINUTES if expires_minutes is None else expires_minutes
    return _create_token(subject, ACCESS_TOKEN_TYPE, minutes, {"sid": session_id} if session_id else None)


def create_mfa_token(subject: str, expires_minutes: int | None = None) -> str:
    """Create the short-lived token that proves the password step of a 2FA login."""
    minutes = settings.MFA_TOKEN_MINUTES if expires_minutes is None else expires_minutes
    return _create_token(subject, MFA_TOKEN_TYPE, minutes)


def decode_token(token: str, expected_type: str) -> dict[str, Any]:
    """Decode and validate a JWT of the expected type, or raise TokenError."""
    try:
        payload = jwt.decode(
            token,
            settings.JWT_SECRET,
            algorithms=[settings.JWT_ALGORITHM],
            options={"require": ["sub", "exp", "iat", "type", "jti"]},
        )
    except jwt.PyJWTError as exc:
        raise TokenError(str(exc)) from exc
    if payload.get("type") != expected_type:
        raise TokenError("Wrong token type")
    return payload


def decode_access_token(token: str) -> dict[str, Any]:
    """Decode an access JWT (an mfa token is rejected), or raise TokenError."""
    return decode_token(token, ACCESS_TOKEN_TYPE)


def decode_mfa_token(token: str) -> dict[str, Any]:
    """Decode an mfa JWT (an access token is rejected), or raise TokenError."""
    return decode_token(token, MFA_TOKEN_TYPE)


def generate_refresh_token() -> str:
    """Create an opaque random refresh token (never a JWT)."""
    return secrets.token_urlsafe(48)


def hash_refresh_token(token: str) -> str:
    """Return the SHA-256 hex digest of a refresh token, which is what we store."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()
