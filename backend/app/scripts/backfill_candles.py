"""Backfill daily candles from Massive into price_candles.

Run from backend/:  python -m app.scripts.backfill_candles --symbols AAPL,MSFT --years 2

One Massive call per symbol (more only if a range has gaps). The shared Redis limiter
keeps us at MASSIVE_CALLS_PER_MINUTE (4/min) together with the running API, so with many
symbols the script waits about 15 seconds between calls. Already-stored days are skipped.
"""

import argparse
import asyncio
import time
from datetime import timedelta

from app.services.market_data import normalize_symbol


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--symbols", required=True, help="Comma-separated symbols, e.g. AAPL,MSFT")
    parser.add_argument("--years", type=int, default=2, choices=range(1, 11), metavar="N", help="Years of history (default 2)")
    return parser.parse_args(argv)


async def main(argv: list[str] | None = None) -> int:
    """Script entry point. Returns the number of symbols that failed."""
    from redis.asyncio import Redis

    from app.core.config import settings
    from app.core.database import SessionLocal, engine
    from app.providers.errors import ProviderError, SymbolNotFound
    from app.providers.http import close_http_clients
    from app.providers.registry import build_providers
    from app.services import candles as store

    args = parse_args(argv)
    symbols = [normalize_symbol(s) for s in args.symbols.split(",") if s.strip()]
    redis = Redis.from_url(settings.REDIS_URL, decode_responses=True)
    failures = 0
    try:
        # Wait up to 70s for a limiter slot: enough for a full 1-minute window to pass.
        provider = build_providers(redis, max_wait=70).require_candles()
        today = store.us_market_today()
        last_day = store.last_complete_trading_day(today)
        start = today - timedelta(days=min(args.years * 365, settings.MASSIVE_MAX_HISTORY_DAYS))
        if args.years * 365 > settings.MASSIVE_MAX_HISTORY_DAYS:
            print(f"Note: limited to {settings.MASSIVE_MAX_HISTORY_DAYS} days (free plan history).")
        print(f"Backfilling {len(symbols)} symbol(s) from {start} to {last_day} "
              f"at <= {settings.MASSIVE_CALLS_PER_MINUTE} calls/min")

        async with SessionLocal() as db:
            for i, symbol in enumerate(symbols, 1):
                prefix = f"[{i}/{len(symbols)}] {symbol}:"
                stock = await store.find_us_stock(db, symbol)
                if stock is None:
                    print(f"{prefix} not in stocks table, skipped (run app.scripts.load_us_stocks first)")
                    failures += 1
                    continue
                began = time.monotonic()
                try:
                    result = await store.sync_daily_candles(db, redis, provider, stock, start, last_day)
                except (ProviderError, SymbolNotFound) as exc:
                    await db.rollback()
                    print(f"{prefix} FAILED: {exc}")
                    failures += 1
                    continue
                if not result.ranges:
                    print(f"{prefix} already up to date")
                else:
                    spans = ", ".join(f"{a}..{b}" for a, b in result.ranges)
                    print(f"{prefix} fetched {result.fetched} bars ({spans}), inserted {result.inserted} "
                          f"in {time.monotonic() - began:.1f}s")
                # Drop cached API responses so the new candles show up immediately.
                async for key in redis.scan_iter(match=f"md:v1:candles:{symbol}:*"):
                    await redis.delete(key)
    finally:
        await close_http_clients()
        await redis.aclose()
        await engine.dispose()
    print(f"Done. {len(symbols) - failures} ok, {failures} failed.")
    return failures


if __name__ == "__main__":
    raise SystemExit(1 if asyncio.run(main()) else 0)
