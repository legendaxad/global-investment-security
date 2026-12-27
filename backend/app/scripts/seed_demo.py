"""Fill one local account with demo data. Development only.

    python -m app.scripts.seed_demo --email you@example.com

Adds watchlists, alerts, notifications, a paper-trading history, a leaderboard nickname, a
community profile and four demo members with posts. Nothing the account already has is changed.
Paper trades go through the real order and fill code, at the stored closing prices of past
trading days (run app.scripts.backfill_candles for the SYMBOLS below first). It refuses to run
with ENV=production, on a database that isn't on this machine, or on an account that already
has paper orders.
"""

import argparse
import asyncio
import re
import secrets
import sys
from collections.abc import Sequence
from datetime import datetime, timedelta
from decimal import Decimal
from urllib.parse import urlsplit

SYMBOLS = ("AAPL", "MSFT", "NVDA", "KO", "JPM", "COST")
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", "db"}

Trade = tuple[int, str, str, int]  # trading days ago, symbol, side, shares
MY_TRADES: Sequence[Trade] = (
    (110, "AAPL", "buy", 60), (102, "KO", "buy", 150), (90, "NVDA", "buy", 80), (75, "JPM", "buy", 35),
    (60, "NVDA", "sell", 30), (45, "MSFT", "buy", 25), (30, "COST", "buy", 8), (18, "AAPL", "sell", 20),
    (6, "KO", "sell", 50),
)
MEMBERS: Sequence[tuple[str, str, Sequence[Trade]]] = (
    ("DemoMina", "Demo member. Long-term, mostly dividends.", ((115, "KO", "buy", 400), (80, "JPM", "buy", 100))),
    ("DemoTimur", "Demo member. Follows big tech.", ((105, "NVDA", "buy", 200), (50, "MSFT", "buy", 60), (20, "NVDA", "sell", 60))),
    ("DemoJoon", "Demo member. Learning to read charts.", ((95, "AAPL", "buy", 150), (25, "COST", "buy", 25))),
    ("DemoDilnoza", "Demo member. Practises diversification.",
     ((112, "AAPL", "buy", 50), (111, "JPM", "buy", 50), (109, "COST", "buy", 15), (65, "MSFT", "buy", 30))),
)
# (hours ago, author, symbol, text, comments). Author None is the seeded account.
POSTS: Sequence[tuple[int, str | None, str, str, Sequence[tuple[str | None, str]]]] = (
    (70, "DemoMina", "KO", "Demo post: I look at the payout ratio before the yield. What do you check first?",
     ((None, "Demo comment: the dividend history, then the payout ratio."), ("DemoJoon", "Demo comment: still learning, thanks!"))),
    (46, "DemoTimur", "NVDA", "Demo post: I sold part of my virtual position to practise taking profits.",
     (("DemoDilnoza", "Demo comment: did you plan the exit before you bought?"),)),
    (28, None, "AAPL", "Demo post: comparing AAPL with the S&P 500 over one year is a good way to learn the compare page.",
     (("DemoTimur", "Demo comment: try adding the 50-day average too."),)),
    (9, "DemoJoon", "AAPL", "Demo post: how do you read RSI together with the moving averages?", ()),
    (3, "DemoDilnoza", "JPM", "Demo post: my virtual portfolio has four sectors now. How many do you hold?", ()),
)


