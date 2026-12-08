"""Async SQLAlchemy engine, session factory and the get_db dependency."""

from collections.abc import AsyncIterator

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import settings


def _pool_options(url: str) -> dict[str, int]:
    """Pool size limits; SQLite (tests) uses a pool type that doesn't take them."""
    if url.startswith("sqlite"):
        return {}
    return {"pool_size": settings.DB_POOL_SIZE, "max_overflow": settings.DB_MAX_OVERFLOW}


engine = create_async_engine(settings.DATABASE_URL, pool_pre_ping=True, **_pool_options(settings.DATABASE_URL))
SessionLocal = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)


async def get_db() -> AsyncIterator[AsyncSession]:
    """Yield a database session; roll back if the request raised."""
    async with SessionLocal() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise
