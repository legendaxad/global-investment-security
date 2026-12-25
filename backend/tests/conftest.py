"""Test fixtures: a fresh database and an isolated Redis per test.

Defaults: in-memory SQLite and fakeredis. CI also runs the suite against real services:
  TEST_DATABASE_URL=postgresql+asyncpg://...  (the public schema is DROPPED and recreated per test:
                                               never point this at a database you care about)
  TEST_REDIS_URL=redis://localhost:6379/15    (that Redis database is FLUSHED per test)
"""

import os

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL", "")
TEST_REDIS_URL = os.environ.get("TEST_REDIS_URL", "")

# Must be set before any app module reads settings.
os.environ.update(
    {
        "ENV": "test",
        "DATABASE_URL": "sqlite+aiosqlite:///:memory:",
        "REDIS_URL": "redis://localhost:6379/15",
        "JWT_SECRET": "test-secret-that-is-at-least-32-characters-long",
        "CORS_ORIGINS": "http://localhost:3000",
        # Fake keys: tests mock every HTTP call with respx and never reach real APIs.
        "FINNHUB_API_KEY": "test-finnhub-key-S3CRET-1234",
        "FINNHUB_BASE_URL": "https://finnhub.io/api/v1",
        "MASSIVE_API_KEY": "test-massive-key-S3CRET-5678",
        "MASSIVE_BASE_URL": "https://api.massive.com",
        "PROVIDER_RETRY_BACKOFF_SECONDS": "0",
        "PROVIDER_MAX_WAIT_SECONDS": "0",
        # Off unless a test turns it on: a real key in .env must never be used (or billed) by tests.
        "ANTHROPIC_API_KEY": "",
        # A fixed, test-only Fernet key (32 url-safe base64 bytes).
        "TOTP_ENCRYPTION_KEY": "dGVzdC1vbmx5LWZlcm5ldC1rZXktMzItYnl0ZXMhISE=",
        # Telegram (fake; respx mocks api.telegram.org)
        "TELEGRAM_BOT_TOKEN": "123456789:TEST-tg-token-S3CRET_abcdefghijk",
        "TELEGRAM_BOT_USERNAME": "gis_test_bot",
        "TELEGRAM_API_BASE": "https://api.telegram.org",
        "BOT_API_SECRET": "test-bot-secret-that-is-at-least-32-chars",
        # Many tests register several users from one IP: the v1.1.1 sign-up limits and the new
        # admin messages are tested on their own (test_signup_protection.py) with monkeypatch.
        "SIGNUPS_PER_IP_PER_HOUR": "10000",
        "SIGNUPS_GLOBAL_PER_HOUR": "10000",
        "ADMIN_NOTIFY_SIGNUPS": "false",
        "ADMIN_NOTIFY_ADMIN_LOGINS": "false",
        "ADMIN_NOTIFY_FAILED_LOGINS": "false",
    }
)

from collections.abc import AsyncIterator  # noqa: E402

import fakeredis  # noqa: E402
import pytest  # noqa: E402
from httpx import ASGITransport, AsyncClient  # noqa: E402
from sqlalchemy import event, text  # noqa: E402
from sqlalchemy.ext.asyncio import (  # noqa: E402
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool, StaticPool  # noqa: E402

from app.core.database import get_db  # noqa: E402
from app.models import Exchange, Stock  # noqa: E402
from app.providers.http import close_http_clients  # noqa: E402
from app.scripts.seed_exchanges import EXCHANGES  # noqa: E402
from app.core.redis import get_redis  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Base  # noqa: E402

PASSWORD = "correct horse battery"
FINNHUB = "https://finnhub.io/api/v1"
MASSIVE = "https://api.massive.com"


@pytest.fixture(autouse=True)
async def _close_provider_clients() -> AsyncIterator[None]:
    """Shared httpx clients are per event loop; close them after every test."""
    yield
    await close_http_clients()


@pytest.fixture
async def session_factory() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    """A brand-new database with all tables, dropped after the test."""
    if TEST_DATABASE_URL:
        engine = create_async_engine(TEST_DATABASE_URL, poolclass=NullPool)
        async with engine.begin() as conn:
            await conn.execute(text("DROP SCHEMA IF EXISTS public CASCADE"))
            await conn.execute(text("CREATE SCHEMA public"))
            await conn.run_sync(Base.metadata.create_all)
        yield async_sessionmaker(engine, expire_on_commit=False)
        await engine.dispose()
        return

    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine.sync_engine, "connect")
    def _enable_fk(dbapi_conn, _):  # type: ignore[no-untyped-def]
        dbapi_conn.execute("PRAGMA foreign_keys=ON")

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


