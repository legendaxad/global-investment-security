"""Unit tests for app.core.security."""

from datetime import UTC, datetime, timedelta

import jwt
import pytest

from app.core.config import settings
from app.core.security import (
    TokenError,
    create_access_token,
    decode_access_token,
    generate_refresh_token,
    hash_password,
    hash_refresh_token,
    password_needs_rehash,
    verify_password,
)


def test_hash_and_verify_password() -> None:
    hashed = hash_password("a long enough password")
    assert hashed.startswith("$argon2id$")
    assert verify_password(hashed, "a long enough password")
    assert not verify_password(hashed, "wrong password!!")
    assert not verify_password("not-a-hash", "anything")
    assert not password_needs_rehash(hashed)


def test_access_token_roundtrip() -> None:
    token = create_access_token("user-123")
    payload = decode_access_token(token)
    assert payload["sub"] == "user-123"
    assert payload["type"] == "access"
    assert {"exp", "iat", "jti"} <= payload.keys()


def test_decode_rejects_wrong_type() -> None:
    now = datetime.now(UTC)
    token = jwt.encode(
        {"sub": "u", "iat": now, "exp": now + timedelta(minutes=5), "type": "refresh", "jti": "j"},
        settings.JWT_SECRET,
        algorithm=settings.JWT_ALGORITHM,
    )
    with pytest.raises(TokenError):
        decode_access_token(token)


def test_decode_rejects_expired() -> None:
    token = create_access_token("u", expires_minutes=-1)
    with pytest.raises(TokenError):
        decode_access_token(token)


def test_decode_rejects_bad_signature() -> None:
    now = datetime.now(UTC)
    token = jwt.encode(
        {"sub": "u", "iat": now, "exp": now + timedelta(minutes=5), "type": "access", "jti": "j"},
        "another-secret-that-is-at-least-32-chars",
        algorithm="HS256",
    )
    with pytest.raises(TokenError):
        decode_access_token(token)


def test_refresh_token_is_opaque_and_hashed() -> None:
    token = generate_refresh_token()
    assert len(token) >= 60 and token.count(".") == 0  # not a JWT
    digest = hash_refresh_token(token)
    assert len(digest) == 64 and digest != token
    assert hash_refresh_token(token) == digest


@pytest.mark.parametrize("secret", ["change-me", "too-short-secret"])
def test_production_refuses_weak_jwt_secret(secret: str) -> None:
    from pydantic import ValidationError

    from app.core.config import Settings

    key = "dGVzdC1vbmx5LWZlcm5ldC1rZXktMzItYnl0ZXMhISE="
    with pytest.raises(ValidationError):
        Settings(ENV="production", JWT_SECRET=secret, TOTP_ENCRYPTION_KEY=key, _env_file=None)
    # A long random secret is accepted.
    Settings(ENV="production", JWT_SECRET="x" * 40, TOTP_ENCRYPTION_KEY=key, _env_file=None)


def test_production_requires_valid_totp_key() -> None:
    from pydantic import ValidationError

    from app.core.config import Settings

    with pytest.raises(ValidationError, match="TOTP_ENCRYPTION_KEY must be set"):
        Settings(ENV="production", JWT_SECRET="x" * 40, TOTP_ENCRYPTION_KEY="", _env_file=None)
    with pytest.raises(ValidationError, match="not a valid Fernet key"):
        Settings(ENV="development", TOTP_ENCRYPTION_KEY="not-a-fernet-key", _env_file=None)


def test_mfa_and_access_tokens_are_not_interchangeable() -> None:
    from app.core.security import create_mfa_token, decode_mfa_token

    mfa, access = create_mfa_token("u"), create_access_token("u", session_id="s1")
    assert decode_mfa_token(mfa)["type"] == "mfa"
    assert decode_access_token(access)["sid"] == "s1"
    with pytest.raises(TokenError):
        decode_access_token(mfa)
    with pytest.raises(TokenError):
        decode_mfa_token(access)
    with pytest.raises(TokenError):
        decode_mfa_token(create_mfa_token("u", expires_minutes=-1))
