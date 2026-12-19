"""arq worker: check_alerts every ALERT_CHECK_SECONDS; send_telegram_notifications and
send_admin_messages every NOTIFY_INTERVAL_SECONDS; admin_watch (Telegram alerts to the
superadmin, provider peaks) every minute; daily_report (checks every hour, sends once a day at
ADMIN_DAILY_REPORT_HOUR in ADMIN_REPORT_TIMEZONE); purge_old_records daily; fill_paper_orders
(paper trading, v1.2.0) every PAPER_FILL_SECONDS, 30 s after check_alerts; earnings_reminders
and dividend_reminders hourly (they act at 5 PM New York time).

Run:  arq app.workers.settings.WorkerSettings
"""

import logging
from typing import Any

from arq import cron
from arq.connections import RedisSettings
from redis.asyncio import Redis

from app.core import stats
from app.core.config import settings
from app.core.observability import init_sentry, setup_logging
from app.models.base import utcnow
from app.services import admin_notify, admin_report, admin_status, forgot_password, paper
from app.services.alerts import market_quote_fetcher, run_check_alerts
from app.services.telegram_sender import build_sender, run_send_telegram

logger = logging.getLogger("app.workers")


def schedule(every_seconds: int) -> dict[str, set[int]]:
    """arq cron fields for 'every N seconds' (N divides 60, or is a whole number of minutes)."""
    if every_seconds < 60:
        if 60 % every_seconds:
            raise ValueError("an interval below 60 seconds must divide 60 (e.g. 10, 15, 20, 30)")
        return {"second": set(range(0, 60, every_seconds))}
    minutes, rest = divmod(every_seconds, 60)
    if rest or 60 % minutes:
        raise ValueError("an interval of 60 seconds or more must be 60, 120, 180, 240, 300, 600, ...")
    return {"minute": set(range(0, 60, minutes)), "second": {0}}


def offset_schedule(every_seconds: int, offset: int = 30) -> dict[str, set[int]]:
    """Like schedule(), but at `offset` seconds past the minute (away from check_alerts at :00)."""
    fields = schedule(every_seconds)
    if "minute" in fields:
        return {"minute": fields["minute"], "second": {offset}}
    return {"second": {(second + offset) % 60 for second in fields["second"]}}


async def startup(ctx: dict[str, Any]) -> None:
    """Open the app's Redis client and DB session factory for jobs."""
    from app.core.database import SessionLocal

    setup_logging("worker")
    init_sentry("worker")
    ctx["app_redis"] = Redis.from_url(settings.REDIS_URL, decode_responses=True)
    ctx["session_factory"] = SessionLocal
    ctx["telegram_sender"] = build_sender()
    logger.info(
        "worker started; checking alerts every %ss; telegram delivery %s",
        settings.ALERT_CHECK_SECONDS,
        f"every {settings.NOTIFY_INTERVAL_SECONDS}s" if ctx["telegram_sender"] else "OFF (TELEGRAM_BOT_TOKEN not set)",
    )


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
    result = str(summary) if summary else "skipped: previous run still in progress"
    # The worker's heartbeat on /admin: the time and summary of the last run.
    await stats.set_status(redis, "check_alerts", {"at": utcnow().isoformat(), "summary": result}, ttl=86400)
    return result


async def purge_old_records(ctx: dict[str, Any]) -> str:
    """Daily: drop audit logs and dead sessions past their retention (see the privacy page)."""
    from app.services.account import purge_old_records as purge

    async with ctx["session_factory"]() as db:
        audits, sessions = await purge(db)
    return f"purged audit_logs={audits} sessions={sessions}"


async def send_telegram_notifications(ctx: dict[str, Any]) -> str:
    """Cron job: deliver one batch of queued alert notifications to Telegram."""
    result = await run_send_telegram(ctx["session_factory"], ctx["app_redis"], ctx["telegram_sender"])
    return str(result)


async def send_admin_messages(ctx: dict[str, Any]) -> str:
    """Cron job: deliver queued messages to the superadmin's Telegram (app.services.admin_notify)."""
    sent = await admin_notify.deliver(ctx["session_factory"], ctx["app_redis"], ctx["telegram_sender"])
    # The same job delivers "Forgot password?" links to the user's own linked chat (v1.2.0).
    links = await forgot_password.deliver(ctx["session_factory"], ctx["app_redis"], ctx["telegram_sender"])
    return f"admin messages sent={sent} reset links sent={links}"


