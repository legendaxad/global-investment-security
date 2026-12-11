"""v1.1.1 open registration: Turnstile CAPTCHA, the per-IP and global sign-up limits, and the
instant Telegram messages to the superadmin (sign-ups, admin logins, failed logins, the cap)."""

import json
from urllib.parse import parse_qs

import fakeredis
import httpx
import pytest
import respx
from httpx import AsyncClient
from pydantic import SecretStr
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import settings
from app.models import AuditEvent, AuditLog, User
from app.services import admin_notify, captcha
from tests.conftest import PASSWORD, register_user
from tests.test_admin import BOSS_TG, INTERNAL, bot, fresh_code, make_superadmin, unlock

AUTH = "/api/v1/auth"
VERIFY = settings.TURNSTILE_VERIFY_URL
TEST_SECRET = "0x4AAAAAAA-test-turnstile-S3CRET"


def body(email: str = "new@example.com", **extra: object) -> dict:
    return {"email": email, "password": PASSWORD, "display_name": "Newbie", "language": "uz", **extra}


async def outbox(redis: fakeredis.FakeAsyncRedis) -> list[str]:
    return [json.loads(raw)["text"] for raw in await redis.lrange(admin_notify.OUTBOX, 0, -1)]


async def audit_count(db: AsyncSession, event: AuditEvent) -> int:
    db.expire_all()
    return await db.scalar(select(func.count()).select_from(AuditLog).where(AuditLog.event == event)) or 0


@pytest.fixture
def turnstile(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "TURNSTILE_SECRET_KEY", SecretStr(TEST_SECRET))
    monkeypatch.setattr(settings, "SITE_URL", "https://legendaxad.example")


def siteverify(success: bool = True, action: str = "register", hostname: str = "legendaxad.example") -> httpx.Response:
    payload: dict = {"success": success, "action": action, "hostname": hostname}
    if not success:
        payload["error-codes"] = ["invalid-input-response"]
    return httpx.Response(200, json=payload)


# --- CAPTCHA ---------------------------------------------------------------------------------


async def test_no_secret_means_no_captcha(client: AsyncClient) -> None:
    assert not captcha.enabled()
    assert (await client.post(f"{AUTH}/register", json=body())).status_code == 201


@respx.mock
async def test_register_needs_a_valid_token(client: AsyncClient, turnstile: None, db: AsyncSession) -> None:
    route = respx.post(VERIFY).mock(return_value=siteverify())
    missing = await client.post(f"{AUTH}/register", json=body())
    assert missing.status_code == 400 and missing.json()["code"] == "captcha_failed"
    assert not route.called  # no token: Cloudflare isn't even asked

    resp = await client.post(f"{AUTH}/register", json=body(captcha_token="tok-123"))
    assert resp.status_code == 201, resp.text
    sent = parse_qs(route.calls.last.request.content.decode())
    assert sent == {"secret": [TEST_SECRET], "response": ["tok-123"], "remoteip": ["203.0.113.7"]}
    assert await db.scalar(select(func.count()).select_from(User)) == 1


@respx.mock
@pytest.mark.parametrize(
    ("answer", "status", "code"),
    [
        (siteverify(success=False), 400, "captcha_failed"),
        (siteverify(action="access_request"), 400, "captcha_failed"),  # solved for another form
        (httpx.Response(500, text="oops"), 503, "captcha_unavailable"),
        (httpx.Response(200, text="not json"), 503, "captcha_unavailable"),
    ],
)
async def test_bad_tokens_and_outages_fail_closed(
    client: AsyncClient, turnstile: None, db: AsyncSession, answer: httpx.Response, status: int, code: str
) -> None:
    respx.post(VERIFY).mock(return_value=answer)
    resp = await client.post(f"{AUTH}/register", json=body(captcha_token="tok"))
    assert resp.status_code == status and resp.json()["code"] == code
    assert await db.scalar(select(func.count()).select_from(User)) == 0