@pytest.fixture
async def db(session_factory: async_sessionmaker[AsyncSession]) -> AsyncIterator[AsyncSession]:
    """A session for inspecting the database directly in tests."""
    async with session_factory() as session:
        yield session


@pytest.fixture
async def redis() -> AsyncIterator[fakeredis.FakeAsyncRedis]:
    """An isolated fake Redis (or a flushed real one when TEST_REDIS_URL is set)."""
    if TEST_REDIS_URL:
        from redis.asyncio import Redis

        real = Redis.from_url(TEST_REDIS_URL, decode_responses=True)
        await real.flushdb()
        yield real  # type: ignore[misc]
        await real.flushdb()
        await real.aclose()
        return
    client = fakeredis.FakeAsyncRedis(decode_responses=True)
    yield client
    await client.aclose()


@pytest.fixture
async def client(
    session_factory: async_sessionmaker[AsyncSession], redis: fakeredis.FakeAsyncRedis
) -> AsyncIterator[AsyncClient]:
    """HTTP client against the app, with DB and Redis dependencies overridden."""

    async def _get_db() -> AsyncIterator[AsyncSession]:
        async with session_factory() as session:
            yield session

    async def _get_redis() -> fakeredis.FakeAsyncRedis:
        return redis

    app.dependency_overrides[get_db] = _get_db
    app.dependency_overrides[get_redis] = _get_redis
    transport = ASGITransport(app=app, client=("203.0.113.7", 50000))
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac
    app.dependency_overrides.clear()


async def register_user(
    client: AsyncClient, email: str = "alice@example.com", password: str = PASSWORD
) -> dict:
    """Register a user and return the response JSON."""
    resp = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": password, "display_name": "Alice"},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


async def login_user(
    client: AsyncClient, email: str = "alice@example.com", password: str = PASSWORD
) -> dict:
    """Log in and return the token JSON."""
    resp = await client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return resp.json()


@pytest.fixture
async def exchanges(db: AsyncSession) -> dict[str, int]:
    """Insert the 4 exchanges (migrations do this in real databases)."""
    rows = [Exchange(**row) for row in EXCHANGES]
    db.add_all(rows)
    await db.commit()
    return {row.code: row.id for row in rows}


async def add_stock(
    db: AsyncSession, exchange_id: int, symbol: str, name: str, asset_type: str = "Common Stock"
) -> Stock:
    """Insert one stock row."""
    stock = Stock(exchange_id=exchange_id, symbol=symbol, name=name, currency="USD", asset_type=asset_type)
    db.add(stock)
    await db.commit()
    return stock


@pytest.fixture
async def auth_headers(client: AsyncClient) -> dict[str, str]:
    """Register + log in a user and return the Authorization header."""
    await register_user(client)
    tokens = await login_user(client)
    return {"Authorization": f"Bearer {tokens['access_token']}"}


async def auth_for(client: AsyncClient, email: str) -> dict[str, str]:
    """Register + log in another user; return their Authorization header."""
    await register_user(client, email=email)
    tokens = await login_user(client, email=email)
    return {"Authorization": f"Bearer {tokens['access_token']}"}


@pytest.fixture
async def stocks(db: AsyncSession, exchanges: dict[str, int]) -> dict[str, Stock]:
    """AAPL and MSFT (NASDAQ) and KO (NYSE)."""
    return {
        "AAPL": await add_stock(db, exchanges["NASDAQ"], "AAPL", "Apple Inc"),
        "MSFT": await add_stock(db, exchanges["NASDAQ"], "MSFT", "Microsoft Corp"),
        "KO": await add_stock(db, exchanges["NYSE"], "KO", "Coca-Cola Co"),
    }