async def fill_paper_orders(ctx: dict[str, Any]) -> str:
    """Cron job: fill due paper (virtual money) orders from the shared quote cache."""
    redis: Redis = ctx["app_redis"]
    session_factory = ctx["session_factory"]
    summary = await paper.run_fill_paper_orders(session_factory, redis, market_quote_fetcher(redis, session_factory))
    result = str(summary) if summary else "skipped (off, or a run is in progress)"
    await stats.set_status(redis, "fill_paper_orders", {"at": utcnow().isoformat(), "summary": result}, ttl=86400)
    return result


async def admin_watch(ctx: dict[str, Any]) -> str:
    """Cron job: check the status snapshot and alert the superadmin (one message per issue per hour)."""
    async with ctx["session_factory"]() as db:
        snapshot = await admin_status.collect(db, ctx["app_redis"])
    await admin_report.record_provider_peaks(
        ctx["app_redis"], {p["name"]: p["calls_last_minute"] for p in snapshot["providers"]["items"]}
    )
    found = admin_status.issues(snapshot)
    queued = [key for key, text in found if await admin_notify.alert_once(ctx["app_redis"], key, f"\u26a0\ufe0f {text}")]
    if queued:
        logger.warning("admin alerts queued: %s", ", ".join(queued))
    return f"admin_watch: issues={len(found)} queued={len(queued)}"


async def daily_report(ctx: dict[str, Any]) -> str:
    """Hourly: queue the superadmin's daily report if this is the report hour (once a day)."""
    async with ctx["session_factory"]() as db:
        queued = await admin_report.daily_report(db, ctx["app_redis"])
    return f"daily_report: {'queued' if queued else 'not due'}"


async def earnings_reminders(ctx: dict[str, Any]) -> str:
    """Hourly: at 5 PM New York time, queue Telegram reminders for tomorrow's earnings."""
    from app.providers.registry import build_providers
    from app.services import earnings
    from app.services.market_data import MarketDataService

    redis: Redis = ctx["app_redis"]
    async with ctx["session_factory"]() as db:
        service = MarketDataService(redis, db, build_providers(redis))
        summary = await earnings.queue_reminders(db, redis, service)
    return str(summary)


async def dividend_reminders(ctx: dict[str, Any]) -> str:
    """Hourly: warm the dividend cache a few symbols at a time; at 5 PM New York time, queue
    Telegram reminders for stocks that go ex-dividend on the next trading day (opt-in)."""
    from app.providers.registry import build_providers
    from app.services import dividends
    from app.services.market_data import MarketDataService

    redis: Redis = ctx["app_redis"]
    async with ctx["session_factory"]() as db:
        service = MarketDataService(redis, db, build_providers(redis))
        summary = await dividends.queue_reminders(db, redis, service)
    return str(summary)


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
        ),
        cron(
            send_telegram_notifications,
            **schedule(settings.NOTIFY_INTERVAL_SECONDS),
            unique=True,
            timeout=120,
            max_tries=1,
        ),
        cron(
            send_admin_messages,
            **schedule(settings.NOTIFY_INTERVAL_SECONDS),
            unique=True,
            timeout=60,
            max_tries=1,
        ),
        cron(admin_watch, **schedule(60), unique=True, timeout=60, max_tries=1),
        # Paper trading fills: 30 s after check_alerts, so the two don't ask the provider at once.
        cron(
            fill_paper_orders,
            **offset_schedule(settings.PAPER_FILL_SECONDS),
            unique=True,
            timeout=max(settings.PAPER_FILL_SECONDS * 5, 300),
            max_tries=1,
        ),
        # Every hour at :00:30 (the job itself checks the hour in ADMIN_REPORT_TIMEZONE, so a
        # server in UTC and daylight saving both work). run_at_startup: a restart during the
        # report hour still sends it (at most once a day: a Redis key per local date).
        cron(daily_report, minute={0}, second={30}, run_at_startup=True, unique=True, timeout=120, max_tries=1),
        # Hourly at :05; the job itself only acts at 5 PM New York time on a trading day.
        cron(earnings_reminders, minute={5}, second={0}, unique=True, timeout=120, max_tries=1),
        # Hourly at :07 (after the earnings job); acts at 5 PM New York time on a trading day.
        cron(dividend_reminders, minute={7}, second={0}, unique=True, timeout=120, max_tries=1),
        # Daily at 03:30 server time (after the 03:00 backup).
        cron(purge_old_records, hour={3}, minute={30}, second={0}, unique=True, timeout=600, max_tries=1),
    ]
    # Health: the worker refreshes this Redis key every minute; `arq --check` (the container
    # health check) fails once it is missing, i.e. the worker stopped polling.
    health_check_interval = 60
    max_jobs = settings.ARQ_MAX_JOBS  # 4 is enough (small profile): the cron jobs are short and wait their turn
    on_startup = startup
    on_shutdown = shutdown
    keep_result = 3600
