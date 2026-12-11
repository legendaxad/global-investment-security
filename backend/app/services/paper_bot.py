"""Two-step paper trading actions in the bot: /buy, /sell and /reset show an estimate with
[Confirm] [Cancel] buttons first.

prepare_*() stores what the user asked for in Redis under a random 16-character token (it fits
Telegram's 64-byte callback data) for ADMIN_CONFIRM_SECONDS; confirm() takes it once (GETDEL),
checks it belongs to the same user and only then places the order or resets. The bot's callback
data is never trusted on its own: it only names the token. The token is also the order's
client_order_id, so a retried confirmation can't place a second order.
"""

import json
import secrets
from dataclasses import dataclass
from typing import Any

from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.errors import AppError
from app.models import PaperOrderSide, User
from app.services import paper
from app.services.paper import Estimate, OrderView, QuoteFetcher

PREFIX = "paper:confirm:"
TOKEN_RE = r"^[A-Za-z0-9_-]{16}$"
EXPIRED = AppError(410, "This confirmation has expired. Start again.", code="confirm_expired")


@dataclass
class Prepared:
    token: str
    expires_in: int
    estimate: Estimate | None = None
    resets_left: int | None = None


async def _store(redis: Redis, user: User, payload: dict[str, Any]) -> str:
    token = secrets.token_urlsafe(12)
    await redis.set(PREFIX + token, json.dumps({"user": str(user.id), **payload}), ex=settings.ADMIN_CONFIRM_SECONDS)
    return token


async def prepare_order(
    db: AsyncSession, redis: Redis, user: User, fetch: QuoteFetcher, *, symbol: str, side: PaperOrderSide, qty: int
) -> Prepared:
    est = await paper.preview_order(db, user, fetch, symbol=symbol, side=side, qty=qty)
    token = await _store(redis, user, {"action": "order", "symbol": est.symbol, "side": side.value, "qty": qty})
    return Prepared(token, settings.ADMIN_CONFIRM_SECONDS, estimate=est)


async def prepare_reset(db: AsyncSession, redis: Redis, user: User) -> Prepared:
    paper.ensure_enabled(user)
    left, _ = await paper._resets_left(db, user.id, paper.utcnow())
    token = await _store(redis, user, {"action": "reset"})
    return Prepared(token, settings.ADMIN_CONFIRM_SECONDS, resets_left=left)


async def confirm(
    db: AsyncSession, redis: Redis, user: User, fetch: QuoteFetcher, token: str
) -> tuple[str, OrderView | None]:
    """Run the prepared action. Returns ("order", order) or ("reset", None)."""
    raw = await redis.getdel(PREFIX + token)
    if raw is None:
        raise EXPIRED
    entry = json.loads(raw)
    if entry.get("user") != str(user.id):  # someone else's button: say nothing about it
        raise EXPIRED
    if entry["action"] == "reset":
        await paper.reset_portfolio(db, user, user_agent="telegram", channel="telegram")
        return "reset", None
    view, _ = await paper.place_order(
        db, user, fetch, symbol=entry["symbol"], side=PaperOrderSide(entry["side"]), qty=int(entry["qty"]),
        client_order_id=f"tg-{token}",
    )
    return "order", view


async def cancel(redis: Redis, user: User, token: str) -> None:
    raw = await redis.get(PREFIX + token)
    if raw is not None and json.loads(raw).get("user") == str(user.id):  # someone else's: leave it
        await redis.delete(PREFIX + token)