@respx.mock
async def test_cloudflare_timeout_is_503(client: AsyncClient, turnstile: None) -> None:
    respx.post(VERIFY).mock(side_effect=httpx.ConnectTimeout("slow"))
    resp = await client.post(f"{AUTH}/register", json=body(captcha_token="tok"))
    assert resp.status_code == 503 and resp.json()["code"] == "captcha_unavailable"


@respx.mock
async def test_other_hostname_is_rejected_in_production(turnstile: None, monkeypatch: pytest.MonkeyPatch) -> None:
    respx.post(VERIFY).mock(return_value=siteverify(hostname="evil.example"))
    await captcha.verify("tok", "register", None)  # not production: hostname not enforced
    monkeypatch.setattr(settings, "ENV", "production")
    with pytest.raises(Exception) as exc:
        await captcha.verify("tok", "register", None)
    assert getattr(exc.value, "code", None) == "captcha_failed"


async def test_captcha_secret_never_logged(
    client: AsyncClient, turnstile: None, caplog: pytest.LogCaptureFixture
) -> None:
    with respx.mock:
        respx.post(VERIFY).mock(return_value=siteverify(success=False))
        await client.post(f"{AUTH}/register", json=body(captcha_token="tok-secret-value"))
    assert TEST_SECRET not in caplog.text and "tok-secret-value" not in caplog.text


@respx.mock
async def test_access_request_needs_the_captcha(client: AsyncClient, turnstile: None, db: AsyncSession) -> None:
    form = {"name": "Dana", "email": "dana@example.com", "reason": "I trade KOSPI", "language": "ko"}
    assert (await client.post("/api/v1/access-requests", json=form)).json()["code"] == "captcha_failed"
    respx.post(VERIFY).mock(return_value=siteverify(action="access_request"))
    resp = await client.post("/api/v1/access-requests", json=form | {"captcha_token": "tok"})
    assert resp.status_code == 202
    assert await audit_count(db, AuditEvent.access_requested) == 1


async def test_captcha_token_length_is_capped(client: AsyncClient) -> None:
    resp = await client.post(f"{AUTH}/register", json=body(captcha_token="x" * 2049))
    assert resp.status_code == 422


# --- sign-up limits --------------------------------------------------------------------------


async def test_five_signups_per_ip_per_hour(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "SIGNUPS_PER_IP_PER_HOUR", 5)
    for i in range(5):
        assert (await client.post(f"{AUTH}/register", json=body(f"u{i}@example.com"))).status_code == 201
    resp = await client.post(f"{AUTH}/register", json=body("u5@example.com"))
    assert resp.status_code == 429 and resp.json()["code"] == "rate_limited"
    assert int(resp.headers["Retry-After"]) > 0


async def test_failed_attempts_count_toward_the_ip_limit(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "SIGNUPS_PER_IP_PER_HOUR", 2)
    await register_user(client, email="taken@example.com")
    assert (await client.post(f"{AUTH}/register", json=body("taken@example.com"))).status_code == 409
    assert (await client.post(f"{AUTH}/register", json=body("other@example.com"))).status_code == 429


async def test_global_cap_pauses_signups_audits_once_and_alerts(
    client: AsyncClient, redis: fakeredis.FakeAsyncRedis, db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "SIGNUPS_GLOBAL_PER_HOUR", 3)
    for i in range(3):
        assert (await client.post(f"{AUTH}/register", json=body(f"g{i}@example.com"))).status_code == 201
    for i in range(3):
        resp = await client.post(f"{AUTH}/register", json=body(f"late{i}@example.com"))
        assert resp.status_code == 429 and resp.json()["code"] == "signups_paused"
        assert int(resp.headers["Retry-After"]) >= 60
    assert await audit_count(db, AuditEvent.signup_cap_reached) == 1
    messages = [m for m in await outbox(redis) if "Sign-up cap" in m]
    assert len(messages) == 1 and "3 new accounts" in messages[0]


async def test_cap_alert_can_be_turned_off(
    client: AsyncClient, redis: fakeredis.FakeAsyncRedis, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "SIGNUPS_GLOBAL_PER_HOUR", 1)
    monkeypatch.setattr(settings, "ADMIN_NOTIFY_SIGNUP_CAP", False)
    await client.post(f"{AUTH}/register", json=body("a@example.com"))
    assert (await client.post(f"{AUTH}/register", json=body("b@example.com"))).status_code == 429
    assert await outbox(redis) == []


