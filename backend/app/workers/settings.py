"""arq worker: runs check_alerts every ALERT_CHECK_SECONDS.

Run:  arq app.workers.settings.WorkerSettings
"""

import logging
from typing import Any

from arq import cron
from arq.connections import RedisSettings
from redis.asyncio import Redis

from app.core.config import settings
from app.services.alerts import market_quote_fetcher, run_check_alerts

logger = logging.getLogger("app.workers")


def schedule(every_seconds: int) -> dict[str, set[int]]:
    """arq cron fields for 'every N seconds' (N divides 60, or is a whole number of minutes)."""
    if every_seconds < 60:
        if 60 % every_seconds:
            raise ValueError("ALERT_CHECK_SECONDS below 60 must divide 60 (e.g. 15, 20, 30)")
        return {"second": set(range(0, 60, every_seconds))}
    minutes, rest = divmod(every_seconds, 60)
    if rest or 60 % minutes:
        raise ValueError("ALERT_CHECK_SECONDS of 60 or more must be 60, 120, 180, 240, 300, 600, ...")
    return {"minute": set(range(0, 60, minutes)), "second": {0}}


async def startup(ctx: dict[str, Any]) -> None:
    """Open the app's Redis client and DB session factory for jobs."""
    from app.core.database import SessionLocal

    # arq configures its own "arq" logger; give our "app.*" loggers one handler of their own
    # (not the root logger, which would print arq's lines twice).
    app_logger = logging.getLogger("app")
    if not app_logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
        app_logger.addHandler(handler)
        app_logger.setLevel(logging.INFO)
        app_logger.propagate = False
    ctx["app_redis"] = Redis.from_url(settings.REDIS_URL, decode_responses=True)
    ctx["session_factory"] = SessionLocal
    logger.info("worker started; checking alerts every %ss", settings.ALERT_CHECK_SECONDS)


async def shutdown(ctx: dict[str, Any]) -> None:
    """Close HTTP clients, Redis and the DB engine."""
    from app.core.database import engine
    from app.providers.http import close_http_clients

    await close_http_clients()
    if (redis := ctx.get("app_redis")) is not None:
        await redis.aclose()
    await engine.dispose()
    logger.info("worker stopped")


async def check_alerts(ctx: dict[str, Any]) -> str:
    """Cron job: evaluate every active alert once (skips if a run is still going)."""
    redis: Redis = ctx["app_redis"]
    session_factory = ctx["session_factory"]
    summary = await run_check_alerts(session_factory, redis, market_quote_fetcher(redis, session_factory))
    return str(summary) if summary else "skipped: previous run still in progress"


class WorkerSettings:
    """arq settings (read by `arq app.workers.settings.WorkerSettings`)."""

    redis_settings = RedisSettings.from_dsn(settings.REDIS_URL)
    functions: list[Any] = []
    cron_jobs = [
        cron(
            check_alerts,
            **schedule(settings.ALERT_CHECK_SECONDS),
            run_at_startup=True,
            unique=True,  # arq won't enqueue the same cron run twice across workers
            timeout=max(settings.ALERT_CHECK_SECONDS * 5, 300),
            max_tries=1,
        )
    ]
    on_startup = startup
    on_shutdown = shutdown
    keep_result = 3600
