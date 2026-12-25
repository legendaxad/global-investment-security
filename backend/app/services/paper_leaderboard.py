"""Paper trading leaderboard: opt-in, under a public nickname, ranked by return since the
current virtual portfolio started (a reset starts a new run).

Positions are valued at cached quotes only (never a provider call per player): a stock with
no cached price counts at its average cost. The ranking is cached in Redis for a few minutes.
"""

import json
import re
import uuid
from dataclasses import asdict, dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any

from redis.asyncio import Redis
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.errors import AppError
from app.models.base import as_utc, utcnow
from app.models.community import CommunityProfile
from app.models.market import Stock
from app.models.paper import PaperPortfolio, PaperPortfolioStatus, PaperPosition
from app.models.user import User
from app.services.market_data import MarketDataService
from app.services.paper import ensure_enabled

CACHE_KEY = "paper:leaderboard:v1"
CACHE_TTL = 300
TOP = 20
MAX_PLAYERS = 2000
NICKNAME_RE = re.compile(r"^[A-Za-z0-9_-]{3,20}$")
RESERVED = {"admin", "superadmin", "support", "moderator", "official", "system", "gis"}


@dataclass
class Entry:
    rank: int
    nickname: str
    return_pct: float
    positions: int
    since: str


def validate_nickname(raw: str) -> str:
    nickname = raw.strip()
    if not NICKNAME_RE.fullmatch(nickname) or nickname.lower() in RESERVED:
        raise AppError(422, "Nickname: 3 to 20 letters, digits, _ or -", code="nickname_invalid")
    return nickname


async def nickname_in_use(db: AsyncSession, nickname: str, user_id: uuid.UUID) -> bool:
    """Taken by someone else, here or in the community: nobody can pose as another player."""
    name = nickname.lower()
    ranked = select(User.id).where(func.lower(User.leaderboard_nickname) == name, User.id != user_id)
    profile = select(CommunityProfile.user_id).where(
        func.lower(CommunityProfile.nickname) == name, CommunityProfile.user_id != user_id
    )
    return await db.scalar(ranked.union_all(profile).limit(1)) is not None


async def set_nickname(db: AsyncSession, redis: Redis, user: User, nickname: str | None) -> User:
    """Join (or rename) with a nickname, or leave with None. Unique ignoring case."""
    ensure_enabled(user)
    if nickname is not None:
        nickname = validate_nickname(nickname)
        if await nickname_in_use(db, nickname, user.id):
            raise AppError(409, "That nickname is taken", code="nickname_taken")
    user.leaderboard_nickname = nickname
    try:
        await db.commit()
    except IntegrityError as exc:  # two people picking the same name at the same moment
        await db.rollback()
        raise AppError(409, "That nickname is taken", code="nickname_taken") from exc
    await db.refresh(user)
    await redis.delete(CACHE_KEY)
    return user


async def _compute(db: AsyncSession, market: MarketDataService) -> list[Entry]:
    rows = (
        await db.execute(
            select(User.leaderboard_nickname, User.role, PaperPortfolio)
            .join(PaperPortfolio, PaperPortfolio.user_id == User.id)
            .where(
                User.leaderboard_nickname.is_not(None),
                User.is_active.is_(True),
                PaperPortfolio.status == PaperPortfolioStatus.active,
            )
            .limit(MAX_PLAYERS)
        )
    ).all()
    players = [(nick, p) for nick, role, p in rows if settings.paper_enabled_for(role.value if role else None)]
    if not players:
        return []
    ids = [p.id for _, p in players]
    positions = (
        await db.execute(
            select(PaperPosition.portfolio_id, PaperPosition.qty, PaperPosition.avg_cost, Stock.symbol)
            .join(Stock, Stock.id == PaperPosition.stock_id)
            .where(PaperPosition.portfolio_id.in_(ids))
        )
    ).all()
    prices: dict[str, Decimal] = {}
    for symbol in {row.symbol for row in positions}:
        peeked = await market.peek_quote(symbol)
        if peeked is not None:
            prices[symbol] = Decimal(str(peeked.value.price))
    value: dict[Any, Decimal] = {}
    count: dict[Any, int] = {}
    for row in positions:
        price = prices.get(row.symbol, row.avg_cost)
        value[row.portfolio_id] = value.get(row.portfolio_id, Decimal(0)) + price * row.qty
        count[row.portfolio_id] = count.get(row.portfolio_id, 0) + 1

    scored = []
    for nick, p in players:
        equity = p.cash + value.get(p.id, Decimal(0))
        pct = float((equity - p.starting_cash) / p.starting_cash * 100) if p.starting_cash else 0.0
        scored.append((round(pct, 2), as_utc(p.created_at), nick, count.get(p.id, 0)))
    # Higher return first; on a tie, whoever started earlier ranks higher.
    scored.sort(key=lambda s: (-s[0], s[1], s[2].lower()))
    return [
        Entry(rank=i + 1, nickname=nick, return_pct=pct, positions=n, since=since.date().isoformat())
        for i, (pct, since, nick, n) in enumerate(scored)
    ]


async def leaderboard(db: AsyncSession, redis: Redis, market: MarketDataService, user: User) -> dict[str, Any]:
    ensure_enabled(user)
    raw = await redis.get(CACHE_KEY)
    if raw is not None:
        cached = json.loads(raw)
        entries = [Entry(**e) for e in cached["entries"]]
        as_of = datetime.fromisoformat(cached["as_of"])
    else:
        entries, as_of = await _compute(db, market), utcnow()
        await redis.set(CACHE_KEY, json.dumps({"as_of": as_of.isoformat(), "entries": [asdict(e) for e in entries]}), ex=CACHE_TTL)
    mine = next((e for e in entries if user.leaderboard_nickname and e.nickname.lower() == user.leaderboard_nickname.lower()), None)
    return {
        "entries": [asdict(e) for e in entries[:TOP]],
        "me": asdict(mine) if mine else None,
        "nickname": user.leaderboard_nickname,
        "players": len(entries),
        "as_of": as_of,
    }
