"""v1.1.1 superadmin Telegram dashboard: /stats, /users, /user + confirmed actions, reset links,
/audit, /broadcast and announcements, the daily report."""

import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import fakeredis
import httpx
import pytest
import respx
from httpx import AsyncClient
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import settings
from app.models import AuditEvent, AuditLog, Notification, NotificationStatus, PasswordResetToken, Session, User
from app.services import admin_bot, admin_notify, admin_report
from app.services.telegram_sender import build_sender, render, send_telegram_notifications
from tests.conftest import PASSWORD, login_user, register_user
from tests.test_admin import BOSS_TG, INTERNAL, NOT_FOUND, SEND_URL, bot, fresh_code, make_superadmin

ALICE = "alice@example.com"
ALICE_TG = 555_000_222
NEW_PASSWORD = "a brand new password 77"


@pytest.fixture
async def boss(client: AsyncClient, session_factory: async_sessionmaker[AsyncSession]) -> SimpleNamespace:
    """The superadmin with Telegram linked and the bot unlocked."""
    ctx = await make_superadmin(client, session_factory, telegram_id=BOSS_TG)
    code = await fresh_code(session_factory, ctx.secret)
    assert (await client.post(f"{INTERNAL}/admin/unlock", headers=bot(BOSS_TG), json={"secret": code})).status_code == 200
    return ctx


@pytest.fixture
async def alice(client: AsyncClient, db: AsyncSession) -> SimpleNamespace:
    """A user with Telegram linked and one session. Plain values: tests expire the ORM objects."""
    await register_user(client, email=ALICE)
    await login_user(client, email=ALICE)
    await db.execute(update(User).where(User.email == ALICE).values(telegram_id=ALICE_TG))
    await db.commit()
    user_id = await db.scalar(select(User.id).where(User.email == ALICE))
    return SimpleNamespace(id=user_id, email=ALICE)


async def audit_rows(db: AsyncSession, event: AuditEvent) -> list[AuditLog]:
    db.expire_all()
    return list(await db.scalars(select(AuditLog).where(AuditLog.event == event)))


def no_secrets(payload: object) -> None:
    text = json.dumps(payload)
    for word in ("password_hash", "totp", "telegram_id", "recovery", str(ALICE_TG), str(BOSS_TG), "argon2"):
        assert word not in text, word


# --- access: superadmin's chat, unlocked -----------------------------------------------------

NEW_ROUTES = [
    ("GET", "/admin/stats", None),
    ("GET", "/admin/users", None),
    ("POST", "/admin/users/lookup", {"email": ALICE}),
    ("GET", "/admin/users/00000000-0000-0000-0000-000000000000", None),
    ("POST", "/admin/users/00000000-0000-0000-0000-000000000000/prepare", {"action": "disable"}),
    ("POST", "/admin/broadcast/prepare", {"text": "hi"}),
    ("POST", "/admin/confirm/AAAAAAAAAAAAAAAA", None),
    ("POST", "/admin/confirm/AAAAAAAAAAAAAAAA/cancel", None),
    ("GET", "/admin/audit", None),
]


async def test_dashboard_routes_are_404_for_others_and_403_while_locked(
    client: AsyncClient, session_factory: async_sessionmaker[AsyncSession], alice: SimpleNamespace
) -> None:
    for method, path, payload in NEW_ROUTES:
        resp = await client.request(method, f"{INTERNAL}{path}", headers=bot(ALICE_TG), json=payload)
        assert resp.json() == NOT_FOUND, path
    await make_superadmin(client, session_factory, telegram_id=BOSS_TG)
    for method, path, payload in NEW_ROUTES:
        resp = await client.request(method, f"{INTERNAL}{path}", headers=bot(BOSS_TG), json=payload)
        assert resp.status_code == 403 and resp.json()["code"] == "admin_bot_locked", path
        no_secret = await client.request(method, f"{INTERNAL}{path}", headers={"X-Telegram-Id": str(BOSS_TG)})
        assert no_secret.status_code == 401


# --- /stats and the daily report -------------------------------------------------------------


async def test_stats(client: AsyncClient, boss: SimpleNamespace, alice: SimpleNamespace, redis: fakeredis.FakeAsyncRedis) -> None:
    await admin_report.record_provider_peaks(redis, {"finnhub": 12, "massive": 2})
    await admin_report.record_provider_peaks(redis, {"finnhub": 30, "massive": 1})
    resp = await client.get(f"{INTERNAL}/admin/stats", headers=bot(BOSS_TG))
    assert resp.status_code == 200
    data, text = resp.json()["data"], resp.json()["text"]
    assert data["users"]["total"] == 2 and data["users"]["new_24h"] == 2 and data["users"]["active_24h"] == 2
    assert data["users"]["telegram_linked"] == 2
    assert data["provider_peaks_24h"] == {"finnhub": 30, "massive": 2}
    assert "<b>Users</b> 2" in text and "finnhub 30/50" in text
    no_secrets(resp.json())


