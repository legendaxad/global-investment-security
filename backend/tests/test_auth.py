"""End-to-end tests for the auth and user endpoints."""

from datetime import UTC, datetime, timedelta

import jwt
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.security import hash_refresh_token
from app.models import AuditEvent, AuditLog, Session, User
from tests.conftest import PASSWORD, login_user, register_user

AUTH = "/api/v1/auth"


# --- register -------------------------------------------------------------


async def test_register_success(client: AsyncClient, db: AsyncSession) -> None:
    body = await register_user(client, email="Alice@Example.COM")
    assert body["email"] == "alice@example.com"
    assert body["display_name"] == "Alice"
    assert body["language"] == "en"
    assert body["timezone"] == "Asia/Seoul"
    for secret_field in ("password", "password_hash", "totp_secret_enc"):
        assert secret_field not in body

    user = await db.scalar(select(User).where(User.email == "alice@example.com"))
    assert user is not None
    assert user.password_hash.startswith("$argon2id$")


async def test_register_duplicate_email_409(client: AsyncClient) -> None:
    await register_user(client)
    resp = await client.post(
        f"{AUTH}/register",
        json={"email": "ALICE@example.com", "password": PASSWORD, "display_name": "A2"},
    )
    assert resp.status_code == 409
    assert isinstance(resp.json()["detail"], str)


async def test_register_weak_password_422(client: AsyncClient) -> None:
    for bad in ("short", "x" * 129):
        resp = await client.post(
            f"{AUTH}/register",
            json={"email": "bob@example.com", "password": bad, "display_name": "Bob"},
        )
        assert resp.status_code == 422
        assert isinstance(resp.json()["detail"], str)


async def test_register_password_equal_to_email_422(client: AsyncClient) -> None:
    resp = await client.post(
        f"{AUTH}/register",
        json={"email": "bob12@example.com", "password": "Bob12@example.com", "display_name": "B"},
    )
    assert resp.status_code == 422


# --- login ----------------------------------------------------------------


async def test_login_success_creates_hashed_session(client: AsyncClient, db: AsyncSession) -> None:
    await register_user(client)
    tokens = await login_user(client)
    assert tokens["token_type"] == "bearer"
    assert tokens["expires_in"] == settings.ACCESS_TOKEN_MINUTES * 60
    assert tokens["access_token"] and tokens["refresh_token"]

    sessions = (await db.scalars(select(Session))).all()
    assert len(sessions) == 1
    stored = sessions[0]
    assert stored.refresh_token_hash != tokens["refresh_token"]
    assert stored.refresh_token_hash == hash_refresh_token(tokens["refresh_token"])
    assert stored.ip == "203.0.113.7"


async def test_login_wrong_password_and_unknown_email_same_401(client: AsyncClient) -> None:
    await register_user(client)
    wrong = await client.post(f"{AUTH}/login", json={"email": "alice@example.com", "password": "nope-nope-nope"})
    unknown = await client.post(f"{AUTH}/login", json={"email": "ghost@example.com", "password": PASSWORD})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json() == {"detail": "Invalid email or password"}


async def test_login_rate_limit_sixth_attempt_429(client: AsyncClient, db: AsyncSession) -> None:
    await register_user(client)
    bad = {"email": "alice@example.com", "password": "wrong-password-1"}
    for _ in range(settings.LOGIN_MAX_ATTEMPTS):
        assert (await client.post(f"{AUTH}/login", json=bad)).status_code == 401

    resp = await client.post(f"{AUTH}/login", json=bad)
    assert resp.status_code == 429
    assert int(resp.headers["Retry-After"]) > 0
    # Even the correct password is blocked while limited.
    good = await client.post(f"{AUTH}/login", json={"email": "alice@example.com", "password": PASSWORD})
    assert good.status_code == 429

    count = await db.scalar(
        select(func.count()).select_from(AuditLog).where(AuditLog.event == AuditEvent.login_rate_limited)
    )
    assert count == 2


# --- refresh / logout -----------------------------------------------------


async def test_refresh_rotates_and_old_token_fails(client: AsyncClient, db: AsyncSession) -> None:
    await register_user(client)
    first = await login_user(client)

    resp = await client.post(f"{AUTH}/refresh", json={"refresh_token": first["refresh_token"]})
    assert resp.status_code == 200
    second = resp.json()
    assert second["refresh_token"] != first["refresh_token"]
    assert second["access_token"] != first["access_token"]

    old = await db.scalar(
        select(Session).where(Session.refresh_token_hash == hash_refresh_token(first["refresh_token"]))
    )
    new = await db.scalar(
        select(Session).where(Session.refresh_token_hash == hash_refresh_token(second["refresh_token"]))
    )
    assert old is not None and new is not None
    assert old.revoked_at is not None
    assert old.replaced_by_id == new.id

    again = await client.post(f"{AUTH}/refresh", json={"refresh_token": first["refresh_token"]})
    assert again.status_code == 401


