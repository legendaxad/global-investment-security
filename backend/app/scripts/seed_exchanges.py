"""Seed the exchanges table. Idempotent: safe to run more than once.

The seed_exchanges Alembic migration inserts the same rows automatically; this script is
for databases created without migrations (for example with Base.metadata.create_all).

Run from backend/:  python -m app.scripts.seed_exchanges
"""

import asyncio

from sqlalchemy import select

EXCHANGES: list[dict[str, str]] = [
    {"code": "NASDAQ", "name": "NASDAQ Stock Market", "country": "US", "currency": "USD", "timezone": "America/New_York"},
    {"code": "NYSE", "name": "New York Stock Exchange", "country": "US", "currency": "USD", "timezone": "America/New_York"},
    {"code": "KOSPI", "name": "Korea Composite Stock Price Index (KRX)", "country": "KR", "currency": "KRW", "timezone": "Asia/Seoul"},
    {"code": "KOSDAQ", "name": "KOSDAQ (KRX)", "country": "KR", "currency": "KRW", "timezone": "Asia/Seoul"},
]


async def seed() -> int:
    """Insert any missing exchanges; return how many were added."""
    from app.core.database import SessionLocal
    from app.models import Exchange

    async with SessionLocal() as db:
        existing = set(await db.scalars(select(Exchange.code)))
        new = [Exchange(**row) for row in EXCHANGES if row["code"] not in existing]
        db.add_all(new)
        await db.commit()
    return len(new)


if __name__ == "__main__":
    added = asyncio.run(seed())
    print(f"Added {added} exchange(s)")
