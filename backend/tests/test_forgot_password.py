"""Self-service "Forgot password?": the link goes only to the linked Telegram chat, no account
enumeration, rate limits, CAPTCHA, single use, 15 minutes, sessions ended, superadmin told."""

import json
from datetime import timedelta
from typing import Any

import fakeredis
import httpx
import pytest
import respx
from httpx import AsyncClient
from pydantic import SecretStr
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import settings
from app.models import AuditEvent, AuditLog, PasswordResetToken, Session, User
from app.models.base import utcnow
from app.services import admin_notify, forgot_password
from app.services.telegram_sender import SendOutcome, SendResult
from tests.conftest import login_user, register_user

AUTH = "/api/v1/auth"
BOT_SECRET = "test-bot-secret-that-is-at-least-32-chars"
NEW_PASSWORD = "a brand new passphrase"
TELEGRAM_ID = 777


class FakeSender:
    def __init__(self, result: SendResult = SendResult.sent) -> None:
        self.sent: list[tuple[int, str]] = []
        self.result = result

    async def send_message(self, chat_id: int, text: str, reply_markup: Any = None) -> SendOutcome:
        if self.result is SendResult.sent:
            self.sent.append((chat_id, text))
        return SendOutcome(self.result)


async def link(db: AsyncSession, email: str = "alice@example.com", telegram_id: int = TELEGRAM_ID) -> None:
    await db.execute(update(User).where(User.email == email).values(telegram_id=telegram_id))
    await db.commit()


async def tokens(db: AsyncSession) -> list[PasswordResetToken]:
    db.expire_all()
    return list((await db.scalars(select(PasswordResetToken))).all())


async def forgot(client: AsyncClient, email: str = "alice@example.com", **extra: Any) -> httpx.Response:
    return await client.post(f"{AUTH}/forgot-password", json={"email": email, **extra})


def link_from(text: str) -> str:
    return next(word for word in text.split() if "/reset-password#token=" in word)


@pytest.fixture(autouse=True)
def _limits(monkeypatch: pytest.MonkeyPatch) -> None:
    """The production defaults, whatever a local .env says."""
    monkeypatch.setattr(settings, "FORGOT_PASSWORD_MINUTES", 15)
    monkeypatch.setattr(settings, "FORGOT_PASSWORD_PER_IP_PER_HOUR", 5)
    monkeypatch.setattr(settings, "FORGOT_PASSWORD_PER_EMAIL_PER_HOUR", 3)


@pytest.fixture
async def alice(client: AsyncClient, db: AsyncSession) -> None:
    await register_user(client)


async def test_same_answer_for_every_email(client: AsyncClient, db: AsyncSession, alice: None) -> None:
    await register_user(client, email="nolink@example.com")
    await link(db)
    answers = [await forgot(client, email) for email in ("alice@example.com", "nolink@example.com", "ghost@example.com")]
    assert {r.status_code for r in answers} == {202}
    assert len({r.text for r in answers}) == 1  # identical bodies
    assert "Telegram" in answers[0].json()["detail"]
    rows = await tokens(db)
    assert len(rows) == 1 and rows[0].created_by_user_id is None
    assert timedelta(minutes=14) < rows[0].expires_at.replace(tzinfo=None) - utcnow().replace(tzinfo=None) <= timedelta(minutes=15)
    audits = (await db.scalars(select(AuditLog).where(AuditLog.event == AuditEvent.forgot_password_requested))).all()
    reasons = sorted(str(a.details.get("reason")) for a in audits)
    assert reasons == ["None", "no_account", "telegram_not_linked"]
    assert all("ghost" not in json.dumps(a.details) for a in audits)  # unknown emails are not stored


async def test_link_is_delivered_to_the_linked_chat_only(
    client: AsyncClient, db: AsyncSession, redis: fakeredis.FakeAsyncRedis,
    session_factory: async_sessionmaker[AsyncSession], alice: None,
) -> None:
    await link(db)
    await db.execute(update(User).values(language="ru"))
    await db.commit()
    await forgot(client, "ALICE@example.com")
    # Not in the notifications table, and not sent by the API itself: the worker sends it.
    assert await redis.llen(forgot_password.OUTBOX) == 1
    sender = FakeSender()
    assert await forgot_password.deliver(session_factory, redis, sender) == 1  # type: ignore[arg-type]
    (chat, text), = sender.sent
    assert chat == TELEGRAM_ID and "Сброс пароля" in text and "/reset-password#token=" in text
    assert await redis.llen(forgot_password.OUTBOX) == 0
    assert await forgot_password.deliver(session_factory, redis, sender) == 0  # sent once


