"""Fixed-window counters in Redis, used for login rate limiting."""

from redis.asyncio import Redis

KEY_PREFIX = "ratelimit:"


async def get_count(redis: Redis, key: str) -> tuple[int, int]:
    """Return (current count, seconds until the window resets) for a key."""
    full_key = KEY_PREFIX + key
    value = await redis.get(full_key)
    if value is None:
        return 0, 0
    ttl = await redis.ttl(full_key)
    return int(value), max(ttl, 0)


async def hit(redis: Redis, key: str, window_seconds: int) -> int:
    """Increment the counter for a key; the window starts at the first hit."""
    full_key = KEY_PREFIX + key
    async with redis.pipeline(transaction=True) as pipe:
        pipe.incr(full_key)
        pipe.expire(full_key, window_seconds, nx=True)
        count, _ = await pipe.execute()
    return int(count)


async def reset(redis: Redis, key: str) -> None:
    """Delete the counter for a key."""
    await redis.delete(KEY_PREFIX + key)