async def _run(email: str) -> int:
    from sqlalchemy import func, select, update

    from app.core.database import SessionLocal, engine
    from app.core.security import hash_password
    from app.models import (
        Alert,
        AlertCondition,
        CommunityFollow,
        CommunityPost,
        CommunityProfile,
        Notification,
        NotificationChannel,
        NotificationStatus,
        PaperCashLedger,
        PaperOrder,
        PaperOrderSide,
        PaperPortfolio,
        Stock,
        User,
        Watchlist,
        WatchlistItem,
    )
    from app.models.base import as_utc, utcnow
    from app.providers.base import Candle, Quote
    from app.services import paper
    from app.services.alerts import alert_data, build_message
    from app.services.candles import find_us_stock, load_candles
    from app.services.market_calendar import calendar
    from app.services.market_data import Fetched
    from app.services.paper_leaderboard import nickname_in_use

    cal, now = calendar(), utcnow()
    stocks: dict[str, Stock] = {}
    days: dict[str, list[tuple[datetime, Candle]]] = {}  # (15 minutes before the close, that day's candle)

    def quoted(at: datetime, price: float) -> paper.QuoteFetcher:
        async def fetch(symbol: str) -> Fetched[Quote]:
            quote = Quote(symbol=symbol, price=price, change=0, change_pct=0, ts=at, source="seed_demo")
            return Fetched(value=quote, cached=True, stale=False, as_of=at)

        return fetch

    async def trade(user: User, plan: Sequence[Trade]) -> None:
        async with SessionLocal() as db:
            portfolio = await paper.ensure_portfolio(db, user.id)
            pid = portfolio.id
            start = days[SYMBOLS[0]][-max(t[0] for t in plan) - 2][0]
            await db.execute(update(PaperPortfolio).where(PaperPortfolio.id == pid).values(created_at=start))
            await db.execute(update(PaperCashLedger).where(PaperCashLedger.portfolio_id == pid).values(created_at=start))
            await db.commit()
        for ago, symbol, side, qty in plan:
            before_close, candle = days[symbol][-ago]
            placed = before_close - timedelta(minutes=20)
            async with SessionLocal() as db:
                order, _ = await paper.place_order(
                    db, user, quoted(placed, candle.close), symbol=symbol, side=PaperOrderSide(side), qty=qty, now=placed
                )
            done = as_utc(order.fill_after) + timedelta(seconds=1)
            result = await paper.fill_paper_orders(SessionLocal, quoted(done, candle.close), now=done, portfolio_id=pid)
            if result.filled != 1:
                raise RuntimeError(f"{symbol} {side} on {placed.date()} was not filled")
            async with SessionLocal() as db:
                await db.execute(update(PaperCashLedger).where(PaperCashLedger.order_id == order.id).values(created_at=done))
                note = await db.scalar(
                    select(Notification).where(Notification.user_id == user.id).order_by(Notification.id.desc()).limit(1)
                )
                if note is not None:
                    note.created_at = note.sent_at = done
                    note.status = NotificationStatus.sent
                    note.read_at = done + timedelta(hours=1) if ago > 20 else None
                await db.commit()

    try:
        async with SessionLocal() as db:
            me = await db.scalar(select(User).where(func.lower(User.email) == email.lower(), User.deleted_at.is_(None)))
            if me is None:
                print("no such account", file=sys.stderr)
                return 1
            if await db.scalar(
                select(PaperOrder.id).join(PaperPortfolio, PaperPortfolio.id == PaperOrder.portfolio_id)
                .where(PaperPortfolio.user_id == me.id).limit(1)
            ):
                print("this account already has paper orders; nothing was changed", file=sys.stderr)
                return 1
            for symbol in SYMBOLS:
                stock = await find_us_stock(db, symbol)
                rows = await load_candles(db, stock.id, (now - timedelta(days=365)).date(), now.date()) if stock else []
                sessions = [(cal.session(c.ts.date()), c) for c in rows]
                usable = [(s[1] - timedelta(minutes=15), c) for s, c in sessions if s and s[1] < now]
                if stock is None or len(usable) < 120:
                    print(f"{symbol}: not enough stored candles; run app.scripts.backfill_candles first", file=sys.stderr)
                    return 1
                stocks[symbol], days[symbol] = stock, usable

            people: dict[str | None, User] = {None: me}
            for name, _, _ in MEMBERS:
                address = f"{name.lower()}@example.com"
                member = await db.scalar(select(User).where(User.email == address))
                if member is None:  # the password is random and shown nowhere: nobody logs in as a demo member
                    member = User(email=address, display_name=name, password_hash=hash_password(secrets.token_urlsafe(32)))
                    db.add(member)
                people[name] = member
            await db.commit()
            for member in people.values():
                await db.refresh(member)

        await trade(me, MY_TRADES)
        async with SessionLocal() as db:  # one order that stays pending until the worker runs
            await paper.place_order(db, me, quoted(now, days["MSFT"][-1][1].close), symbol="MSFT",
                                    side=PaperOrderSide.buy, qty=5)
        for name, _, plan in MEMBERS:
            async with SessionLocal() as db:
                known = await db.scalar(select(PaperPortfolio.id).where(PaperPortfolio.user_id == people[name].id))
            if known is None:
                await trade(people[name], plan)

        async with SessionLocal() as db:
            lists = (await db.scalars(select(Watchlist).where(Watchlist.user_id == me.id).order_by(Watchlist.sort_order))).all()
            wanted = [(lists[0] if lists else None, "My Watchlist", SYMBOLS), (None, "Dividend ideas", ("KO", "JPM", "COST"))]
            for watchlist, title, symbols in wanted:
                if watchlist is None:
                    watchlist = Watchlist(user_id=me.id, name=title, sort_order=len(lists))
                    db.add(watchlist)
                    await db.flush()
                have = set((await db.scalars(
                    select(WatchlistItem.stock_id).where(WatchlistItem.watchlist_id == watchlist.id))).all())
                for i, symbol in enumerate(symbols):
                    if stocks[symbol].id not in have:
                        db.add(WatchlistItem(watchlist_id=watchlist.id, stock_id=stocks[symbol].id, sort_order=len(have) + i))

            def alert(symbol: str, condition: AlertCondition, threshold: float, active: bool = True) -> Alert:
                row = Alert(user_id=me.id, stock_id=stocks[symbol].id, condition=condition, is_active=active,
                            threshold=Decimal(str(round(threshold))))
                db.add(row)
                return row

            def last(symbol: str) -> float:
                return days[symbol][-1][1].close

            alert("MSFT", AlertCondition.price_above, last("MSFT") * 1.05)
            alert("NVDA", AlertCondition.price_below, last("NVDA") * 0.9)
            alert("COST", AlertCondition.pct_change_down, 3)
            alert("KO", AlertCondition.price_below, last("KO") * 0.95, active=False)
            # One that really would have fired: the price crossed it on the best AAPL day of the last 5
            # (after the last trade above, so notifications stay in date order).
            recent = days["AAPL"][-6:]
            i = max(range(1, len(recent)), key=lambda n: recent[n][1].close / recent[n - 1][1].close)
            fired_at, day = recent[i]
            fired = alert("AAPL", AlertCondition.price_above, (day.close + recent[i - 1][1].close) / 2)
            fired.last_triggered_at = fired_at
            await db.flush()
            quote = Quote(symbol="AAPL", price=day.close, change=day.close - recent[i - 1][1].close,
                          change_pct=(day.close / recent[i - 1][1].close - 1) * 100, ts=fired_at, source="seed_demo")
            db.add(Notification(
                user_id=me.id, alert_id=fired.id, channel=NotificationChannel.telegram, status=NotificationStatus.sent,
                message=build_message("AAPL", fired.condition, fired.threshold, quote),
                data=alert_data("AAPL", fired.condition, fired.threshold, quote).to_json(),
                created_at=fired_at, sent_at=fired_at,
            ))

            nickname = re.sub(r"[^A-Za-z0-9_-]", "", me.display_name)[:14]
            if len(nickname) < 3 or await nickname_in_use(db, nickname, me.id):
                nickname = f"{nickname}_{secrets.token_hex(2)}"
            bios = {name: bio for name, bio, _ in MEMBERS}
            for name, person in people.items():
                if await db.get(CommunityProfile, person.id) is None:
                    db.add(CommunityProfile(user_id=person.id, nickname=name or nickname, is_public=True, show_rank=True,
                                            show_performance=True, bio=bios.get(name or "", "Seeded demo profile.")))
                await db.execute(update(User).where(User.id == person.id, User.leaderboard_nickname.is_(None))
                                 .values(leaderboard_nickname=name or nickname))
            await db.flush()
            for follower, followee in ((None, "DemoMina"), (None, "DemoTimur"), ("DemoJoon", None), ("DemoDilnoza", None),
                                       ("DemoMina", None), ("DemoTimur", "DemoMina")):
                ids = (people[follower].id, people[followee].id)
                if await db.get(CommunityFollow, ids) is None:
                    db.add(CommunityFollow(follower_id=ids[0], followee_id=ids[1]))
            for hours, author, symbol, body, replies in POSTS:
                at = now - timedelta(hours=hours)
                post = CommunityPost(user_id=people[author].id, stock_id=stocks[symbol].id, body=body, created_at=at)
                db.add(post)
                await db.flush()
                for n, (who, text) in enumerate(replies, 1):
                    db.add(CommunityPost(user_id=people[who].id, stock_id=stocks[symbol].id, parent_id=post.id, body=text,
                                         created_at=at + timedelta(minutes=25 * n)))
                    await db.flush()
            await db.commit()
    finally:
        await engine.dispose()
    print("demo data added")
    return 0


def main(argv: list[str] | None = None) -> int:
    from app.core.config import settings

    parser = argparse.ArgumentParser(prog="python -m app.scripts.seed_demo", description=__doc__.split("\n")[0])
    parser.add_argument("--email", required=True)
    args = parser.parse_args(argv)
    if settings.ENV == "production" or urlsplit(settings.DATABASE_URL).hostname not in LOCAL_HOSTS:
        print("refused: only for a development database on this machine", file=sys.stderr)
        return 2
    return asyncio.run(_run(args.email))


if __name__ == "__main__":
    sys.exit(main())
