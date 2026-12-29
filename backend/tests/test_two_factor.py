"""TOTP two-factor authentication: setup, verify, login flow, replay, recovery codes, limits."""

import re
from types import SimpleNamespace

import pyotp
import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.security import create_access_token, create_mfa_token
from app.models import AuditEvent, AuditLog, RecoveryCode, Session, User
from app.services import two_factor
from app.services.two_factor import decrypt_secret
from tests.conftest import PASSWORD, login_user, register_user

AUTH = "/api/v1/auth"
EMAIL = "alice@example.com"
RECOVERY_FORMAT = re.compile(r"^[A-Z2-9]{4}-[A-Z2-9]{4}$")


# The middle of a 30-second TOTP step. The tests and the server read this one clock, so a
# test can't build a code in one step while the server checks it in the next (that made
# code_at(secret, -1) fall outside the window now and then, and failed CI on Dec 28).
FROZEN_NOW = 1_800_000_015.0


@pytest.fixture(autouse=True)
def frozen_totp_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(two_factor, "time", SimpleNamespace(time=lambda: FROZEN_NOW))


def code_at(secret: str, steps_ahead: int = 0) -> str:
    """A TOTP code for the current step + steps_ahead (valid_window=1 accepts +-1)."""
    return pyotp.TOTP(secret).at(FROZEN_NOW + 30 * steps_ahead)


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def enable_2fa(client: AsyncClient) -> tuple[dict[str, str], str, list[str]]:
    """Register, log in, set up and verify 2FA. Returns (auth headers, secret, recovery codes)."""
    await register_user(client)
    tokens = await login_user(client)
    headers = bearer(tokens["access_token"])
    setup = (await client.post(f"{AUTH}/2fa/setup", headers=headers)).json()
    resp = await client.post(f"{AUTH}/2fa/verify", json={"code": code_at(setup["secret"], -1)}, headers=headers)
    assert resp.status_code == 200, resp.text
    return headers, setup["secret"], resp.json()["recovery_codes"]


async def mfa_token(client: AsyncClient) -> str:
    resp = await client.post(f"{AUTH}/login", json={"email": EMAIL, "password": PASSWORD})
    assert resp.status_code == 200 and resp.json()["mfa_required"] is True, resp.text
    return resp.json()["mfa_token"]


async def events(db: AsyncSession, event: AuditEvent) -> int:
    return await db.scalar(select(func.count()).select_from(AuditLog).where(AuditLog.event == event)) or 0


# --- setup and verify --------------------------------------------------------------


async def test_setup_and_verify(client: AsyncClient, db: AsyncSession) -> None:
    await register_user(client)
    headers = bearer((await login_user(client))["access_token"])

    setup = (await client.post(f"{AUTH}/2fa/setup", headers=headers)).json()
    assert setup["otpauth_uri"].startswith("otpauth://totp/")
    assert "issuer=Global%20Investment%20%26%20Security" in setup["otpauth_uri"]
    secret = setup["secret"]

    user = await db.scalar(select(User))
    assert user is not None and user.is_2fa_enabled is False
    assert user.totp_secret_enc is not None and secret.encode() not in user.totp_secret_enc  # encrypted
    assert decrypt_secret(user.totp_secret_enc) == secret

    resp = await client.post(f"{AUTH}/2fa/verify", json={"code": code_at(secret)}, headers=headers)
    assert resp.status_code == 200
    codes = resp.json()["recovery_codes"]
    assert len(codes) == 10 == len(set(codes)) and all(RECOVERY_FORMAT.match(c) for c in codes)

    db.expire_all()
    user = await db.scalar(select(User))
    assert user is not None and user.is_2fa_enabled is True
    stored = list(await db.scalars(select(RecoveryCode.code_hash)))
    assert len(stored) == 10
    assert all(h.startswith("$argon2id$") for h in stored) and not set(codes) & set(stored)
    assert await events(db, AuditEvent.two_fa_setup_started) == 1
    assert await events(db, AuditEvent.two_fa_enabled) == 1

    # Already enabled: setup and verify are refused.
    assert (await client.post(f"{AUTH}/2fa/setup", headers=headers)).status_code == 409


async def test_verify_wrong_code(client: AsyncClient, db: AsyncSession) -> None:
    await register_user(client)
    headers = bearer((await login_user(client))["access_token"])
    assert (await client.post(f"{AUTH}/2fa/verify", json={"code": "123456"}, headers=headers)).status_code == 400
    await client.post(f"{AUTH}/2fa/setup", headers=headers)
    assert (await client.post(f"{AUTH}/2fa/verify", json={"code": "000000"}, headers=headers)).status_code == 401
    assert await events(db, AuditEvent.two_fa_failed) == 1


