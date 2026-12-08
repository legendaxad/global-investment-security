"""Small operational counters in Redis for the /admin status page and the admin alerts.

Per-minute buckets (stats:<name>:<epoch minute>, kept 2 hours) summed over a window: cheap
(INCR + one MGET of 60 keys) and good enough for "in the last hour". Recording never fails a
request: Redis errors are swallowed.
"""

import json
import logging
import time

from redis.asyncio import Redis
from redis.exceptions import RedisError

logger = logging.getLogger(__name__)

BUCKET_TTL = 7200
PREFIX = "stats:"


def _minute(now: float | None = None) -> int:
    return int((now if now is not None else time.time()) // 60)


async def incr(redis: Redis, name: str, now: float | None = None) -> None:
    key = f"{PREFIX}{name}:{_minute(now)}"
    try:
        async with redis.pipeline(transaction=False) as pipe:
            pipe.incr(key)
            pipe.expire(key, BUCKET_TTL)
            await pipe.execute()
    except RedisError:
        logger.debug("stats incr failed", exc_info=True)


async def total(redis: Redis, name: str, minutes: int = 60, now: float | None = None) -> int:
    """Sum of the last `minutes` buckets (the current minute included)."""
    current = _minute(now)
    keys = [f"{PREFIX}{name}:{m}" for m in range(current - minutes + 1, current + 1)]
    values = await redis.mget(keys)
    return sum(int(v) for v in values if v)


async def set_status(redis: Redis, name: str, value: dict[str, object], ttl: int | None = None) -> None:
    """A small JSON status value (last error, last run, heartbeat)."""
    try:
        await redis.set(f"status:{name}", json.dumps(value, default=str), ex=ttl)
    except RedisError:
        logger.debug("status write failed", exc_info=True)


async def get_status(redis: Redis, name: str) -> dict[str, object] | None:
    raw = await redis.get(f"status:{name}")
    if not raw:
        return None
    try:
        value = json.loads(raw)
    except ValueError:
        return None
    return value if isinstance(value, dict) else None