async def test_provider_peaks_keep_the_highest_per_hour_for_24h(redis: fakeredis.FakeAsyncRedis) -> None:
    now = 1_800_000_000.0
    await admin_report.record_provider_peaks(redis, {"finnhub": 40}, now=now - 25 * 3600)  # too old
    await admin_report.record_provider_peaks(redis, {"finnhub": 9}, now=now - 3 * 3600)
    await admin_report.record_provider_peaks(redis, {"finnhub": 7}, now=now)
    assert (await admin_report.provider_peaks(redis, now=now))["finnhub"] == 9


def test_report_hour_follows_the_report_time_zone(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "ADMIN_DAILY_REPORT_HOUR", 9)
    monkeypatch.setattr(settings, "ADMIN_REPORT_TIMEZONE", "Asia/Seoul")
    assert admin_report.report_due(datetime(2026, 12, 11, 0, 5, tzinfo=UTC)) == "2026-12-11"  # 09:05 KST
    assert admin_report.report_due(datetime(2026, 12, 11, 1, 0, tzinfo=UTC)) is None  # 10:00 KST
    assert admin_report.report_due(datetime(2026, 12, 10, 23, 59, tzinfo=UTC)) is None  # 08:59 KST


async def test_daily_report_is_queued_once_a_day(
    session_factory: async_sessionmaker[AsyncSession], redis: fakeredis.FakeAsyncRedis, monkeypatch: pytest.MonkeyPatch
) -> None:
    at_nine = datetime(2026, 12, 11, 0, 0, 30, tzinfo=UTC)
    async with session_factory() as db:
        assert await admin_report.daily_report(db, redis, at_nine) is True
        assert await admin_report.daily_report(db, redis, at_nine + timedelta(minutes=30)) is False
        assert await admin_report.daily_report(db, redis, at_nine + timedelta(hours=2)) is False  # not the hour
        assert await admin_report.daily_report(db, redis, at_nine + timedelta(days=1)) is True
        monkeypatch.setattr(settings, "ADMIN_DAILY_REPORT", False)
        assert await admin_report.daily_report(db, redis, at_nine + timedelta(days=2)) is False
    texts = [json.loads(raw)["text"] for raw in await redis.lrange(admin_notify.OUTBOX, 0, -1)]
    assert len(texts) == 2 and "Daily report 2026-12-11" in texts[0]
    for part in ("new 0 (24 h)", "provider calls/min", "certificate"):
        assert part in texts[0]


async def test_worker_daily_report_job(
    session_factory: async_sessionmaker[AsyncSession], redis: fakeredis.FakeAsyncRedis
) -> None:
    from app.workers import settings as worker

    result = await worker.daily_report({"session_factory": session_factory, "app_redis": redis})
    assert result.startswith("daily_report: ")


# --- /users and /user --------------------------------------------------------------------------


async def test_users_are_paginated(client: AsyncClient, boss: SimpleNamespace) -> None:
    for i in range(9):
        await register_user(client, email=f"u{i}@example.com")
    first = (await client.get(f"{INTERNAL}/admin/users", headers=bot(BOSS_TG))).json()
    assert first["total"] == 10 and first["pages"] == 2 and len(first["items"]) == 8
    second = (await client.get(f"{INTERNAL}/admin/users", headers=bot(BOSS_TG), params={"page": 2})).json()
    assert len(second["items"]) == 2
    no_secrets(first)


async def test_user_lookup_by_email_and_id(client: AsyncClient, boss: SimpleNamespace, alice: SimpleNamespace) -> None:
    resp = await client.post(f"{INTERNAL}/admin/users/lookup", headers=bot(BOSS_TG), json={"email": " ALICE@example.com "})
    assert resp.status_code == 200
    detail = resp.json()
    assert detail["email"] == ALICE and detail["telegram_linked"] is True and detail["active_sessions"] == 1
    assert detail["announcements_enabled"] is True and detail["language"] == "en"
    no_secrets(detail)
    by_id = await client.get(f"{INTERNAL}/admin/users/{detail['id']}", headers=bot(BOSS_TG))
    assert by_id.json() == detail
    missing = await client.post(f"{INTERNAL}/admin/users/lookup", headers=bot(BOSS_TG), json={"email": "no@example.com"})
    assert missing.status_code == 404 and missing.json()["code"] == "user_not_found"