async def test_reset_with_the_link_ends_sessions_and_tells_the_superadmin(
    client: AsyncClient, db: AsyncSession, redis: fakeredis.FakeAsyncRedis,
    session_factory: async_sessionmaker[AsyncSession], alice: None,
) -> None:
    await link(db)
    old = await login_user(client)
    await forgot(client)
    sender = FakeSender()
    await forgot_password.deliver(session_factory, redis, sender)  # type: ignore[arg-type]
    token = link_from(sender.sent[0][1]).split("#token=")[1]

    resp = await client.post(f"{AUTH}/password-reset", json={"token": token, "password": NEW_PASSWORD})
    assert resp.status_code == 204, resp.text
    again = await client.post(f"{AUTH}/password-reset", json={"token": token, "password": NEW_PASSWORD + "x"})
    assert again.status_code == 400 and again.json()["code"] == "reset_invalid"  # single use
    assert (await client.post(f"{AUTH}/refresh", json={"refresh_token": old["refresh_token"]})).status_code == 401
    db.expire_all()
    assert await db.scalar(select(func.count()).select_from(Session).where(Session.revoked_at.is_(None))) == 0
    await login_user(client, password=NEW_PASSWORD)
    audit = (await db.scalars(select(AuditLog).where(AuditLog.event == AuditEvent.password_reset))).one()
    assert audit.details["via"] == "forgot_password"
    messages = [json.loads(raw)["text"] for raw in await redis.lrange(admin_notify.OUTBOX, 0, -1)]
    assert any("Password reset" in m and "alice@example.com" in m and "Forgot password" in m for m in messages)


async def test_link_expires_after_15_minutes_and_a_new_one_cancels_the_old(
    client: AsyncClient, db: AsyncSession, redis: fakeredis.FakeAsyncRedis,
    session_factory: async_sessionmaker[AsyncSession], alice: None,
) -> None:
    await link(db)
    await forgot(client)
    await forgot(client)
    sender = FakeSender()
    await forgot_password.deliver(session_factory, redis, sender)  # type: ignore[arg-type]
    first, second = (link_from(t).split("#token=")[1] for _, t in sender.sent)
    resp = await client.post(f"{AUTH}/password-reset", json={"token": first, "password": NEW_PASSWORD})
    assert resp.status_code == 400  # replaced by the second link
    await db.execute(update(PasswordResetToken).values(expires_at=utcnow() - timedelta(seconds=1)))
    await db.commit()
    resp = await client.post(f"{AUTH}/password-reset", json={"token": second, "password": NEW_PASSWORD})
    assert resp.status_code == 400  # expired


async def test_rate_limits(client: AsyncClient, db: AsyncSession, alice: None, monkeypatch: pytest.MonkeyPatch) -> None:
    await link(db)
    for _ in range(3):
        assert (await forgot(client)).status_code == 202
    assert (await forgot(client)).status_code == 202  # 4th for this email: same answer, nothing sent
    assert len(await tokens(db)) == 3
    assert (await forgot(client, "other@example.com")).status_code == 202  # 5th from this IP
    resp = await forgot(client, "third@example.com")
    assert resp.status_code == 429 and "Retry-After" in resp.headers  # 6th from this IP


async def test_not_for_the_superadmin_or_disabled_accounts(client: AsyncClient, db: AsyncSession, alice: None) -> None:
    await link(db)
    await db.execute(update(User).values(role="superadmin"))
    await db.commit()
    assert (await forgot(client)).status_code == 202
    await db.execute(update(User).values(role="user", is_active=False))
    await db.commit()
    assert (await forgot(client)).status_code == 202
    assert await tokens(db) == []