async def test_setup_without_encryption_key_is_503(
    client: AsyncClient, auth_headers: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "TOTP_ENCRYPTION_KEY", None)
    resp = await client.post(f"{AUTH}/2fa/setup", headers=auth_headers)
    assert resp.status_code == 503


# --- login flow --------------------------------------------------------------------


async def test_login_requires_second_step(client: AsyncClient, db: AsyncSession) -> None:
    _, secret, _ = await enable_2fa(client)
    sessions_before = await db.scalar(select(func.count()).select_from(Session))

    resp = await client.post(f"{AUTH}/login", json={"email": EMAIL, "password": PASSWORD})
    body = resp.json()
    assert resp.status_code == 200 and body["mfa_required"] is True and body["mfa_token"]
    assert "access_token" not in body and "refresh_token" not in body
    assert await db.scalar(select(func.count()).select_from(Session)) == sessions_before  # no session yet

    resp = await client.post(f"{AUTH}/2fa/login", json={"mfa_token": body["mfa_token"], "code": code_at(secret)})
    assert resp.status_code == 200, resp.text
    tokens = resp.json()
    assert tokens["access_token"] and tokens["refresh_token"]
    me = await client.get("/api/v1/users/me", headers=bearer(tokens["access_token"]))
    assert me.status_code == 200 and me.json()["is_2fa_enabled"] is True


async def test_wrong_code_is_401_and_audited(client: AsyncClient, db: AsyncSession) -> None:
    await enable_2fa(client)
    token = await mfa_token(client)
    resp = await client.post(f"{AUTH}/2fa/login", json={"mfa_token": token, "code": "000000"})
    assert resp.status_code == 401 and resp.json() == {"detail": "Invalid code"}
    assert await events(db, AuditEvent.two_fa_failed) == 1


async def test_same_code_cannot_be_used_twice(client: AsyncClient) -> None:
    _, secret, _ = await enable_2fa(client)
    code = code_at(secret, 1)
    first = await client.post(f"{AUTH}/2fa/login", json={"mfa_token": await mfa_token(client), "code": code})
    assert first.status_code == 200
    replay = await client.post(f"{AUTH}/2fa/login", json={"mfa_token": await mfa_token(client), "code": code})
    assert replay.status_code == 401
    # An older code (from before the used step) is rejected too.
    older = await client.post(f"{AUTH}/2fa/login", json={"mfa_token": await mfa_token(client), "code": code_at(secret)})
    assert older.status_code == 401


async def test_mfa_token_is_single_use(client: AsyncClient) -> None:
    _, secret, _ = await enable_2fa(client)
    token = await mfa_token(client)
    assert (await client.post(f"{AUTH}/2fa/login", json={"mfa_token": token, "code": code_at(secret)})).status_code == 200
    again = await client.post(f"{AUTH}/2fa/login", json={"mfa_token": token, "code": code_at(secret, 1)})
    assert again.status_code == 401


async def test_recovery_code_works_once(client: AsyncClient, db: AsyncSession) -> None:
    _, _, codes = await enable_2fa(client)
    code = codes[3].lower().replace("-", "")  # case and dash don't matter
    resp = await client.post(f"{AUTH}/2fa/login", json={"mfa_token": await mfa_token(client), "code": code})
    assert resp.status_code == 200
    assert await events(db, AuditEvent.recovery_code_used) == 1
    used = await db.scalar(select(func.count()).select_from(RecoveryCode).where(RecoveryCode.used_at.is_not(None)))
    assert used == 1

    again = await client.post(f"{AUTH}/2fa/login", json={"mfa_token": await mfa_token(client), "code": codes[3]})
    assert again.status_code == 401


async def test_token_types_are_not_interchangeable(client: AsyncClient) -> None:
    headers, secret, _ = await enable_2fa(client)
    token = await mfa_token(client)
    # An mfa_token is not an access token.
    assert (await client.get("/api/v1/users/me", headers=bearer(token))).status_code == 401

    user_id = (await client.get("/api/v1/users/me", headers=headers)).json()["id"]
    # An access token is not an mfa_token.
    access = create_access_token(user_id)
    resp = await client.post(f"{AUTH}/2fa/login", json={"mfa_token": access, "code": code_at(secret)})
    assert resp.status_code == 401
    # An expired mfa_token is rejected.
    expired = create_mfa_token(user_id, expires_minutes=-1)
    resp = await client.post(f"{AUTH}/2fa/login", json={"mfa_token": expired, "code": code_at(secret)})
    assert resp.status_code == 401


