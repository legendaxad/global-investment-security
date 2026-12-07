"""Client IP behind proxies: X-Forwarded-For is trusted only from a trusted peer when
TRUST_PROXY_HEADERS=true, and login rate limits then apply per real client."""

from collections.abc import AsyncIterator
from ipaddress import ip_network

import fakeredis
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.client_ip import resolve_client_ip
from app.core.config import settings
from app.core.database import get_db
from app.core.redis import get_redis
from app.main import app
from app.models.user import AuditEvent, AuditLog
from tests.conftest import PASSWORD, register_user

INTERNAL = [ip_network("172.30.0.0/24")]
WEB_PEER = "172.30.0.5"  # the Next.js BFF inside the internal network
OUTSIDER = "203.0.113.50"


@pytest.mark.parametrize(
    ("peer", "header", "trust", "expected"),
    [
        (WEB_PEER, "198.51.100.7", True, "198.51.100.7"),  # trusted hop: use it
        (OUTSIDER, "198.51.100.7", True, OUTSIDER),  # untrusted peer: ignore (spoofing)
        (WEB_PEER, "198.51.100.7", False, WEB_PEER),  # trust switched off
        (WEB_PEER, None, True, WEB_PEER),
        (WEB_PEER, "not-an-ip", True, WEB_PEER),  # invalid -> peer
        (WEB_PEER, "198.51.100.7; DROP TABLE", True, WEB_PEER),
        (WEB_PEER, "1.2.3.4, 198.51.100.7", True, "198.51.100.7"),  # rightmost = written by our hop
        (WEB_PEER, " 2001:db8::1 ", True, "2001:db8::1"),
        (WEB_PEER, "2001:DB8:0:0::1", True, "2001:db8::1"),  # normalized
        (WEB_PEER, "9" * 300, True, WEB_PEER),  # oversized
        ("not-an-ip", "198.51.100.7", True, "not-an-ip"),
    ],
)
def test_resolve_client_ip(peer: str, header: str | None, trust: bool, expected: str) -> None:
    assert resolve_client_ip(peer, header, trust_proxy_headers=trust, trusted_cidrs=INTERNAL) == expected


def test_trust_needs_cidrs() -> None:
    from app.core.config import Settings

    with pytest.raises(ValueError, match="TRUSTED_PROXY_CIDRS"):
        Settings(TRUST_PROXY_HEADERS=True, TRUSTED_PROXY_CIDRS="")
    parsed = Settings(TRUST_PROXY_HEADERS=True, TRUSTED_PROXY_CIDRS="172.30.0.0/24, fd00::/8")
    assert [str(n) for n in parsed.TRUSTED_PROXY_CIDRS] == ["172.30.0.0/24", "fd00::/8"]
    with pytest.raises(ValueError):
        Settings(TRUSTED_PROXY_CIDRS="172.30.0.5/24")  # host bits set: probably a typo


@pytest.fixture
async def peer_client(
    session_factory: async_sessionmaker[AsyncSession], redis: fakeredis.FakeAsyncRedis, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[object]:
    """Factory: an AsyncClient whose TCP peer is `peer`, with proxy trust switched on."""
    monkeypatch.setattr(settings, "TRUST_PROXY_HEADERS", True)
    monkeypatch.setattr(settings, "TRUSTED_PROXY_CIDRS", INTERNAL)

    async def _get_db() -> AsyncIterator[AsyncSession]:
        async with session_factory() as session:
            yield session

    async def _get_redis() -> fakeredis.FakeAsyncRedis:
        return redis

    app.dependency_overrides[get_db] = _get_db
    app.dependency_overrides[get_redis] = _get_redis
    clients: list[AsyncClient] = []

    def make(peer: str) -> AsyncClient:
        c = AsyncClient(transport=ASGITransport(app=app, client=(peer, 40000)), base_url="http://test")
        clients.append(c)
        return c

    yield make
    for c in clients:
        await c.aclose()
    app.dependency_overrides.clear()


async def _fail(client: AsyncClient, email: str, ip: str | None) -> int:
    headers = {"X-Forwarded-For": ip} if ip else {}
    resp = await client.post("/api/v1/auth/login", json={"email": email, "password": "wrong-password!"}, headers=headers)
    return resp.status_code


async def test_rate_limit_is_per_real_client_behind_the_trusted_proxy(peer_client, db: AsyncSession) -> None:  # type: ignore[no-untyped-def]
    web = peer_client(WEB_PEER)
    await register_user(web, "victim@example.com")
    # Attacker at 198.51.100.66 locks out (ip+email) for themselves ...
    assert [await _fail(web, "victim@example.com", "198.51.100.66") for _ in range(6)][-1] == 429
    # ... but the victim from another address can still log in.
    ok = await web.post(
        "/api/v1/auth/login", json={"email": "victim@example.com", "password": PASSWORD}, headers={"X-Forwarded-For": "198.51.100.10"}
    )
    assert ok.status_code == 200
    # The audit log records the real client address, not the proxy's.
    ips = set(await db.scalars(select(AuditLog.ip).where(AuditLog.event.in_([AuditEvent.login_failed, AuditEvent.login_success]))))
    assert ips == {"198.51.100.66", "198.51.100.10"}


async def test_per_ip_limit_is_not_global_any_more(peer_client) -> None:  # type: ignore[no-untyped-def]
    web = peer_client(WEB_PEER)
    # 20 failures from one client (different emails) block that client only.
    statuses = [await _fail(web, f"u{i}@example.com", "198.51.100.1") for i in range(settings.LOGIN_MAX_ATTEMPTS_PER_IP + 1)]
    assert statuses[-1] == 429
    assert await _fail(web, "someone@example.com", "198.51.100.2") == 401


async def test_spoofed_header_from_an_untrusted_peer_is_ignored(peer_client) -> None:  # type: ignore[no-untyped-def]
    direct = peer_client(OUTSIDER)
    # Rotating X-Forwarded-For doesn't help: every attempt counts against the real peer.
    statuses = [await _fail(direct, "x@example.com", f"198.51.100.{i}") for i in range(6)]
    assert statuses == [401] * 5 + [429]
