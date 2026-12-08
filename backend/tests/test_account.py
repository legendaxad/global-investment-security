"""Deleting an account; purging old security records; Sentry scrubbing; JSON logs."""

import json
import logging
from datetime import timedelta

import pyotp
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.observability import FILTERED, AccessLogFilter, JsonFormatter, before_send
from app.models.base import utcnow
from app.models.features import Alert, Notification, NotificationChannel, Watchlist
from app.models.user import AuditEvent, AuditLog, RecoveryCode, Session, User
from app.services.account import purge_old_records
from tests.conftest import PASSWORD, login_user, register_user

DELETE = "/api/v1/users/me/delete"


async def _user(db: AsyncSession, email: str = "alice@example.com") -> User:
    user = await db.scalar(select(User).where(User.email == email))
    assert user is not None
    return user


async def test_delete_account_removes_personal_data(client: AsyncClient, auth_headers: dict[str, str], db: AsyncSession) -> None:
    user = await _user(db)
    user_id = user.id
    user.telegram_id = 4242
    db.add(Notification(user_id=user_id, channel=NotificationChannel.telegram, message="x"))
    await db.commit()
    await client.post("/api/v1/alerts", headers=auth_headers, json={"symbol": "ZZZZ", "condition": "price_above", "threshold": "1"})

    assert (await client.post(DELETE, headers=auth_headers, json={"password": "wrong-password"})).status_code == 401
    resp = await client.post(DELETE, headers=auth_headers, json={"password": PASSWORD})
    assert resp.status_code == 204

    db.expire_all()
    row = await db.get(User, user_id)
    assert row is not None
    assert row.deleted_at is not None and not row.is_active
    assert row.email == f"deleted-{user_id}@deleted.invalid" and row.display_name == "Deleted user"
    assert row.telegram_id is None and row.totp_secret_enc is None
    for model in (Watchlist, Alert, Notification, RecoveryCode):
        assert await db.scalar(select(func.count()).select_from(model).where(model.user_id == user_id)) == 0
    assert await db.scalar(select(func.count()).select_from(Session).where(Session.user_id == user_id, Session.revoked_at.is_(None))) == 0
    assert await db.scalar(select(AuditLog.event).where(AuditLog.event == AuditEvent.account_deleted))

    # The old access token stops working at once; the email can be used again.
    assert (await client.get("/api/v1/users/me", headers=auth_headers)).status_code == 401
    assert (await client.post("/api/v1/auth/login", json={"email": "alice@example.com", "password": PASSWORD})).status_code == 401
    await register_user(client, "alice@example.com")


async def test_delete_with_2fa_needs_a_code(client: AsyncClient, auth_headers: dict[str, str], db: AsyncSession) -> None:
    secret = (await client.post("/api/v1/auth/2fa/setup", headers=auth_headers)).json()["secret"]
    code = pyotp.TOTP(secret).now()
    assert (await client.post("/api/v1/auth/2fa/verify", headers=auth_headers, json={"code": code})).status_code == 200
    resp = await client.post(DELETE, headers=auth_headers, json={"password": PASSWORD})
    assert resp.status_code == 422 and resp.json()["code"] == "code_required"
    assert (await client.post(DELETE, headers=auth_headers, json={"password": PASSWORD, "code": "000000"})).status_code == 401
    recovery = (await client.post("/api/v1/auth/2fa/recovery-codes/regenerate", headers=auth_headers,
                                  json={"password": PASSWORD, "code": "ZZZZ-ZZZZ"})).status_code
    assert recovery == 401  # (just showing a bad code is rejected; use a real one below)
    # Use a fresh TOTP step: the setup code's step is already used.
    later = pyotp.TOTP(secret).at(utcnow() + timedelta(seconds=30))
    assert (await client.post(DELETE, headers=auth_headers, json={"password": PASSWORD, "code": later})).status_code == 204


async def test_delete_validation(client: AsyncClient, auth_headers: dict[str, str]) -> None:
    assert (await client.post(DELETE, headers=auth_headers, json={})).status_code == 422
    assert (await client.post(DELETE, headers=auth_headers, json={"password": PASSWORD, "extra": 1})).status_code == 422
    assert (await client.post(DELETE, json={"password": PASSWORD})).status_code == 401


async def test_purge_old_records(client: AsyncClient, db: AsyncSession) -> None:
    await register_user(client)
    await login_user(client)
    old = utcnow() - timedelta(days=400)
    db.add(AuditLog(event=AuditEvent.login_failed, created_at=old))
    await db.commit()
    session = await db.scalar(select(Session))
    session.revoked_at = utcnow() - timedelta(days=40)  # type: ignore[union-attr]
    await db.commit()
    before = await db.scalar(select(func.count()).select_from(AuditLog))
    audits, sessions = await purge_old_records(db)
    assert (audits, sessions) == (1, 1)
    assert await db.scalar(select(func.count()).select_from(AuditLog)) == before - 1


def test_sentry_events_are_scrubbed() -> None:
    event = {
        "request": {
            "headers": {"Authorization": "Bearer eyJabc", "Cookie": "gis_at=x", "User-Agent": "ua", "X-Bot-Secret": "s"},
            "cookies": {"gis_at": "x"},
            "data": {"password": "hunter2"},
            "query_string": "token=abc",
        },
        "user": {"ip_address": "1.2.3.4"},
        "extra": {"refresh_token": "r", "nested": [{"mfa_token": "m"}, ["Set-Cookie", "a=b"]], "symbol": "AAPL"},
        "breadcrumbs": {"values": [{"data": {"api_key": "k", "url": "/x"}}]},
    }
    out = before_send(event, {})
    text = json.dumps(out)
    for secret in ("eyJabc", "gis_at=x", "hunter2", "token=abc", "1.2.3.4", '"r"', '"m"', "a=b", '"k"', '"s"'):
        assert secret not in text, secret
    assert out["request"]["headers"]["User-Agent"] == "ua"
    assert out["extra"]["symbol"] == "AAPL"
    assert out["request"]["headers"]["Authorization"] == FILTERED


def test_json_log_lines() -> None:
    record = logging.LogRecord("app.x", logging.INFO, __file__, 1, "hello %s", ("world",), None)
    line = json.loads(JsonFormatter().format(record))
    assert line["message"] == "hello world" and line["level"] == "INFO" and line["logger"] == "app.x"


def test_access_log_lines_have_no_query_string() -> None:
    record = logging.LogRecord(
        "uvicorn.access", logging.INFO, __file__, 1, '%s - "%s %s HTTP/%s" %d',
        ("172.30.1.10:5000", "GET", "/api/v1/stocks/search?q=apple&code=123456", "1.1", 200), None,
    )
    assert AccessLogFilter().filter(record)
    assert record.getMessage() == '172.30.1.10:5000 - "GET /api/v1/stocks/search HTTP/1.1" 200'