# --- confirmed actions -------------------------------------------------------------------------


async def prepare(client: AsyncClient, user_id: object, action: str) -> dict:
    resp = await client.post(f"{INTERNAL}/admin/users/{user_id}/prepare", headers=bot(BOSS_TG), json={"action": action})
    assert resp.status_code == 200, resp.text
    return resp.json()


async def confirm(client: AsyncClient, token: str) -> httpx.Response:
    return await client.post(f"{INTERNAL}/admin/confirm/{token}", headers=bot(BOSS_TG))


async def test_disable_and_enable_need_a_confirm_and_are_audited(
    client: AsyncClient, boss: SimpleNamespace, alice: SimpleNamespace, db: AsyncSession
) -> None:
    prepared = await prepare(client, alice.id, "disable")
    assert prepared["email"] == ALICE and prepared["expires_in"] == settings.ADMIN_CONFIRM_SECONDS
    db.expire_all()
    assert (await db.get(User, alice.id)).is_active is True  # nothing happens before the confirm  # type: ignore[union-attr]

    done = await confirm(client, prepared["token"])
    assert done.status_code == 200 and done.json()["user"]["is_active"] is False
    assert (await confirm(client, prepared["token"])).json()["code"] == "confirm_expired"  # works once
    rows = await audit_rows(db, AuditEvent.admin_user_disabled)
    assert rows[0].details["target_user_id"] == str(alice.id)
    assert (await client.post("/api/v1/auth/login", json={"email": ALICE, "password": PASSWORD})).status_code == 401

    enabled = await confirm(client, (await prepare(client, alice.id, "enable"))["token"])
    assert enabled.json()["user"]["is_active"] is True
    assert len(await audit_rows(db, AuditEvent.admin_user_enabled)) == 1


async def test_revoke_sessions(client: AsyncClient, boss: SimpleNamespace, alice: SimpleNamespace, db: AsyncSession) -> None:
    done = await confirm(client, (await prepare(client, alice.id, "revoke"))["token"])
    assert done.json()["sessions_revoked"] == 1 and done.json()["user"]["active_sessions"] == 0
    assert len(await audit_rows(db, AuditEvent.admin_sessions_revoked)) == 1


async def test_forged_cancelled_and_foreign_tokens_do_nothing(
    client: AsyncClient, boss: SimpleNamespace, alice: SimpleNamespace, db: AsyncSession, redis: fakeredis.FakeAsyncRedis
) -> None:
    assert (await confirm(client, "A" * 16)).status_code == 410
    assert (await confirm(client, "short")).status_code == 422
    prepared = await prepare(client, alice.id, "disable")
    assert (await client.post(f"{INTERNAL}/admin/confirm/{prepared['token']}/cancel", headers=bot(BOSS_TG))).status_code == 204
    assert (await confirm(client, prepared["token"])).status_code == 410
    # A token stored for someone else (e.g. a former superadmin) is refused.
    await redis.set(admin_bot.CONFIRM_PREFIX + "B" * 16, json.dumps({"admin": str(alice.id), "action": "disable",
                                                                      "user_id": str(alice.id)}))
    assert (await confirm(client, "B" * 16)).status_code == 410
    db.expire_all()
    assert (await db.get(User, alice.id)).is_active is True  # type: ignore[union-attr]


async def test_tokens_expire(client: AsyncClient, boss: SimpleNamespace, alice: SimpleNamespace, redis: fakeredis.FakeAsyncRedis) -> None:
    prepared = await prepare(client, alice.id, "disable")
    ttl = await redis.ttl(admin_bot.CONFIRM_PREFIX + prepared["token"])
    assert 0 < ttl <= settings.ADMIN_CONFIRM_SECONDS


async def test_not_on_your_own_account(client: AsyncClient, boss: SimpleNamespace, db: AsyncSession) -> None:
    me = await db.scalar(select(User).where(User.telegram_id == BOSS_TG))
    for action in ("disable", "reset"):
        resp = await client.post(f"{INTERNAL}/admin/users/{me.id}/prepare", headers=bot(BOSS_TG),  # type: ignore[union-attr]
                                 json={"action": action})
        assert resp.status_code == 400 and resp.json()["code"] == "cannot_target_self"


# --- password reset links ----------------------------------------------------------------------


async def make_link(client: AsyncClient, user_id: object) -> str:
    done = await confirm(client, (await prepare(client, user_id, "reset"))["token"])
    assert done.status_code == 200, done.text
    link = done.json()["link"]
    assert link.startswith(f"{settings.SITE_URL}/reset-password#token=")
    return link.split("#token=", 1)[1]