async def test_code_attempts_are_rate_limited(client: AsyncClient) -> None:
    _, secret, _ = await enable_2fa(client)
    token = await mfa_token(client)
    for _ in range(settings.MFA_MAX_ATTEMPTS_PER_TOKEN):
        assert (await client.post(f"{AUTH}/2fa/login", json={"mfa_token": token, "code": "000000"})).status_code == 401
    resp = await client.post(f"{AUTH}/2fa/login", json={"mfa_token": token, "code": code_at(secret)})
    assert resp.status_code == 429 and int(resp.headers["Retry-After"]) > 0

    # Per user: 5 more failures on a new token reach 10, then even a new token is blocked.
    token2 = await mfa_token(client)
    for _ in range(settings.MFA_MAX_ATTEMPTS_PER_USER - settings.MFA_MAX_ATTEMPTS_PER_TOKEN):
        await client.post(f"{AUTH}/2fa/login", json={"mfa_token": token2, "code": "000000"})
    token3 = await mfa_token(client)
    resp = await client.post(f"{AUTH}/2fa/login", json={"mfa_token": token3, "code": code_at(secret)})
    assert resp.status_code == 429


# --- disable and regenerate ------------------------------------------------------------


async def test_disable_needs_password_and_code_and_revokes_other_sessions(
    client: AsyncClient, db: AsyncSession
) -> None:
    await register_user(client)
    other = await login_user(client)  # e.g. a phone
    current = await login_user(client)  # this browser
    headers = bearer(current["access_token"])
    secret = (await client.post(f"{AUTH}/2fa/setup", headers=headers)).json()["secret"]
    verify = await client.post(f"{AUTH}/2fa/verify", json={"code": code_at(secret, -1)}, headers=headers)
    assert verify.status_code == 200, verify.text

    bad_pw = await client.post(f"{AUTH}/2fa/disable", json={"password": "wrong-password!", "code": code_at(secret)}, headers=headers)
    assert bad_pw.status_code == 401
    bad_code = await client.post(f"{AUTH}/2fa/disable", json={"password": PASSWORD, "code": "000000"}, headers=headers)
    assert bad_code.status_code == 401

    resp = await client.post(f"{AUTH}/2fa/disable", json={"password": PASSWORD, "code": code_at(secret)}, headers=headers)
    assert resp.status_code == 204

    db.expire_all()
    user = await db.scalar(select(User))
    assert user is not None and user.is_2fa_enabled is False and user.totp_secret_enc is None
    assert await db.scalar(select(func.count()).select_from(RecoveryCode)) == 0
    assert await events(db, AuditEvent.two_fa_disabled) == 1

    # The other device is logged out; this one keeps working.
    assert (await client.post(f"{AUTH}/refresh", json={"refresh_token": other["refresh_token"]})).status_code == 401
    assert (await client.post(f"{AUTH}/refresh", json={"refresh_token": current["refresh_token"]})).status_code == 200
    # Plain password login works again.
    assert "access_token" in (await client.post(f"{AUTH}/login", json={"email": EMAIL, "password": PASSWORD})).json()


async def test_disable_with_recovery_code(client: AsyncClient) -> None:
    headers, _, codes = await enable_2fa(client)
    resp = await client.post(f"{AUTH}/2fa/disable", json={"password": PASSWORD, "code": codes[0]}, headers=headers)
    assert resp.status_code == 204


async def test_regenerate_recovery_codes(client: AsyncClient) -> None:
    headers, secret, old = await enable_2fa(client)
    resp = await client.post(
        f"{AUTH}/2fa/recovery-codes/regenerate", json={"password": PASSWORD, "code": code_at(secret)}, headers=headers
    )
    assert resp.status_code == 200
    new = resp.json()["recovery_codes"]
    assert len(new) == 10 and not set(new) & set(old)

    stale = await client.post(f"{AUTH}/2fa/login", json={"mfa_token": await mfa_token(client), "code": old[0]})
    assert stale.status_code == 401
    fresh = await client.post(f"{AUTH}/2fa/login", json={"mfa_token": await mfa_token(client), "code": new[0]})
    assert fresh.status_code == 200
