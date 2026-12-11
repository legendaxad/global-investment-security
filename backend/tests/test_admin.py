"""The superadmin: hidden routes (404 for everyone else), 2FA + admin password + TOTP unlock,
lockout, the single-superadmin rule, invites, access requests, users, audit, status, the bot's
admin routes and the Telegram outbox."""

import json
import time
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import fakeredis
import httpx
import pyotp
import pytest
import respx
from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from httpx import AsyncClient
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import settings
from app.models import AccessRequest, AuditEvent, AuditLog, InviteCode, Session, User, UserRole
from app.services import admin_auth, admin_notify, admin_status
from app.services.telegram_sender import build_sender
from app.workers import settings as worker
from tests.conftest import PASSWORD, login_user, register_user

ADMIN = "/api/v1/admin"
INTERNAL = "/api/v1/internal/telegram"
BOT_SECRET = "test-bot-secret-that-is-at-least-32-chars"
BOSS = "boss@example.com"
ADMIN_PASSWORD = "a separate admin passphrase 42"
BOSS_TG = 777_000_111
NOT_FOUND = {"detail": "Not Found"}
SEND_URL = f"https://api.telegram.org/bot{settings.TELEGRAM_BOT_TOKEN.get_secret_value()}/sendMessage"  # type: ignore[union-attr]


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def bot(telegram_id: int | None = None) -> dict[str, str]:
    headers = {"X-Bot-Secret": BOT_SECRET}
    if telegram_id is not None:
        headers["X-Telegram-Id"] = str(telegram_id)
    return headers


async def count(db: AsyncSession, event: AuditEvent) -> int:
    db.expire_all()
    return await db.scalar(select(func.count()).select_from(AuditLog).where(AuditLog.event == event)) or 0


async def fresh_code(session_factory: async_sessionmaker[AsyncSession], secret: str) -> str:
    """A TOTP code the replay protection accepts (tests may need several within 30 s)."""
    async with session_factory() as s:
        await s.execute(update(User).values(totp_last_used_step=None))
        await s.commit()
    return pyotp.TOTP(secret).now()


async def make_superadmin(
    client: AsyncClient, session_factory: async_sessionmaker[AsyncSession], *, two_fa: bool = True,
    admin_password: bool = True, telegram_id: int | None = None,
) -> SimpleNamespace:
    await register_user(client, email=BOSS)
    tokens = await login_user(client, email=BOSS)
    headers = bearer(tokens["access_token"])
    secret = None
    if two_fa:
        secret = (await client.post("/api/v1/auth/2fa/setup", headers=headers)).json()["secret"]
        resp = await client.post("/api/v1/auth/2fa/verify", headers=headers, json={"code": pyotp.TOTP(secret).now()})
        assert resp.status_code == 200, resp.text
    async with session_factory() as s:
        await admin_auth.promote(s, BOSS)
        if telegram_id is not None:
            await s.execute(update(User).where(User.email == BOSS).values(telegram_id=telegram_id))
            await s.commit()
    if admin_password:
        async with session_factory() as s:
            await admin_auth.set_admin_password(s, ADMIN_PASSWORD)
    return SimpleNamespace(headers=headers, secret=secret, refresh=tokens["refresh_token"])


async def unlock(client: AsyncClient, session_factory: async_sessionmaker[AsyncSession], boss: SimpleNamespace) -> dict:
    code = await fresh_code(session_factory, boss.secret)
    resp = await client.post(f"{ADMIN}/session", headers=boss.headers, json={"password": ADMIN_PASSWORD, "code": code})
    assert resp.status_code == 200, resp.text
    return resp.json()


@pytest.fixture
async def boss(client: AsyncClient, session_factory: async_sessionmaker[AsyncSession]) -> SimpleNamespace:
    """The superadmin, 2FA on, admin password set, /admin unlocked."""
    ctx = await make_superadmin(client, session_factory)
    await unlock(client, session_factory, ctx)
    return ctx


def admin_routes() -> list[tuple[str, str]]:
    """Every (method, path) of the admin router, with made-up ids."""
    from app.api.v1 import admin as admin_api

    out = []
    for route in admin_api.router.routes:
        path = "/api/v1" + getattr(route, "path", "")
        if path.startswith(ADMIN):
            for method in sorted(getattr(route, "methods", []) or []):
                out.append((method, path.replace("{invite_id}", str(uuid.uuid4())).replace(
                    "{request_id}", str(uuid.uuid4())).replace("{user_id}", str(uuid.uuid4()))))
    return out


# --- hidden: everyone but the superadmin gets a plain 404 --------------------------------------


def test_the_admin_routes_exist() -> None:
    paths = {p for _, p in admin_routes()}
    assert len(admin_routes()) >= 14
    assert any(p.endswith("/status") for p in paths) and any(p.endswith("/audit") for p in paths)


async def test_every_admin_route_is_a_plain_404_for_others(client: AsyncClient, auth_headers: dict[str, str]) -> None:
    unknown = await client.get("/api/v1/no-such-route")
    assert unknown.status_code == 404
    for method, path in admin_routes():
        for headers in ({}, auth_headers, bearer("not-a-token")):
            resp = await client.request(method, path, headers=headers, json={})
            assert resp.status_code == 404, (method, path, resp.text)
            assert resp.json() == NOT_FOUND == unknown.json()
            assert resp.headers.get("content-type") == unknown.headers.get("content-type")
            assert "www-authenticate" not in resp.headers