async def test_invites_still_work_in_open_mode(client: AsyncClient, db: AsyncSession, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.services import invites

    monkeypatch.setattr(settings, "REGISTRATION_MODE", "open")
    [(invite, code)] = await invites.create(db, count=1, days=7, note=None)
    assert (await client.post(f"{AUTH}/register", json=body(invite_code=code))).status_code == 201
    await db.refresh(invite)
    assert invite.used_at is not None


# --- instant messages to the superadmin ------------------------------------------------------


async def test_new_signup_message_is_escaped_and_deduplicated(
    client: AsyncClient, redis: fakeredis.FakeAsyncRedis, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "ADMIN_NOTIFY_SIGNUPS", True)
    resp = await client.post(f"{AUTH}/register", json=body("x@example.com") | {"display_name": "<b>Eve</b>"})
    assert resp.status_code == 201
    [text] = await outbox(redis)
    assert "New sign-up" in text and "x@example.com" in text and "uz" in text
    assert "&lt;b&gt;Eve&lt;/b&gt;" in text and "<b>Eve</b>" not in text
    await admin_notify.new_signup(redis, display_name="Eve", email="x@example.com", language="uz", invited=False)
    assert len(await outbox(redis)) == 1  # same email again within the cooldown: no second message


async def test_signup_messages_can_be_turned_off(client: AsyncClient, redis: fakeredis.FakeAsyncRedis) -> None:
    assert settings.ADMIN_NOTIFY_SIGNUPS is False  # conftest default
    await register_user(client, email="quiet@example.com")
    assert await outbox(redis) == []


async def test_five_failed_logins_for_an_account_alert_once(
    client: AsyncClient, redis: fakeredis.FakeAsyncRedis, monkeypatch: pytest.MonkeyPatch
) -> None:
    await register_user(client, email="victim@example.com")
    monkeypatch.setattr(settings, "ADMIN_NOTIFY_FAILED_LOGINS", True)
    monkeypatch.setattr(settings, "LOGIN_MAX_ATTEMPTS", 100)  # let all attempts through to be counted
    for _ in range(4):
        await client.post(f"{AUTH}/login", json={"email": "victim@example.com", "password": "wrong password"})
    assert await outbox(redis) == []
    for _ in range(3):
        await client.post(f"{AUTH}/login", json={"email": "victim@example.com", "password": "wrong password"})
    texts = await outbox(redis)
    account = [t for t in texts if "victim@example.com" in t]
    ip = [t for t in texts if "from IP 203.0.113.7 in" in t]
    assert len(account) == 1 and "5 failed logins" in account[0]
    assert len(ip) == 1  # the same 5 failures also came from one IP


async def test_failed_logins_for_unknown_emails_alert_per_ip_only(
    client: AsyncClient, redis: fakeredis.FakeAsyncRedis, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "ADMIN_NOTIFY_FAILED_LOGINS", True)
    for i in range(5):
        await client.post(f"{AUTH}/login", json={"email": f"nobody{i}@example.com", "password": "whatever-123"})
    [text] = await outbox(redis)
    assert "from IP 203.0.113.7" in text and "nobody" not in text


async def test_admin_unlock_messages(
    client: AsyncClient, session_factory: async_sessionmaker[AsyncSession], redis: fakeredis.FakeAsyncRedis,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    boss = await make_superadmin(client, session_factory, telegram_id=BOSS_TG)
    monkeypatch.setattr(settings, "ADMIN_NOTIFY_ADMIN_LOGINS", True)
    await unlock(client, session_factory, boss)
    code = await fresh_code(session_factory, boss.secret)
    assert (await client.post(f"{INTERNAL}/admin/unlock", headers=bot(BOSS_TG), json={"secret": code})).status_code == 200
    texts = [t for t in await outbox(redis) if "Admin unlocked" in t]
    assert len(texts) == 2
    assert "on the website from IP 203.0.113.7" in texts[0] and "in Telegram" in texts[1]