async def test_reset_link_sets_a_new_password_once_and_ends_sessions(
    client: AsyncClient, boss: SimpleNamespace, alice: SimpleNamespace, db: AsyncSession
) -> None:
    token = await make_link(client, alice.id)
    rows = await audit_rows(db, AuditEvent.admin_reset_link_created)
    assert rows[0].details["target_user_id"] == str(alice.id) and token not in json.dumps(rows[0].details)
    stored = await db.scalar(select(PasswordResetToken))
    assert stored is not None and stored.token_hash != token and len(stored.token_hash) == 64

    resp = await client.post("/api/v1/auth/password-reset", json={"token": token, "password": NEW_PASSWORD})
    assert resp.status_code == 204
    again = await client.post("/api/v1/auth/password-reset", json={"token": token, "password": "another password 99"})
    assert again.status_code == 400 and again.json()["code"] == "reset_invalid"
    assert (await client.post("/api/v1/auth/login", json={"email": ALICE, "password": PASSWORD})).status_code == 401
    assert (await client.post("/api/v1/auth/login", json={"email": ALICE, "password": NEW_PASSWORD})).status_code == 200
    db.expire_all()
    revoked = await db.scalar(select(func.count()).select_from(Session).where(
        Session.user_id == alice.id, Session.revoked_at.is_not(None)))
    assert revoked == 1  # the session from before the reset
    assert len(await audit_rows(db, AuditEvent.password_reset)) == 1


async def test_a_new_link_cancels_the_old_one_and_links_expire(
    client: AsyncClient, boss: SimpleNamespace, alice: SimpleNamespace, db: AsyncSession
) -> None:
    old = await make_link(client, alice.id)
    new = await make_link(client, alice.id)
    assert (await client.post("/api/v1/auth/password-reset", json={"token": old, "password": NEW_PASSWORD})).status_code == 400
    await db.execute(update(PasswordResetToken).values(expires_at=datetime.now(UTC) - timedelta(seconds=1)))
    await db.commit()
    assert (await client.post("/api/v1/auth/password-reset", json={"token": new, "password": NEW_PASSWORD})).status_code == 400


async def test_reset_rules(client: AsyncClient, boss: SimpleNamespace, alice: SimpleNamespace, monkeypatch: pytest.MonkeyPatch) -> None:
    token = await make_link(client, alice.id)
    short = await client.post("/api/v1/auth/password-reset", json={"token": token, "password": "short"})
    assert short.status_code == 422
    same = await client.post("/api/v1/auth/password-reset", json={"token": token, "password": ALICE})
    assert same.status_code == 422
    monkeypatch.setattr("app.services.password_reset.ATTEMPTS_PER_IP_PER_HOUR", 3)
    for _ in range(3):
        await client.post("/api/v1/auth/password-reset", json={"token": "x" * 43, "password": NEW_PASSWORD})
    limited = await client.post("/api/v1/auth/password-reset", json={"token": token, "password": NEW_PASSWORD})
    assert limited.status_code == 429


async def test_the_superadmin_cannot_be_reset_from_the_bot(client: AsyncClient, boss: SimpleNamespace, db: AsyncSession) -> None:
    from app.services import password_reset
    from app.services.auth_service import ClientInfo

    me = await db.scalar(select(User).where(User.telegram_id == BOSS_TG))
    with pytest.raises(Exception) as exc:
        await password_reset.create_link(db, me, ClientInfo(None, None), me)  # type: ignore[arg-type]
    assert getattr(exc.value, "code", None) == "cannot_reset_superadmin"


# --- /audit ------------------------------------------------------------------------------------


async def test_audit_has_no_details(client: AsyncClient, boss: SimpleNamespace, alice: SimpleNamespace) -> None:
    resp = await client.get(f"{INTERNAL}/admin/audit", headers=bot(BOSS_TG), params={"limit": 5})
    items = resp.json()["items"]
    assert 0 < len(items) <= 5
    assert set(items[0]) == {"id", "event", "created_at", "email", "ip"}
    no_secrets(resp.json())


# --- /broadcast and announcements ------------------------------------------------------------