async def test_wrong_method_and_bad_json_do_not_reveal_routes(client: AsyncClient, auth_headers: dict[str, str]) -> None:
    for headers in ({}, auth_headers):
        assert (await client.put(f"{ADMIN}/status", headers=headers)).json() == NOT_FOUND  # 405 hidden
        resp = await client.post(f"{ADMIN}/invites", headers=headers | {"Content-Type": "application/json"}, content=b"{bad")
        assert resp.status_code == 404 and resp.json() == NOT_FOUND  # 422 hidden
        assert (await client.get(f"{ADMIN}/no-such-thing", headers=headers)).status_code == 404


async def test_a_disabled_superadmin_gets_404(client: AsyncClient, session_factory: async_sessionmaker[AsyncSession], db: AsyncSession) -> None:
    ctx = await make_superadmin(client, session_factory)
    await db.execute(update(User).where(User.email == BOSS).values(is_active=False))
    await db.commit()
    assert (await client.get(f"{ADMIN}/session", headers=ctx.headers)).status_code == 404


async def test_denied_access_is_audited_once(client: AsyncClient, auth_headers: dict[str, str], db: AsyncSession) -> None:
    for _ in range(3):
        await client.get(f"{ADMIN}/status", headers=auth_headers)
    assert await count(db, AuditEvent.admin_access_denied) == 1


async def test_profile_mentions_the_role_only_for_the_superadmin(
    client: AsyncClient, session_factory: async_sessionmaker[AsyncSession], auth_headers: dict[str, str]
) -> None:
    me = (await client.get("/api/v1/users/me", headers=auth_headers)).json()
    assert "is_superadmin" not in me and "role" not in me
    ctx = await make_superadmin(client, session_factory, admin_password=False)
    assert (await client.get("/api/v1/users/me", headers=ctx.headers)).json()["is_superadmin"] is True


async def test_no_api_can_change_a_role(client: AsyncClient, auth_headers: dict[str, str], db: AsyncSession) -> None:
    resp = await client.patch("/api/v1/users/me", headers=auth_headers, json={"role": "superadmin"})
    assert resp.status_code == 422
    assert await db.scalar(select(User.role)) == UserRole.user
    import importlib
    import pkgutil

    import app.api.v1 as v1

    paths = []
    for info in pkgutil.iter_modules(v1.__path__):
        module = importlib.import_module(f"app.api.v1.{info.name}")
        for router in (getattr(module, n) for n in dir(module) if n.endswith("router") and n != "api_router"):
            paths += [getattr(r, "path", "") for r in router.routes]
    assert len(paths) > 50 and not any("role" in p for p in paths)


# --- 2FA, admin password, step-up -----------------------------------------------------------


async def test_superadmin_without_2fa_gets_2fa_required(client: AsyncClient, session_factory: async_sessionmaker[AsyncSession]) -> None:
    ctx = await make_superadmin(client, session_factory, two_fa=False, admin_password=False)
    state = (await client.get(f"{ADMIN}/session", headers=ctx.headers)).json()
    assert state["two_factor_enabled"] is False and state["unlocked"] is False
    resp = await client.get(f"{ADMIN}/status", headers=ctx.headers)
    assert resp.status_code == 403 and resp.json() == {"detail": "2FA required", "code": "2fa_required"}
    resp = await client.post(f"{ADMIN}/session", headers=ctx.headers, json={"password": ADMIN_PASSWORD, "code": "123456"})
    assert resp.json()["code"] == "2fa_required"


async def test_admin_password_is_needed_before_anything(client: AsyncClient, session_factory: async_sessionmaker[AsyncSession]) -> None:
    ctx = await make_superadmin(client, session_factory, admin_password=False)
    for method, path in admin_routes():
        if path.endswith("/session"):
            continue
        resp = await client.request(method, path, headers=ctx.headers, json={})
        assert resp.status_code == 403 and resp.json()["code"] == "admin_password_required", (method, path)
    code = await fresh_code(session_factory, ctx.secret)
    resp = await client.post(f"{ADMIN}/session", headers=ctx.headers, json={"password": ADMIN_PASSWORD, "code": code})
    assert resp.status_code == 403 and resp.json()["code"] == "admin_password_not_set"


async def test_unlock_with_password_and_code(
    client: AsyncClient, session_factory: async_sessionmaker[AsyncSession], db: AsyncSession
) -> None:
    ctx = await make_superadmin(client, session_factory)
    code = await fresh_code(session_factory, ctx.secret)
    wrong_pw = await client.post(f"{ADMIN}/session", headers=ctx.headers, json={"password": PASSWORD, "code": code})
    assert wrong_pw.status_code == 401 and wrong_pw.json()["code"] == "admin_invalid"
    wrong_code = await client.post(f"{ADMIN}/session", headers=ctx.headers, json={"password": ADMIN_PASSWORD, "code": "000000"})
    assert wrong_code.status_code == 401
    state = await unlock(client, session_factory, ctx)
    assert state["unlocked"] is True and state["session_minutes"] == 30
    expires = datetime.fromisoformat(state["expires_at"])
    assert timedelta(minutes=29) < expires - datetime.now(UTC) <= timedelta(minutes=30)
    assert (await client.get(f"{ADMIN}/status", headers=ctx.headers)).status_code == 200
    assert await count(db, AuditEvent.admin_login_failed) == 2
    assert await count(db, AuditEvent.admin_login_success) == 1


async def test_a_used_totp_code_is_not_accepted_again(client: AsyncClient, session_factory: async_sessionmaker[AsyncSession]) -> None:
    ctx = await make_superadmin(client, session_factory)
    code = await fresh_code(session_factory, ctx.secret)
    body = {"password": ADMIN_PASSWORD, "code": code}
    assert (await client.post(f"{ADMIN}/session", headers=ctx.headers, json=body)).status_code == 200
    assert (await client.post(f"{ADMIN}/session", headers=ctx.headers, json=body)).status_code == 401


