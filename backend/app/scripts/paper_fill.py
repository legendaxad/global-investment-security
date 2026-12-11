"""Fill one account's pending paper orders now, at a given price. Development and tests only.

    python -m app.scripts.paper_fill --email you@example.com --price 123.45

Real fills wait for the delay, NYSE hours and a fresh quote; this runs the same fill code
with a made-up quote and the clock moved to the latest order's fill time, for that account's
active portfolio only. It refuses to run with ENV=production.
"""

import argparse
import asyncio
import sys
from datetime import timedelta
from decimal import Decimal, InvalidOperation

from sqlalchemy import func, select


async def _run(email: str, price: Decimal) -> int:
    from app.core.database import SessionLocal
    from app.models import PaperOrder, PaperOrderStatus, PaperPortfolio, PaperPortfolioStatus, User
    from app.models.base import as_utc
    from app.providers.base import Quote
    from app.services.market_data import Fetched
    from app.services.paper import fill_paper_orders

    async with SessionLocal() as db:
        user = await db.scalar(select(User).where(func.lower(User.email) == email.lower()))
        if user is None:
            print("no such account", file=sys.stderr)
            return 1
        portfolio_id = await db.scalar(
            select(PaperPortfolio.id).where(
                PaperPortfolio.user_id == user.id, PaperPortfolio.status == PaperPortfolioStatus.active
            )
        )
        latest = None
        if portfolio_id is not None:
            latest = await db.scalar(
                select(func.max(PaperOrder.fill_after)).where(
                    PaperOrder.portfolio_id == portfolio_id, PaperOrder.status == PaperOrderStatus.pending
                )
            )
    if portfolio_id is None or latest is None:
        print("no pending orders")
        return 0
    # fill_after always falls inside a trading session, so the market is open at that moment.
    now = as_utc(latest) + timedelta(seconds=1)

    async def fetch(symbol: str) -> Fetched[Quote]:
        quote = Quote(symbol=symbol, price=float(price), change=0, change_pct=0, ts=now, source="paper_fill")
        return Fetched(value=quote, cached=True, stale=False, as_of=now)

    summary = await fill_paper_orders(SessionLocal, fetch, now=now, portfolio_id=portfolio_id)
    print(f"filled={summary.filled} rejected={summary.rejected} waiting={summary.waiting}")
    return 0


def main(argv: list[str] | None = None) -> int:
    from app.core.config import settings

    parser = argparse.ArgumentParser(prog="python -m app.scripts.paper_fill", description=__doc__.split("\n")[0])
    parser.add_argument("--email", required=True)
    parser.add_argument("--price", required=True)
    args = parser.parse_args(argv)
    if settings.ENV == "production":
        print("refused: development and tests only (ENV=production)", file=sys.stderr)
        return 2
    try:
        price = Decimal(args.price)
    except InvalidOperation:
        parser.error("--price must be a number")
    if not price.is_finite() or price <= 0:
        parser.error("--price must be above 0")
    return asyncio.run(_run(args.email, price))


if __name__ == "__main__":
    sys.exit(main())