async def test_unlinked_before_delivery_is_dropped(
    client: AsyncClient, db: AsyncSession, redis: fakeredis.FakeAsyncRedis,
    session_factory: async_sessionmaker[AsyncSession], alice: None,
) -> None:
    await link(db)
    await forgot(client)
    await db.execute(update(User).values(telegram_id=None))
    await db.commit()
    sender = FakeSender()
    assert await forgot_password.deliver(session_factory, redis, sender) == 0  # type: ignore[arg-type]
    assert sender.sent == [] and await redis.llen(forgot_password.OUTBOX) == 0


async def test_failed_delivery_is_retried_while_the_link_is_valid(
    client: AsyncClient, db: AsyncSession, redis: fakeredis.FakeAsyncRedis,
    session_factory: async_sessionmaker[AsyncSession], alice: None,
) -> None:
    await link(db)
    await forgot(client)
    assert await forgot_password.deliver(session_factory, redis, FakeSender(SendResult.error)) == 0  # type: ignore[arg-type]
    assert await redis.llen(forgot_password.OUTBOX) == 1
    assert await forgot_password.deliver(session_factory, redis, FakeSender()) == 1  # type: ignore[arg-type]


async def test_captcha_when_configured(
    client: AsyncClient, db: AsyncSession, alice: None, monkeypatch: pytest.MonkeyPatch, respx_mock: respx.MockRouter
) -> None:
    monkeypatch.setattr(settings, "TURNSTILE_SECRET_KEY", SecretStr("0x4AAAAAAA-test-turnstile-S3CRET"))
    monkeypatch.setattr(settings, "SITE_URL", "https://legendaxad.example")
    resp = await forgot(client)
    assert resp.status_code == 400 and resp.json()["code"] == "captcha_failed"
    respx_mock.post(settings.TURNSTILE_VERIFY_URL).mock(return_value=httpx.Response(
        200, json={"success": True, "action": "forgot_password", "hostname": "legendaxad.example"}))
    assert (await forgot(client, captcha_token="tok")).status_code == 202
    respx_mock.post(settings.TURNSTILE_VERIFY_URL).mock(return_value=httpx.Response(
        200, json={"success": True, "action": "register", "hostname": "legendaxad.example"}))
    assert (await forgot(client, captcha_token="tok")).status_code == 400  # a sign-up token doesn't work here


async def test_bot_forgot_shows_the_link_in_the_chat(
    client: AsyncClient, db: AsyncSession, alice: None, redis: fakeredis.FakeAsyncRedis
) -> None:
    await link(db)
    headers = {"X-Bot-Secret": BOT_SECRET, "X-Telegram-Id": str(TELEGRAM_ID)}
    resp = await client.post("/api/v1/internal/telegram/forgot", headers=headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["minutes"] == 15 and "/reset-password#token=" in body["link"]
    token = body["link"].split("#token=")[1]
    assert (await client.post(f"{AUTH}/password-reset", json={"token": token, "password": NEW_PASSWORD})).status_code == 204
    audit = (await db.scalars(select(AuditLog).where(AuditLog.event == AuditEvent.forgot_password_requested))).one()
    assert audit.details == {"channel": "telegram", "sent": True}
    for _ in range(2):
        await client.post("/api/v1/internal/telegram/forgot", headers=headers)
    assert (await client.post("/api/v1/internal/telegram/forgot", headers=headers)).status_code == 429
    unlinked = {"X-Bot-Secret": BOT_SECRET, "X-Telegram-Id": "999"}
    assert (await client.post("/api/v1/internal/telegram/forgot", headers=unlinked)).status_code == 401


def test_messages_exist_in_every_language() -> None:
    for language in ("en", "uz", "ko", "ru"):
        text = forgot_password.message("https://x.example/reset-password#token=abc", language)
        assert "15" in text and "#token=abc" in text
    assert set(forgot_password.MESSAGES) == {"en", "uz", "ko", "ru"}
    assert all(set(m) == set(forgot_password.MESSAGES["en"]) for m in forgot_password.MESSAGES.values())


def test_worker_does_not_import_the_password_hasher() -> None:
    """app.core.security hashes a dummy password (Argon2, 64 MiB) at import. The worker's health
    check imports the worker settings every 60 s, so they must not pull it in (small profile)."""
    import subprocess
    import sys

    code = "import sys, app.workers.settings; print('app.core.security' in sys.modules)"
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True, timeout=60)
    assert out.stdout.strip() == "False"