async def test_refresh_reuse_revokes_all_sessions(client: AsyncClient, db: AsyncSession) -> None:
    await register_user(client)
    other_device = await login_user(client)
    first = await login_user(client)
    rotated = (await client.post(f"{AUTH}/refresh", json={"refresh_token": first["refresh_token"]})).json()

    # An attacker replays the old token.
    resp = await client.post(f"{AUTH}/refresh", json={"refresh_token": first["refresh_token"]})
    assert resp.status_code == 401

    active = await db.scalar(
        select(func.count()).select_from(Session).where(Session.revoked_at.is_(None))
    )
    assert active == 0
    for token in (rotated["refresh_token"], other_device["refresh_token"]):
        r = await client.post(f"{AUTH}/refresh", json={"refresh_token": token})
        assert r.status_code == 401

    reuse = await db.scalar(
        select(func.count()).select_from(AuditLog).where(AuditLog.event == AuditEvent.refresh_reuse_detected)
    )
    assert reuse >= 1


async def test_logout_revokes_session(client: AsyncClient, db: AsyncSession) -> None:
    await register_user(client)
    tokens = await login_user(client)

    resp = await client.post(f"{AUTH}/logout", json={"refresh_token": tokens["refresh_token"]})
    assert resp.status_code == 204

    session = await db.scalar(select(Session))
    assert session is not None and session.revoked_at is not None

    after = await client.post(f"{AUTH}/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert after.status_code == 401


# --- /users/me ------------------------------------------------------------


async def test_me_with_valid_token(client: AsyncClient) -> None:
    await register_user(client)
    tokens = await login_user(client)
    resp = await client.get(
        "/api/v1/users/me", headers={"Authorization": f"Bearer {tokens['access_token']}"}
    )
    assert resp.status_code == 200
    assert resp.json()["email"] == "alice@example.com"
    assert "password_hash" not in resp.json()


async def test_me_without_token_401(client: AsyncClient) -> None:
    resp = await client.get("/api/v1/users/me")
    assert resp.status_code == 401
    assert "detail" in resp.json()


async def test_me_with_expired_token_401(client: AsyncClient) -> None:
    user = await register_user(client)
    past = datetime.now(UTC) - timedelta(hours=1)
    expired = jwt.encode(
        {"sub": user["id"], "iat": past, "exp": past + timedelta(minutes=15), "type": "access", "jti": "x"},
        settings.JWT_SECRET,
        algorithm=settings.JWT_ALGORITHM,
    )
    resp = await client.get("/api/v1/users/me", headers={"Authorization": f"Bearer {expired}"})
    assert resp.status_code == 401


async def test_me_rejects_deleted_user(client: AsyncClient, db: AsyncSession) -> None:
    await register_user(client)
    tokens = await login_user(client)
    user = await db.scalar(select(User))
    assert user is not None
    user.deleted_at = datetime.now(UTC)
    await db.commit()
    resp = await client.get(
        "/api/v1/users/me", headers={"Authorization": f"Bearer {tokens['access_token']}"}
    )
    assert resp.status_code == 401


# --- audit ----------------------------------------------------------------


async def test_audit_logs_written(client: AsyncClient, db: AsyncSession) -> None:
    await register_user(client)
    await login_user(client)
    await client.post(f"{AUTH}/login", json={"email": "alice@example.com", "password": "wrong-password-1"})

    events = (await db.scalars(select(AuditLog.event))).all()
    assert AuditEvent.register in events
    assert AuditEvent.login_success in events
    assert AuditEvent.login_failed in events

    for row in (await db.scalars(select(AuditLog))).all():
        assert PASSWORD not in str(row.details or "")
        assert "wrong-password-1" not in str(row.details or "")


async def test_login_per_ip_limit_is_separate(client: AsyncClient) -> None:
    """Failures spread over many emails hit the per-ip limit (20), not the per-email one (5)."""
    per_ip = settings.LOGIN_MAX_ATTEMPTS_PER_IP
    assert per_ip > settings.LOGIN_MAX_ATTEMPTS
    for i in range(per_ip):
        email = f"user{i % 10}@example.com"  # 10 emails x 2 failures: under the per-email limit
        resp = await client.post(f"{AUTH}/login", json={"email": email, "password": "wrong-password-1"})
        assert resp.status_code == 401, (i, resp.status_code)

    resp = await client.post(f"{AUTH}/login", json={"email": "fresh@example.com", "password": "wrong-password-1"})
    assert resp.status_code == 429
    assert int(resp.headers["Retry-After"]) > 0


async def test_reusing_a_logged_out_token_does_not_revoke_other_sessions(client: AsyncClient) -> None:
    """Only a token that was already rotated means theft; a logged-out token is just stale."""
    await register_user(client)
    phone, laptop = await login_user(client), await login_user(client)
    await client.post(f"{AUTH}/logout", json={"refresh_token": phone["refresh_token"]})
    assert (await client.post(f"{AUTH}/refresh", json={"refresh_token": phone["refresh_token"]})).status_code == 401
    assert (await client.post(f"{AUTH}/refresh", json={"refresh_token": laptop["refresh_token"]})).status_code == 200