async def test_broadcast_preview_confirm_and_recipients(
    client: AsyncClient, boss: SimpleNamespace, alice: SimpleNamespace, db: AsyncSession
) -> None:
    await register_user(client, email="nolink@example.com")  # no Telegram: not a recipient
    await register_user(client, email="optout@example.com")
    await db.execute(update(User).where(User.email == "optout@example.com")
                     .values(telegram_id=999, announcements_enabled=False))
    await db.commit()

    prepared = await client.post(f"{INTERNAL}/admin/broadcast/prepare", headers=bot(BOSS_TG),
                                 json={"text": "Maintenance at 22:00 <KST>"})
    assert prepared.json()["recipients"] == 2  # alice and the superadmin
    assert await db.scalar(select(func.count()).select_from(Notification)) == 0  # nothing before the confirm

    done = await confirm(client, prepared.json()["token"])
    assert done.json() == {"action": "broadcast", "recipients": 2, "user": None, "sessions_revoked": None,
                           "link": None, "expires_at": None}
    rows = list(await db.scalars(select(Notification)))
    assert len(rows) == 2 and all(r.alert_id is None and r.data["type"] == "announcement" for r in rows)
    text = render(rows[0], "ko")
    assert "공지" in text and "&lt;KST&gt;" in text and "/notify_off" in text
    [audit] = await audit_rows(db, AuditEvent.admin_broadcast)
    assert audit.details == {"recipients": 2, "length": 26, "preview": "Maintenance at 22:00 <KST>"}


async def test_broadcast_limits(client: AsyncClient, boss: SimpleNamespace, monkeypatch: pytest.MonkeyPatch) -> None:
    too_long = await client.post(f"{INTERNAL}/admin/broadcast/prepare", headers=bot(BOSS_TG),
                                 json={"text": "x" * (settings.BROADCAST_MAX_LENGTH + 1)})
    assert too_long.status_code == 422 and too_long.json()["code"] == "broadcast_too_long"
    monkeypatch.setattr(settings, "BROADCASTS_PER_DAY", 1)
    for expected in (200, 429):
        token = (await client.post(f"{INTERNAL}/admin/broadcast/prepare", headers=bot(BOSS_TG), json={"text": "hi"})).json()["token"]
        resp = await confirm(client, token)
        assert resp.status_code == expected
    assert resp.json()["code"] == "broadcast_limit"


@respx.mock
async def test_announcements_off_are_not_delivered(
    client: AsyncClient, boss: SimpleNamespace, alice: SimpleNamespace, session_factory: async_sessionmaker[AsyncSession],
    redis: fakeredis.FakeAsyncRedis, db: AsyncSession,
) -> None:
    route = respx.post(SEND_URL).mock(return_value=httpx.Response(200, json={"ok": True, "result": {}}))
    token = (await client.post(f"{INTERNAL}/admin/broadcast/prepare", headers=bot(BOSS_TG), json={"text": "hello"})).json()["token"]
    await confirm(client, token)
    off = await client.put(f"{INTERNAL}/announcements", headers=bot(ALICE_TG), json={"enabled": False})
    assert off.json()["announcements_enabled"] is False
    await send_telegram_notifications(session_factory, redis, build_sender())
    assert route.call_count == 1  # only the superadmin's
    db.expire_all()
    statuses = sorted(r.status.value for r in await db.scalars(select(Notification)))
    assert statuses == [NotificationStatus.expired.value, NotificationStatus.sent.value]


async def test_announcement_toggles_bot_and_web_are_audited(
    client: AsyncClient, alice: SimpleNamespace, db: AsyncSession
) -> None:
    assert (await client.put(f"{INTERNAL}/announcements", headers=bot(ALICE_TG), json={"enabled": False})).status_code == 200
    await client.put(f"{INTERNAL}/announcements", headers=bot(ALICE_TG), json={"enabled": False})  # no change: no row
    tokens = await login_user(client, email=ALICE)
    headers = {"Authorization": f"Bearer {tokens['access_token']}"}
    assert (await client.get("/api/v1/users/me", headers=headers)).json()["announcements_enabled"] is False
    resp = await client.patch("/api/v1/users/me", headers=headers, json={"announcements_enabled": True})
    assert resp.status_code == 200 and resp.json()["announcements_enabled"] is True
    rows = await audit_rows(db, AuditEvent.announcements_changed)
    assert [(r.details["enabled"], r.details["channel"]) for r in rows] == [(False, "telegram"), (True, "web")]
    not_linked = await client.put(f"{INTERNAL}/announcements", headers=bot(4242), json={"enabled": False})
    assert not_linked.status_code == 401


async def test_admin_session_reports_the_registration_mode(
    client: AsyncClient, session_factory: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx = await make_superadmin(client, session_factory)
    monkeypatch.setattr(settings, "REGISTRATION_MODE", "open")
    resp = await client.get("/api/v1/admin/session", headers=ctx.headers)
    assert resp.json()["registration_mode"] == "open"
