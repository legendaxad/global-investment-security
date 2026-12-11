"""REGISTRATION_MODE (open, invite, closed) and the single-use invite codes."""

from datetime import timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

import app.core.database
from app.core.config import Settings, settings
from app.models import AuditEvent, AuditLog, InviteCode, User
from app.models.base import utcnow
from app.scripts import invites as invites_script
from app.services import invites
from tests.conftest import PASSWORD

AUTH = "/api/v1/auth"


def body(email: str = "invited@example.com", code: str | None = None) -> dict:
    data = {"email": email, "password": PASSWORD, "display_name": "Invited"}
    if code is not None:
        data["invite_code"] = code
    return data


@pytest.fixture
def invite_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "REGISTRATION_MODE", "invite")


async def one_code(db: AsyncSession, **kwargs: object) -> str:
    [(_, code)] = await invites.create(db, **kwargs)  # type: ignore[arg-type]
    return code


# --- settings -------------------------------------------------------------


def test_default_mode_is_invite_in_production_open_elsewhere() -> None:
    assert Settings(ENV="development", REGISTRATION_MODE="").registration_mode == "open"
    assert Settings(ENV="test").registration_mode == "open"
    prod = {"ENV": "production", "JWT_SECRET": "x" * 40, "TOTP_ENCRYPTION_KEY": "A" * 43 + "="}
    assert Settings(**prod).registration_mode == "invite"
    # Open sign-up in production needs the Turnstile secret (v1.1.1).
    with pytest.raises(ValueError, match="TURNSTILE_SECRET_KEY"):
        Settings(**prod, REGISTRATION_MODE="Open")
    opened = Settings(**prod, REGISTRATION_MODE="Open", TURNSTILE_SECRET_KEY="0x4AAAAAAA-test-secret")
    assert opened.registration_mode == "open"
    with pytest.raises(ValueError):
        Settings(REGISTRATION_MODE="public")