async def test_admin_api_is_rate_limited_per_minute_but_not_the_session_check(
    client: AsyncClient, session_factory: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch,
) -> None:
    ctx = await make_superadmin(client, session_factory)
    await unlock(client, session_factory, ctx)
    monkeypatch.setattr(settings, "ADMIN_REQUESTS_PER_MINUTE", 4)  # the unlock above was the 1st
    for _ in range(10):  # the page gate's check is free
        assert (await client.get(f"{ADMIN}/session", headers=ctx.headers)).status_code == 200
    statuses = [(await client.get(f"{ADMIN}/invites", headers=ctx.headers)).status_code for _ in range(4)]
    assert statuses == [200, 200, 200, 429]
    assert (await client.get(f"{ADMIN}/session", headers=ctx.headers)).status_code == 200


async def test_five_failures_lock_admin_for_an_hour(
    client: AsyncClient, session_factory: async_sessionmaker[AsyncSession], db: AsyncSession,
    redis: fakeredis.FakeAsyncRedis,
) -> None:
    ctx = await make_superadmin(client, session_factory)
    for _ in range(4):
        resp = await client.post(f"{ADMIN}/session", headers=ctx.headers, json={"password": "wrong-" * 4, "code": "123456"})
        assert resp.status_code == 401
    resp = await client.post(f"{ADMIN}/session", headers=ctx.headers, json={"password": "wrong-" * 4, "code": "123456"})
    assert resp.status_code == 429 and resp.json()["code"] == "admin_locked"
    assert 3500 <= int(resp.headers["Retry-After"]) <= 3600
    code = await fresh_code(session_factory, ctx.secret)
    resp = await client.post(f"{ADMIN}/session", headers=ctx.headers, json={"password": ADMIN_PASSWORD, "code": code})
    assert resp.status_code == 429  # even the right password, until the hour is over
    assert await count(db, AuditEvent.admin_locked) == 1
    outbox = [json.loads(m) for m in await redis.lrange(admin_notify.OUTBOX, 0, -1)]
    assert any("Admin locked" in m["text"] for m in outbox)
    assert ADMIN_PASSWORD not in json.dumps(outbox)


async def test_admin_session_is_fixed_30_minutes_and_survives_refresh_unchanged(
    client: AsyncClient, session_factory: async_sessionmaker[AsyncSession], db: AsyncSession, boss: SimpleNamespace
) -> None:
    before = (await client.get(f"{ADMIN}/session", headers=boss.headers)).json()["expires_at"]
    refreshed = await client.post("/api/v1/auth/refresh", json={"refresh_token": boss.refresh})
    assert refreshed.status_code == 200
    headers = bearer(refreshed.json()["access_token"])
    after = (await client.get(f"{ADMIN}/session", headers=headers)).json()
    assert after["unlocked"] is True and after["expires_at"] == before  # copied, not extended
    # Past the end time: locked again.
    await db.execute(update(Session).values(admin_until=datetime.now(UTC) - timedelta(seconds=1)))
    await db.commit()
    resp = await client.get(f"{ADMIN}/status", headers=headers)
    assert resp.status_code == 403 and resp.json()["code"] == "admin_password_required"


async def test_logout_and_lock_end_the_admin_session(
    client: AsyncClient, session_factory: async_sessionmaker[AsyncSession], db: AsyncSession, boss: SimpleNamespace
) -> None:
    assert (await client.delete(f"{ADMIN}/session", headers=boss.headers)).status_code == 204
    assert (await client.get(f"{ADMIN}/status", headers=boss.headers)).status_code == 403
    assert await count(db, AuditEvent.admin_logout) == 1
    await unlock(client, session_factory, boss)
    await client.post("/api/v1/auth/logout", json={"refresh_token": boss.refresh})
    db.expire_all()
    assert all(s.admin_until is None for s in await db.scalars(select(Session)))


# --- single superadmin, admin password rules (CLI) ---------------------------------------------


async def test_exactly_one_superadmin(client: AsyncClient, session_factory: async_sessionmaker[AsyncSession], db: AsyncSession) -> None:
    await register_user(client, email="first@example.com")
    await register_user(client, email="second@example.com")
    async with session_factory() as s:
        await admin_auth.promote(s, "first@example.com")
    async with session_factory() as s:
        with pytest.raises(admin_auth.AdminSetupError, match="already exists"):
            await admin_auth.promote(s, "second@example.com")
    async with session_factory() as s:
        new, old = await admin_auth.promote(s, "second@example.com", replace=True)
        assert new.email == "second@example.com" and old is not None and old.email == "first@example.com"
    roles = dict((await db.execute(select(User.email, User.role))).all())
    assert roles == {"first@example.com": UserRole.user, "second@example.com": UserRole.superadmin}
    assert await count(db, AuditEvent.admin_role_changed) == 3
    # The database itself refuses a second one.
    with pytest.raises(IntegrityError):
        await db.execute(update(User).values(role=UserRole.superadmin))
        await db.commit()
    await db.rollback()
    async with session_factory() as s:
        await admin_auth.demote(s)
    assert await db.scalar(select(func.count()).select_from(User).where(User.role == UserRole.superadmin)) == 0


async def test_admin_password_rules(client: AsyncClient, session_factory: async_sessionmaker[AsyncSession]) -> None:
    async with session_factory() as s:
        with pytest.raises(admin_auth.AdminSetupError, match="no superadmin"):
            await admin_auth.set_admin_password(s, ADMIN_PASSWORD)
    await make_superadmin(client, session_factory, admin_password=False)
    async with session_factory() as s:
        with pytest.raises(admin_auth.AdminSetupError, match="at least 16"):
            await admin_auth.set_admin_password(s, "short-password")
    long_login = "correct horse battery staple!"
    await client.post("/api/v1/auth/2fa/disable")  # noop; the login password below is the account's
    async with session_factory() as s:
        await s.execute(update(User).values(password_hash=admin_auth.hash_password(long_login)))
        await s.commit()
    async with session_factory() as s:
        with pytest.raises(admin_auth.AdminSetupError, match="different from the login password"):
            await admin_auth.set_admin_password(s, long_login)
    async with session_factory() as s:
        await admin_auth.set_admin_password(s, ADMIN_PASSWORD)
        stored = (await s.execute(select(admin_auth.AdminCredential.password_hash))).scalar_one()
    assert stored.startswith("$argon2id$") and ADMIN_PASSWORD not in stored


