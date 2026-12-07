"""Shared, cross-process rate limiter for outgoing provider calls.

A sliding-window log in a Redis sorted set per provider. Each attempt runs one MULTI/EXEC
transaction that drops old entries, adds itself and counts. If the count is over the limit
the attempt removes its own entry and waits. Because every transaction sees all entries
added before it, the limiter can be too strict for a moment but never lets more than
`limit` calls through in any `window` seconds, across all app processes and scripts.
Time comes from the Redis server clock, so every process agrees on it.
"""

import asyncio
import math
import time
import uuid

from redis.asyncio import Redis

from app.providers.errors import ProviderRateLimited

KEY_PREFIX = "provider_limit:"


class ProviderLimiter:
    """Allow at most `limits[provider]` calls per `window_seconds`."""

    def __init__(self, redis: Redis, limits: dict[str, int], window_seconds: int = 60) -> None:
        self.redis = redis
        self.limits = limits
        self.window_ms = window_seconds * 1000

    async def _now_ms(self) -> int:
        seconds, micros = await self.redis.time()
        return int(seconds) * 1000 + int(micros) // 1000

    async def try_acquire(self, provider: str) -> int:
        """Take a slot if one is free. Return 0 on success, else ms until one frees up."""
        limit = self.limits[provider]
        key = KEY_PREFIX + provider
        now = await self._now_ms()
        member = f"{now}:{uuid.uuid4().hex}"
        async with self.redis.pipeline(transaction=True) as pipe:
            pipe.zremrangebyscore(key, 0, now - self.window_ms)
            pipe.zadd(key, {member: now})
            pipe.zcard(key)
            pipe.pexpire(key, self.window_ms)
            _, _, count, _ = await pipe.execute()
        if count <= limit:
            return 0

        await self.redis.zrem(key, member)
        oldest = await self.redis.zrange(key, 0, 0, withscores=True)
        if not oldest:
            return 1
        return max(1, int(oldest[0][1]) + self.window_ms - now)

    async def acquire(self, provider: str, max_wait: float) -> None:
        """Wait up to `max_wait` seconds for a slot, else raise ProviderRateLimited."""
        deadline = time.monotonic() + max_wait
        while True:
            wait_ms = await self.try_acquire(provider)
            if wait_ms == 0:
                return
            remaining = deadline - time.monotonic()
            wait_s = wait_ms / 1000
            if wait_s > remaining:
                raise ProviderRateLimited(provider, retry_after=math.ceil(wait_s))
            await asyncio.sleep(wait_s + 0.05)

    async def reset(self, provider: str) -> None:
        """Forget all recorded calls (tests and admin use)."""
        await self.redis.delete(KEY_PREFIX + provider)