async def test_registration_info_endpoint(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    for mode in ("open", "invite", "closed"):
        monkeypatch.setattr(settings, "REGISTRATION_MODE", mode)
        resp = await client.get(f"{AUTH}/registration")
        assert resp.status_code == 200
        assert resp.json() == {"mode": mode}


# --- codes ----------------------------------------------------------------


def test_code_format_and_normalize() -> None:
    code = invites.generate_code()
    assert len(code) == 19 and code.count("-") == 3
    assert invites.normalize(code) == code.replace("-", "")
    assert invites.normalize(f"  {code.lower().replace('-', ' ')} ") == code.replace("-", "")
    for bad in (None, "", "short", "O" * 16, code + "A", "<script>"):
        assert invites.normalize(bad) is None
    assert len({invites.generate_code() for _ in range(200)}) == 200


async def test_only_the_hash_is_stored(db: AsyncSession) -> None:
    code = await one_code(db, note="beta")
    stored = await db.scalar(select(InviteCode))
    assert stored is not None
    assert code.replace("-", "") not in stored.code_hash
    assert stored.code_hash == invites.hash_code(code.replace("-", ""))
    assert stored.note == "beta" and stored.expires_at is not None


async def test_create_validates_arguments(db: AsyncSession) -> None:
    for kwargs in ({"count": 0}, {"count": 101}, {"days": 0}, {"days": 400}, {"note": "x" * 101}):
        with pytest.raises(ValueError):
            await invites.create(db, **kwargs)  # type: ignore[arg-type]


# --- registration ---------------------------------------------------------


async def test_open_mode_needs_no_code(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "REGISTRATION_MODE", "open")
    assert (await client.post(f"{AUTH}/register", json=body())).status_code == 201
    # A code sent anyway is ignored.
    assert (await client.post(f"{AUTH}/register", json=body("b@example.com", "nonsense"))).status_code == 201


async def test_closed_mode_refuses_everyone(
    client: AsyncClient, db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    code = await one_code(db)
    monkeypatch.setattr(settings, "REGISTRATION_MODE", "closed")
    resp = await client.post(f"{AUTH}/register", json=body(code=code))
    assert resp.status_code == 403
    assert resp.json()["code"] == "registration_closed"
    assert await db.scalar(select(func.count()).select_from(User)) == 0


@pytest.mark.usefixtures("invite_mode")
async def test_invite_mode_without_or_with_a_wrong_code(client: AsyncClient, db: AsyncSession) -> None:
    await one_code(db)
    for code in (None, "", "AAAA-AAAA-AAAA-AAAA", "not a code"):
        resp = await client.post(f"{AUTH}/register", json=body(code=code))
        assert resp.status_code == 403, code
        assert resp.json()["code"] == "invite_invalid"
    assert await db.scalar(select(func.count()).select_from(User)) == 0


@pytest.mark.usefixtures("invite_mode")
async def test_invite_code_works_once(client: AsyncClient, db: AsyncSession) -> None:
    code = await one_code(db)
    resp = await client.post(f"{AUTH}/register", json=body(code=code.lower().replace("-", " ")))
    assert resp.status_code == 201, resp.text

    invite = await db.scalar(select(InviteCode))
    user = await db.scalar(select(User))
    assert invite is not None and user is not None
    await db.refresh(invite)
    assert invite.used_at is not None and invite.used_by_user_id == user.id
    audit = await db.scalar(select(AuditLog).where(AuditLog.event == AuditEvent.register))
    assert audit is not None and audit.details == {"invite_id": str(invite.id)}

    again = await client.post(f"{AUTH}/register", json=body("second@example.com", code))
    assert again.status_code == 403
    assert again.json()["code"] == "invite_invalid"


@pytest.mark.usefixtures("invite_mode")
async def test_expired_and_revoked_codes_are_refused(client: AsyncClient, db: AsyncSession) -> None:
    expired, revoked = await one_code(db), await one_code(db)
    rows = {i.code_hash: i for i in await db.scalars(select(InviteCode))}
    rows[invites.hash_code(expired.replace("-", ""))].expires_at = utcnow() - timedelta(seconds=1)
    revoked_row = rows[invites.hash_code(revoked.replace("-", ""))]
    await db.commit()
    await invites.revoke(db, str(revoked_row.id)[:8])
    for code in (expired, revoked):
        resp = await client.post(f"{AUTH}/register", json=body(code=code))
        assert resp.status_code == 403
        assert resp.json()["code"] == "invite_invalid"


@pytest.mark.usefixtures("invite_mode")
async def test_invite_is_checked_before_the_email(client: AsyncClient, db: AsyncSession) -> None:
    """Without an invite you can't find out whether an email has an account (403, not 409)."""
    code = await one_code(db)
    assert (await client.post(f"{AUTH}/register", json=body("taken@example.com", code))).status_code == 201
    resp = await client.post(f"{AUTH}/register", json=body("taken@example.com"))
    assert resp.status_code == 403


@pytest.mark.usefixtures("invite_mode")
async def test_a_taken_email_does_not_use_up_the_invite(client: AsyncClient, db: AsyncSession) -> None:
    first, second = await one_code(db), await one_code(db)
    assert (await client.post(f"{AUTH}/register", json=body("a@example.com", first))).status_code == 201
    assert (await client.post(f"{AUTH}/register", json=body("a@example.com", second))).status_code == 409
    assert await invites.find_usable(db, second) is not None


async def test_claim_is_atomic(db: AsyncSession) -> None:
    """Two registrations that both found the invite usable: only the first claim wins."""
    code = await one_code(db)
    invite = await invites.find_usable(db, code)
    assert invite is not None
    users = [User(email=f"u{i}@example.com", password_hash="x", display_name="U") for i in range(2)]
    db.add_all(users)
    await db.flush()
    assert await invites.claim(db, invite, users[0].id) is True
    assert await invites.claim(db, invite, users[1].id) is False


# --- admin script ---------------------------------------------------------


async def test_admin_script(
    session_factory: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(app.core.database, "SessionLocal", session_factory)
    monkeypatch.setattr(settings, "REGISTRATION_MODE", "invite")
    monkeypatch.setenv("SITE_URL", "https://example.org/")

    assert await invites_script._create(2, 7, "beta") == 0
    out = capsys.readouterr().out
    codes = [line.split()[0] for line in out.splitlines()[1:]]
    assert len(codes) == 2 and all(invites.normalize(c) for c in codes)
    assert f"https://example.org/register?invite={codes[0]}" in out

    assert await invites_script._list(False) == 0
    listing = capsys.readouterr().out
    assert "2 of 2" in listing and "unused" in listing
    for code in codes:  # codes are never listed
        assert code not in listing

    first_id = listing.splitlines()[1].split()[0].removeprefix("id=")
    assert await invites_script._revoke(first_id) == 0
    assert await invites_script._revoke(first_id) == 2  # already revoked
    assert await invites_script._revoke("abc") == 2  # prefix too short
    capsys.readouterr()
    assert await invites_script._list(False) == 0
    assert "1 of 2" in capsys.readouterr().out
    assert await invites_script._create(0, 7, None) == 2


async def test_open_mode_still_uses_up_a_valid_invite(client, db, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from sqlalchemy import select

    from app.core.config import settings
    from app.models import InviteCode
    from app.services import invites as invite_service

    monkeypatch.setattr(settings, "REGISTRATION_MODE", "open")
    [(invite, code)] = await invite_service.create(db, count=1)
    invite_id = invite.id
    body = {"email": "open@example.com", "password": "correct horse battery", "display_name": "O", "invite_code": code}
    assert (await client.post("/api/v1/auth/register", json=body)).status_code == 201
    bad = body | {"email": "open2@example.com", "invite_code": "NOPE-NOPE-NOPE-NOPE"}
    assert (await client.post("/api/v1/auth/register", json=bad)).status_code == 201
    db.expire_all()
    used = await db.scalar(select(InviteCode).where(InviteCode.id == invite_id))
    assert used is not None and used.used_at is not None