async def test_cli_promote_and_show(client: AsyncClient, session_factory: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    from app.scripts import admin as cli

    await register_user(client, email=BOSS)
    monkeypatch.setattr("app.core.database.SessionLocal", session_factory)

    async def no_dispose() -> None:
        return None

    monkeypatch.setattr("app.core.database.engine", SimpleNamespace(dispose=no_dispose))
    assert await cli._promote(BOSS, False) == 0
    assert await cli._promote("nobody@example.com", False) == 2
    assert await cli._show() == 0
    out = capsys.readouterr().out
    assert f"{BOSS} is now the superadmin" in out and "2FA: OFF" in out


# --- invites ---------------------------------------------------------------------------------


async def test_invites_create_list_revoke_and_use(
    client: AsyncClient, boss: SimpleNamespace, db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    resp = await client.post(f"{ADMIN}/invites", headers=boss.headers, json={"count": 2, "days": 30, "note": "beta"})
    assert resp.status_code == 201, resp.text
    created = resp.json()["items"]
    assert len(created) == 2
    first = created[0]
    assert first["link"] == f"{settings.SITE_URL}/register?invite={first['code']}"
    assert first["prefix"] == first["code"][:4] and first["status"] == "unused"

    listed = (await client.get(f"{ADMIN}/invites", headers=boss.headers)).json()["items"]
    assert len(listed) == 2 and all("code" not in i and "link" not in i and "code_hash" not in i for i in listed)

    monkeypatch.setattr(settings, "REGISTRATION_MODE", "invite")
    resp = await client.post("/api/v1/auth/register", json={
        "email": "friend@example.com", "password": PASSWORD, "display_name": "Friend", "invite_code": first["code"]})
    assert resp.status_code == 201, resp.text
    used = (await client.get(f"{ADMIN}/invites", params={"status": "used"}, headers=boss.headers)).json()["items"]
    assert [(i["id"], i["used_by_email"]) for i in used] == [(first["id"], "friend@example.com")]

    other = created[1]["id"]
    assert (await client.post(f"{ADMIN}/invites/{other}/revoke", headers=boss.headers)).json()["status"] == "revoked"
    again = await client.post(f"{ADMIN}/invites/{other}/revoke", headers=boss.headers)
    assert again.status_code == 409
    assert [i["id"] for i in (await client.get(f"{ADMIN}/invites", params={"status": "revoked"}, headers=boss.headers)).json()["items"]] == [other]
    assert (await client.get(f"{ADMIN}/invites", params={"status": "unused"}, headers=boss.headers)).json()["items"] == []
    assert await count(db, AuditEvent.admin_invite_created) == 1
    assert await count(db, AuditEvent.admin_invite_revoked) == 1


@pytest.mark.parametrize("body", [{"count": 0}, {"count": 21}, {"days": 0}, {"days": 91}, {"note": "x" * 101}])
async def test_invite_limits(client: AsyncClient, boss: SimpleNamespace, body: dict) -> None:
    assert (await client.post(f"{ADMIN}/invites", headers=boss.headers, json=body)).status_code == 422


async def test_invite_without_expiry_and_expired_filter(client: AsyncClient, boss: SimpleNamespace, db: AsyncSession) -> None:
    item = (await client.post(f"{ADMIN}/invites", headers=boss.headers, json={"days": None})).json()["items"][0]
    assert item["expires_at"] is None
    await db.execute(update(InviteCode).values(expires_at=datetime.now(UTC) - timedelta(days=1)))
    await db.commit()
    expired = (await client.get(f"{ADMIN}/invites", params={"status": "expired"}, headers=boss.headers)).json()["items"]
    assert [i["id"] for i in expired] == [item["id"]]


# --- access requests -------------------------------------------------------------------------

REQUEST = {"name": "Dana", "email": "dana@example.com", "reason": "I follow Korean stocks.", "language": "ko",
           "telegram_username": "@dana_tg"}


async def test_access_request_is_stored_and_the_superadmin_is_told(
    client: AsyncClient, db: AsyncSession, redis: fakeredis.FakeAsyncRedis
) -> None:
    resp = await client.post("/api/v1/access-requests", json=REQUEST)
    assert resp.status_code == 202 and resp.json() == {"status": "received"}
    stored = await db.scalar(select(AccessRequest))
    assert stored is not None and stored.status == "pending" and stored.telegram_username == "dana_tg"
    [message] = [json.loads(m) for m in await redis.lrange(admin_notify.OUTBOX, 0, -1)]
    assert "<b>New access request</b> from Dana (dana@example.com) (Telegram @dana_tg)" in message["text"]
    buttons = message["reply_markup"]["inline_keyboard"][0]
    assert [b["text"] for b in buttons] == ["Approve", "Reject"]
    assert buttons[0]["callback_data"] == f"adm:ap:{stored.id}"
    assert await count(db, AuditEvent.access_requested) == 1


async def test_access_request_html_is_escaped(client: AsyncClient, redis: fakeredis.FakeAsyncRedis) -> None:
    await client.post("/api/v1/access-requests", json=REQUEST | {"name": "<b>x</b>", "reason": "<a href=x>y</a>"})
    message = json.loads((await redis.lrange(admin_notify.OUTBOX, 0, -1))[0])
    assert "<b>x</b>" not in message["text"] and "&lt;a href=x&gt;" in message["text"]


async def test_access_request_honeypot_limits_and_no_account_probe(
    client: AsyncClient, db: AsyncSession, auth_headers: dict[str, str]
) -> None:
    bot_fill = await client.post("/api/v1/access-requests", json=REQUEST | {"website": "http://spam"})
    assert bot_fill.status_code == 202
    assert await db.scalar(select(func.count()).select_from(AccessRequest)) == 0
    # alice@example.com has an account: the answer is the same as for anyone.
    existing = await client.post("/api/v1/access-requests", json=REQUEST | {"email": "alice@example.com"})
    assert existing.status_code == 202 and existing.json() == bot_fill.json()
    # 3 per IP per hour (the honeypot one counted too).
    third = await client.post("/api/v1/access-requests", json=REQUEST)
    assert third.status_code == 202
    fourth = await client.post("/api/v1/access-requests", json=REQUEST | {"email": "other@example.com"})
    assert fourth.status_code == 429


async def test_access_request_per_email_limit_is_silent(client: AsyncClient, db: AsyncSession, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "ACCESS_REQUESTS_PER_IP_PER_HOUR", 100)
    for _ in range(4):
        assert (await client.post("/api/v1/access-requests", json=REQUEST)).status_code == 202
    assert await db.scalar(select(func.count()).select_from(AccessRequest)) == 2


@pytest.mark.parametrize("change", [{"reason": "x" * 501}, {"reason": ""}, {"email": "nope"}, {"telegram_username": "a b"},
                                    {"name": "x" * 81}, {"language": "de"}])
async def test_access_request_validation(client: AsyncClient, change: dict) -> None:
    assert (await client.post("/api/v1/access-requests", json=REQUEST | change)).status_code == 422


async def test_approve_creates_a_14_day_invite_and_reject_keeps_a_note(
    client: AsyncClient, boss: SimpleNamespace, db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "ACCESS_REQUESTS_PER_IP_PER_HOUR", 100)
    await client.post("/api/v1/access-requests", json=REQUEST)
    await client.post("/api/v1/access-requests", json=REQUEST | {"email": "eve@example.com", "name": "Eve"})
    pending = (await client.get(f"{ADMIN}/requests", headers=boss.headers)).json()["items"]
    assert [r["name"] for r in pending] == ["Eve", "Dana"]
    dana = next(r for r in pending if r["name"] == "Dana")
    eve = next(r for r in pending if r["name"] == "Eve")

    resp = await client.post(f"{ADMIN}/requests/{dana['id']}/approve", headers=boss.headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["request"]["status"] == "approved" and body["invite"]["link"].endswith(body["invite"]["code"])
    expires = datetime.fromisoformat(body["invite"]["expires_at"])
    assert timedelta(days=13, hours=23) < expires - datetime.now(UTC) <= timedelta(days=14)
    request_row = await db.scalar(select(AccessRequest).where(AccessRequest.email == "dana@example.com"))
    assert request_row is not None and str(request_row.invite_id) == body["invite"]["id"]
    assert (await client.post(f"{ADMIN}/requests/{dana['id']}/approve", headers=boss.headers)).status_code == 409

    rejected = await client.post(f"{ADMIN}/requests/{eve['id']}/reject", headers=boss.headers, json={"note": "not now"})
    assert rejected.json()["status"] == "rejected" and rejected.json()["decision_note"] == "not now"
    assert (await client.get(f"{ADMIN}/requests", headers=boss.headers)).json()["items"] == []
    all_ = (await client.get(f"{ADMIN}/requests", params={"status": "all"}, headers=boss.headers)).json()["items"]
    assert {r["status"] for r in all_} == {"approved", "rejected"}
    assert await count(db, AuditEvent.admin_request_approved) == 1
    assert await count(db, AuditEvent.admin_request_rejected) == 1
    assert (await client.post(f"{ADMIN}/requests/{uuid.uuid4()}/approve", headers=boss.headers)).status_code == 404


# --- users -----------------------------------------------------------------------------------


async def test_users_list_search_and_hidden_fields(client: AsyncClient, boss: SimpleNamespace) -> None:
    await register_user(client, email="carol@example.com")
    body = (await client.get(f"{ADMIN}/users", headers=boss.headers)).json()
    assert body["total"] == 2
    found = (await client.get(f"{ADMIN}/users", params={"q": "CAROL"}, headers=boss.headers)).json()
    assert [u["email"] for u in found["items"]] == ["carol@example.com"]
    assert (await client.get(f"{ADMIN}/users", params={"q": "%"}, headers=boss.headers)).json()["total"] == 0
    row = found["items"][0]
    assert set(row) == {"id", "email", "display_name", "created_at", "last_login_at", "is_2fa_enabled",
                        "telegram_linked", "role", "is_active"}
    text = json.dumps(body)
    assert "argon2" not in text and "totp" not in text and str(BOSS_TG) not in text
    boss_row = next(u for u in body["items"] if u["email"] == BOSS)
    assert boss_row["role"] == "superadmin" and boss_row["last_login_at"] is not None


async def test_disable_revokes_sessions_and_blocks_login(client: AsyncClient, boss: SimpleNamespace, db: AsyncSession) -> None:
    await register_user(client, email="carol@example.com")
    carol_tokens = await login_user(client, email="carol@example.com")
    carol_id = await db.scalar(select(User.id).where(User.email == "carol@example.com"))
    resp = await client.post(f"{ADMIN}/users/{carol_id}/disable", headers=boss.headers)
    assert resp.status_code == 200 and resp.json()["is_active"] is False
    assert (await client.get("/api/v1/users/me", headers=bearer(carol_tokens["access_token"]))).status_code == 401
    assert (await client.post("/api/v1/auth/refresh", json={"refresh_token": carol_tokens["refresh_token"]})).status_code == 401
    assert (await client.post("/api/v1/auth/login", json={"email": "carol@example.com", "password": PASSWORD})).status_code == 401
    assert (await client.post(f"{ADMIN}/users/{carol_id}/enable", headers=boss.headers)).json()["is_active"] is True
    assert (await client.post("/api/v1/auth/login", json={"email": "carol@example.com", "password": PASSWORD})).status_code == 200
    revoked = await client.post(f"{ADMIN}/users/{carol_id}/revoke-sessions", headers=boss.headers)
    assert revoked.json() == {"revoked": 1}
    for event in (AuditEvent.admin_user_disabled, AuditEvent.admin_user_enabled, AuditEvent.admin_sessions_revoked):
        assert await count(db, event) == 1


async def test_the_superadmin_cannot_disable_themselves(client: AsyncClient, boss: SimpleNamespace, db: AsyncSession) -> None:
    boss_id = await db.scalar(select(User.id).where(User.email == BOSS))
    resp = await client.post(f"{ADMIN}/users/{boss_id}/disable", headers=boss.headers)
    assert resp.status_code == 400 and resp.json()["code"] == "cannot_disable_self"
    assert (await client.post(f"{ADMIN}/users/{uuid.uuid4()}/disable", headers=boss.headers)).status_code == 404


# --- audit log -------------------------------------------------------------------------------


async def test_audit_filters_and_cursor(client: AsyncClient, boss: SimpleNamespace) -> None:
    first = (await client.get(f"{ADMIN}/audit", params={"limit": 2}, headers=boss.headers)).json()
    assert len(first["items"]) == 2 and first["next_cursor"] is not None
    second = (await client.get(f"{ADMIN}/audit", params={"limit": 2, "cursor": first["next_cursor"]}, headers=boss.headers)).json()
    assert all(i["id"] < first["next_cursor"] for i in second["items"])
    logins = (await client.get(f"{ADMIN}/audit", params={"event": "admin_login_success"}, headers=boss.headers)).json()
    assert [i["event"] for i in logins["items"]] == ["admin_login_success"] and logins["items"][0]["email"] == BOSS
    nobody = (await client.get(f"{ADMIN}/audit", params={"email": "x@example.com"}, headers=boss.headers)).json()
    assert nobody["items"] == []
    future = (datetime.now(UTC) + timedelta(days=1)).isoformat()
    assert (await client.get(f"{ADMIN}/audit", params={"since": future}, headers=boss.headers)).json()["items"] == []
    assert (await client.get(f"{ADMIN}/audit", params={"event": "nope"}, headers=boss.headers)).status_code == 422


# --- status ----------------------------------------------------------------------------------


def _self_signed(days: int) -> bytes:
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "example.com")])
    now = datetime.now(UTC)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(1).not_valid_before(now - timedelta(days=1)).not_valid_after(now + timedelta(days=days))
            .sign(key, hashes.SHA256()))
    from cryptography.hazmat.primitives.serialization import Encoding

    return cert.public_bytes(Encoding.PEM)


