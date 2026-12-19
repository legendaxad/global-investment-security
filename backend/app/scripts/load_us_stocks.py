"""Load the US stock list from Finnhub into the stocks table. Idempotent.

Run from backend/:  python -m app.scripts.load_us_stocks

Makes ONE Finnhub call (/stock/symbol?exchange=US), keeps the types in KEEP_TYPES, maps
the listing venue (MIC) to our NASDAQ / NYSE exchange rows, and upserts on
(exchange_id, symbol). NYSE Arca (where most ETFs such as SPY, DIA, IWM, VOO and GLD list)
and NYSE American are part of the NYSE group and are stored as NYSE. Other venues (Cboe,
OTC, ...) are skipped and counted.
"""

import asyncio
from collections import Counter
from dataclasses import dataclass, field

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.market import Exchange, Stock
from app.providers.base import ListedSymbol, SymbolListProvider
from app.services.market_data import SYMBOL_RE

# Finnhub "type" values we list. Everything else is skipped and counted, notably
# "Equity WRT" (warrants), "Right", "Unit" and "Preference" (preferred shares).
KEEP_TYPES = {
    "Common Stock",
    "ETP",  # ETFs / ETNs
    "REIT",  # e.g. O, PLD, AMT, APLE
    "ADR",  # American Depositary Receipts, e.g. TSM, BABA
}
MIC_TO_EXCHANGE = {
    "XNAS": "NASDAQ",
    "XNYS": "NYSE",
    "ARCX": "NYSE",  # NYSE Arca: most US ETFs
    "XASE": "NYSE",  # NYSE American (formerly AMEX)
}
BATCH_SIZE = 1000


@dataclass
class LoadSummary:
    """Counts from one run."""

    received: int = 0
    upserted: int = 0
    inserted: int = 0
    skipped_type: int = 0
    skipped_invalid_symbol: int = 0
    skipped_exchange: Counter[str] = field(default_factory=Counter)

    def __str__(self) -> str:
        venues = ", ".join(f"{mic}={n}" for mic, n in self.skipped_exchange.most_common()) or "none"
        return (
            f"received {self.received} symbols\n"
            f"upserted {self.upserted} ({self.inserted} new, {self.upserted - self.inserted} updated)\n"
            f"skipped: {self.skipped_type} other types, "
            f"{self.skipped_invalid_symbol} invalid symbols, "
            f"{sum(self.skipped_exchange.values())} other venues ({venues})"
        )


async def _upsert(db: AsyncSession, rows: list[dict[str, object]]) -> None:
    dialect = (await db.connection()).dialect.name
    if dialect == "postgresql":
        from sqlalchemy.dialects.postgresql import insert
    else:
        from sqlalchemy.dialects.sqlite import insert
    for i in range(0, len(rows), BATCH_SIZE):
        stmt = insert(Stock).values(rows[i : i + BATCH_SIZE])
        stmt = stmt.on_conflict_do_update(
            index_elements=["exchange_id", "symbol"],
            set_={
                "name": stmt.excluded.name,
                "asset_type": stmt.excluded.asset_type,
                "currency": stmt.excluded.currency,
                "is_active": True,
            },
        )
        await db.execute(stmt)


async def load_us_stocks(db: AsyncSession, provider: SymbolListProvider) -> LoadSummary:
    """Fetch the US symbol list and upsert KEEP_TYPES rows on NASDAQ and NYSE."""
    exchange_ids = dict(
        (await db.execute(select(Exchange.code, Exchange.id).where(Exchange.code.in_(set(MIC_TO_EXCHANGE.values()))))).all()
    )
    missing = set(MIC_TO_EXCHANGE.values()) - exchange_ids.keys()
    if missing:
        raise RuntimeError(f"Exchange rows missing: {sorted(missing)}. Run 'alembic upgrade head' first.")

    listed: list[ListedSymbol] = await provider.list_symbols("US")
    summary = LoadSummary(received=len(listed))
    rows: dict[tuple[int, str], dict[str, object]] = {}
    for item in listed:
        if item.type not in KEEP_TYPES:
            summary.skipped_type += 1
            continue
        code = MIC_TO_EXCHANGE.get(item.mic or "")
        if code is None:
            summary.skipped_exchange[item.mic or "unknown"] += 1
            continue
        symbol = item.symbol.strip().upper()
        if not SYMBOL_RE.fullmatch(symbol):
            summary.skipped_invalid_symbol += 1
            continue
        exchange_id = exchange_ids[code]
        rows[(exchange_id, symbol)] = {  # dict: a duplicate symbol keeps one row
            "exchange_id": exchange_id,
            "symbol": symbol,
            "name": (item.name or symbol)[:255],
            "asset_type": item.type,
            "currency": (item.currency or "USD")[:3],
            "is_active": True,
        }

    before = await db.scalar(select(func.count()).select_from(Stock)) or 0
    await _upsert(db, list(rows.values()))
    await db.commit()
    after = await db.scalar(select(func.count()).select_from(Stock)) or 0
    summary.upserted = len(rows)
    summary.inserted = after - before
    return summary


async def main() -> None:
    """Script entry point."""
    from redis.asyncio import Redis

    from app.core.config import settings
    from app.core.database import SessionLocal, engine
    from app.providers.http import close_http_clients
    from app.providers.registry import build_providers

    redis = Redis.from_url(settings.REDIS_URL, decode_responses=True)
    try:
        provider = build_providers(redis, max_wait=70).require_symbols()
        async with SessionLocal() as db:
            print("Fetching the US symbol list from Finnhub (1 call)...")
            summary = await load_us_stocks(db, provider)
        print(summary)
    finally:
        await close_http_clients()
        await redis.aclose()
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