async def test_status_shape(
    client: AsyncClient, boss: SimpleNamespace, redis: fakeredis.FakeAsyncRedis, tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    (tmp_path / "cert.pem").write_bytes(_self_signed(60))
    (tmp_path / "backup.json").write_text(json.dumps({
        "finished_at": (datetime.now(UTC) - timedelta(hours=3)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "file": "gis-x.dump.age", "size_bytes": 1234, "tables": 12, "encrypted": True, "offsite": True}))
    monkeypatch.setattr(settings, "STATE_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "APP_VERSION", "v1.1.0")
    now = datetime.now(UTC).isoformat()
    await redis.set("status:check_alerts", json.dumps({"at": now, "summary": "check_alerts: alerts=0"}))
    await redis.set("status:bot", json.dumps({"at": (datetime.now(UTC) - timedelta(minutes=10)).isoformat(), "mode": "polling"}))
    await redis.set("ratelimit:login:ip:198.51.100.9", "25")

    resp = await client.get(f"{ADMIN}/status", headers=boss.headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert set(body) == {"generated_at", "level", "services", "database", "redis", "providers", "alerts", "security", "host", "app", "paper"}
    levels = {s["name"]: s["level"] for s in body["services"]}
    assert levels == {"backend": "ok", "worker": "ok", "bot": "error"}  # bot: 10 min > 3 x 60 s
    assert set(body["database"]["rows"]) == {"users", "watchlists", "alerts", "notifications"}
    assert body["database"]["rows"]["users"] == 1
    assert [p["name"] for p in body["providers"]["items"]] == ["finnhub", "massive"]
    assert body["providers"]["items"][0]["limit_per_minute"] == settings.FINNHUB_CALLS_PER_MINUTE
    assert set(body["alerts"]["notifications_24h"]) == {"queued", "sent", "failed", "expired"}
    assert body["security"]["rate_limited_ips"] == 1
    assert 0 < len(body["security"]["recent_events"]) <= 20
    assert body["app"]["version"] == "v1.1.0"
    assert 58 <= body["app"]["certificate"]["days_left"] <= 60 and body["app"]["certificate"]["level"] == "ok"
    assert body["app"]["backup"]["level"] == "ok" and body["app"]["backup"]["age_hours"] == pytest.approx(3, abs=0.2)
    assert body["level"] == "error"
    assert ("stale:bot" in [k for k, _ in admin_status.issues(body)])


def test_status_issues_cover_every_alert(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "cert.pem").write_bytes(_self_signed(5))
    (tmp_path / "backup.json").write_text(json.dumps({"finished_at": "2020-01-01T00:00:00Z"}))
    now = datetime.now(UTC)
    snapshot = {
        "services": [{"name": "worker", "level": "error", "age_seconds": 900}],
        "redis": {"percent": 91.0},
        "host": {"mem_available": 50 * 1024 * 1024},
        "providers": {"items": [{"name": "finnhub", "rate_limited_last_hour": 7}]},
        "app": {"certificate": admin_status.certificate(str(tmp_path), now), "backup": admin_status.backup(str(tmp_path), now)},
    }
    keys = [k for k, _ in admin_status.issues(snapshot)]
    assert keys == ["stale:worker", "redis_memory", "host_memory", "provider_rate_limit:finnhub", "certificate", "backup"]


def test_host_reads_proc_files(tmp_path: Path) -> None:
    (tmp_path / "meminfo").write_text("MemTotal: 903000 kB\nMemAvailable: 300000 kB\nSwapTotal: 4194300 kB\nSwapFree: 4000000 kB\n")
    (tmp_path / "uptime").write_text("12345.67 2000.00\n")
    out = admin_status.host(str(tmp_path), str(tmp_path / "meminfo"), str(tmp_path / "uptime"))
    assert out["mem_available"] == 300000 * 1024 and out["uptime_seconds"] == 12345 and out["level"] == "ok"
    assert out["disk_free"] and out["disk_total"]
    assert admin_status.host(str(tmp_path), str(tmp_path / "missing"))["level"] == "unknown"


def test_missing_state_files_show_as_problems(tmp_path: Path) -> None:
    now = datetime.now(UTC)
    assert admin_status.certificate("", now) is None and admin_status.backup("", now) is None
    assert admin_status.certificate(str(tmp_path), now)["level"] == "unknown"
    assert admin_status.backup(str(tmp_path), now)["level"] == "error"


# --- admin alerts and the Telegram outbox ------------------------------------------------------


async def test_alert_once_per_issue_per_hour(redis: fakeredis.FakeAsyncRedis) -> None:
    assert await admin_notify.alert_once(redis, "redis_memory", "Redis at 90%") is True
    assert await admin_notify.alert_once(redis, "redis_memory", "Redis at 91%") is False
    assert await admin_notify.alert_once(redis, "host_memory", "low") is True
    assert await redis.llen(admin_notify.OUTBOX) == 2
    assert 3500 < await redis.ttl(admin_notify.ALERTED + "redis_memory") <= 3600


async def test_admin_watch_job_queues_each_issue_once(
    session_factory: async_sessionmaker[AsyncSession], redis: fakeredis.FakeAsyncRedis, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx = {"session_factory": session_factory, "app_redis": redis}
    first = await worker.admin_watch(ctx)
    second = await worker.admin_watch(ctx)
    assert "queued=2" in first  # worker and bot have never sent a heartbeat
    assert "queued=0" in second


async def test_deliver_sends_to_the_superadmin_only(
    client: AsyncClient, session_factory: async_sessionmaker[AsyncSession], redis: fakeredis.FakeAsyncRedis,
    respx_mock: respx.MockRouter,
) -> None:
    sender = build_sender()
    route = respx_mock.post(SEND_URL).mock(return_value=httpx.Response(200, json={"ok": True, "result": {}}))
    await admin_notify.queue(redis, "hello", buttons=[[{"text": "Approve", "callback_data": "adm:ap:x"}]])
    assert await admin_notify.deliver(session_factory, redis, sender) == 0  # no superadmin yet: waits
    assert await redis.llen(admin_notify.OUTBOX) == 1
    await make_superadmin(client, session_factory, admin_password=False, telegram_id=BOSS_TG)
    assert await admin_notify.deliver(session_factory, redis, sender) == 1
    sent = json.loads(route.calls[0].request.content)
    assert sent["chat_id"] == BOSS_TG and sent["reply_markup"]["inline_keyboard"][0][0]["text"] == "Approve"
    assert await redis.llen(admin_notify.OUTBOX) == 0


async def test_deliver_keeps_the_message_when_telegram_fails(
    client: AsyncClient, session_factory: async_sessionmaker[AsyncSession], redis: fakeredis.FakeAsyncRedis,
    respx_mock: respx.MockRouter,
) -> None:
    respx_mock.post(SEND_URL).mock(return_value=httpx.Response(500, json={"ok": False}))
    await make_superadmin(client, session_factory, admin_password=False, telegram_id=BOSS_TG)
    await admin_notify.queue(redis, "hello")
    assert await admin_notify.deliver(session_factory, redis, build_sender()) == 0
    assert await redis.llen(admin_notify.OUTBOX) == 1


# --- the bot's admin routes --------------------------------------------------------------------


async def test_bot_admin_routes_are_404_for_everyone_else(client: AsyncClient, session_factory: async_sessionmaker[AsyncSession]) -> None:
    for path in ("/admin/state", "/admin/status", "/admin/invites", "/admin/requests"):
        assert (await client.get(f"{INTERNAL}{path}", headers=bot(123456))).json() == NOT_FOUND
    await make_superadmin(client, session_factory, telegram_id=BOSS_TG)
    assert (await client.post(f"{INTERNAL}/admin/unlock", headers=bot(123456), json={"secret": "123456"})).status_code == 404
    assert (await client.get(f"{INTERNAL}/admin/state", headers=bot(BOSS_TG))).status_code == 200
    assert (await client.get(f"{INTERNAL}/admin/state", headers={"X-Telegram-Id": str(BOSS_TG)})).status_code == 401


async def test_bot_unlock_with_totp_then_commands(
    client: AsyncClient, session_factory: async_sessionmaker[AsyncSession], db: AsyncSession
) -> None:
    ctx = await make_superadmin(client, session_factory, telegram_id=BOSS_TG)
    state = (await client.get(f"{INTERNAL}/admin/state", headers=bot(BOSS_TG))).json()
    assert state == {"unlocked": False, "seconds_left": 0, "locked_seconds": 0, "method": "totp"}
    locked = await client.post(f"{INTERNAL}/admin/invites", headers=bot(BOSS_TG), json={})
    assert locked.status_code == 403 and locked.json()["code"] == "admin_bot_locked"

    code = await fresh_code(session_factory, ctx.secret)
    resp = await client.post(f"{INTERNAL}/admin/unlock", headers=bot(BOSS_TG), json={"secret": code})
    assert resp.status_code == 200 and 890 <= resp.json()["seconds_left"] <= 900
    # The same code again is a replay.
    assert (await client.post(f"{INTERNAL}/admin/unlock", headers=bot(BOSS_TG), json={"secret": code})).status_code == 401

    invite = (await client.post(f"{INTERNAL}/admin/invites", headers=bot(BOSS_TG), json={"days": 7, "note": "tg"})).json()
    assert invite["link"].endswith(invite["code"]) and invite["note"] == "tg"
    assert [i["id"] for i in (await client.get(f"{INTERNAL}/admin/invites", headers=bot(BOSS_TG))).json()["items"]] == [invite["id"]]
    revoked = await client.post(f"{INTERNAL}/admin/invites/{invite['id'][:8]}/revoke", headers=bot(BOSS_TG))
    assert revoked.json()["status"] == "revoked"
    assert (await client.get(f"{INTERNAL}/admin/status", headers=bot(BOSS_TG))).status_code == 200

    assert (await client.post(f"{INTERNAL}/admin/lock", headers=bot(BOSS_TG))).json()["unlocked"] is False
    assert (await client.get(f"{INTERNAL}/admin/requests", headers=bot(BOSS_TG))).status_code == 403
    assert await count(db, AuditEvent.admin_bot_unlock) == 1
    assert await count(db, AuditEvent.admin_bot_lock) == 1
    rows = list(await db.scalars(select(AuditLog).where(AuditLog.event == AuditEvent.admin_invite_created)))
    assert rows[0].details["channel"] == "telegram"


async def test_bot_three_failures_lock_for_an_hour(
    client: AsyncClient, session_factory: async_sessionmaker[AsyncSession], db: AsyncSession
) -> None:
    ctx = await make_superadmin(client, session_factory, telegram_id=BOSS_TG)
    for expected in (401, 401, 429):
        resp = await client.post(f"{INTERNAL}/admin/unlock", headers=bot(BOSS_TG), json={"secret": "000000"})
        assert resp.status_code == expected
    code = await fresh_code(session_factory, ctx.secret)
    assert (await client.post(f"{INTERNAL}/admin/unlock", headers=bot(BOSS_TG), json={"secret": code})).status_code == 429
    assert await count(db, AuditEvent.admin_bot_unlock_failed) == 3
    assert await count(db, AuditEvent.admin_locked) == 1
    # The web lock is separate.
    resp = await client.post(f"{ADMIN}/session", headers=ctx.headers,
                             json={"password": ADMIN_PASSWORD, "code": await fresh_code(session_factory, ctx.secret)})
    assert resp.status_code == 200


async def test_bot_unlock_with_the_admin_password(
    client: AsyncClient, session_factory: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "ADMIN_BOT_UNLOCK", "password")
    await make_superadmin(client, session_factory, telegram_id=BOSS_TG)
    assert (await client.post(f"{INTERNAL}/admin/unlock", headers=bot(BOSS_TG), json={"secret": PASSWORD})).status_code == 401
    resp = await client.post(f"{INTERNAL}/admin/unlock", headers=bot(BOSS_TG), json={"secret": ADMIN_PASSWORD})
    assert resp.status_code == 200 and resp.json()["method"] == "password"


async def test_bot_approve_needs_the_unlock_server_side(
    client: AsyncClient, session_factory: async_sessionmaker[AsyncSession], db: AsyncSession
) -> None:
    ctx = await make_superadmin(client, session_factory, telegram_id=BOSS_TG)
    await client.post("/api/v1/access-requests", json=REQUEST)
    request_id = await db.scalar(select(AccessRequest.id))
    forged = await client.post(f"{INTERNAL}/admin/requests/{request_id}/approve", headers=bot(BOSS_TG))
    assert forged.status_code == 403  # a button press while locked does nothing
    other = await client.post(f"{INTERNAL}/admin/requests/{request_id}/approve", headers=bot(999))
    assert other.status_code == 404
    code = await fresh_code(session_factory, ctx.secret)
    await client.post(f"{INTERNAL}/admin/unlock", headers=bot(BOSS_TG), json={"secret": code})
    pending = (await client.get(f"{INTERNAL}/admin/requests", headers=bot(BOSS_TG))).json()["items"]
    assert [r["id"] for r in pending] == [str(request_id)]
    approved = await client.post(f"{INTERNAL}/admin/requests/{request_id}/approve", headers=bot(BOSS_TG))
    assert approved.status_code == 200 and "/register?invite=" in approved.json()["invite"]["link"]


async def test_bot_heartbeat(client: AsyncClient, redis: fakeredis.FakeAsyncRedis) -> None:
    resp = await client.post(f"{INTERNAL}/heartbeat", headers=bot(), json={"mode": "polling"})
    assert resp.status_code == 204
    value = json.loads(await redis.get("status:bot"))
    assert value["mode"] == "polling" and time.time() - datetime.fromisoformat(value["at"]).timestamp() < 5
    assert (await client.post(f"{INTERNAL}/heartbeat", json={})).status_code == 401
