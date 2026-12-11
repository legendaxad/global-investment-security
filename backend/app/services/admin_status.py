"""The /admin status page: one read-only snapshot of the whole stack.

No Docker socket: every value comes from what the backend can already see.
  services   heartbeats in Redis: backend (itself, every 30 s), worker (the last check_alerts
             run), bot (POSTs a heartbeat to the internal API every 60 s). Stale = older than
             3x its interval.
  database   size, connections, row counts, the Alembic revision
  redis      INFO: memory vs maxmemory, keys, evictions, OOM errors
  providers  calls in the last minute (the shared limiter's window), last error, rate limits,
             quotes served from cache in the last hour
  alerts     active alerts, notifications of the last 24 h by status, the last check_alerts
  security   failed logins (24 h), IPs currently over the login limit, the latest audit events
  host       /proc/meminfo and /proc/uptime (a container sees the host's), free disk of the
             filesystem holding STATE_DIR
  app        version (TAG), environment, certificate expiry (STATE_DIR/cert.pem), last backup
             (STATE_DIR/backup.json)
Each section has a level: ok | warn | error | unknown. `issues()` turns a snapshot into the
alerts the worker sends to the superadmin.
"""

import json
import logging
import os
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Literal

from cryptography import x509
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import func, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import stats
from app.core.config import settings
from app.core.provider_limiter import KEY_PREFIX as LIMITER_PREFIX
from app.models.base import as_utc, utcnow
from app.models.features import Alert, Notification, NotificationStatus, Watchlist
from app.models.user import AuditEvent, AuditLog, User

logger = logging.getLogger(__name__)

Level = Literal["ok", "warn", "error", "unknown"]
BACKEND_HEARTBEAT_SECONDS = 30
BOT_HEARTBEAT_SECONDS = 60
STALE_FACTOR = 3
STARTED_AT = time.time()
PROVIDER_LIMITS = {"finnhub": "FINNHUB_CALLS_PER_MINUTE", "massive": "MASSIVE_CALLS_PER_MINUTE"}
PROVIDER_RATE_LIMIT_ALERT = 5  # rate-limited this many times in an hour -> alert


def worst(levels: list[Level]) -> Level:
    for level in ("error", "warn", "unknown"):
        if level in levels:
            return level  # type: ignore[return-value]
    return "ok"


def _age(at: object, now: datetime) -> float | None:
    if not isinstance(at, str):
        return None
    try:
        return (now - as_utc(datetime.fromisoformat(at))).total_seconds()
    except ValueError:
        return None


# --- services ------------------------------------------------------------------------------


async def beat_backend(redis: Redis) -> None:
    """Called by the API process every BACKEND_HEARTBEAT_SECONDS."""
    await stats.set_status(redis, "backend", {"at": utcnow().isoformat(), "pid": os.getpid()}, ttl=3600)


async def beat_bot(redis: Redis, mode: str | None) -> None:
    await stats.set_status(redis, "bot", {"at": utcnow().isoformat(), "mode": mode or "unknown"}, ttl=3600)


async def services(redis: Redis, now: datetime) -> list[dict[str, Any]]:
    rows = []
    specs = (
        ("backend", "backend", BACKEND_HEARTBEAT_SECONDS),
        ("worker", "check_alerts", settings.ALERT_CHECK_SECONDS),
        ("bot", "bot", BOT_HEARTBEAT_SECONDS),
    )
    for name, key, interval in specs:
        value = await stats.get_status(redis, key)
        age = _age(value.get("at"), now) if value else None
        if name == "backend":
            level: Level = "ok"  # it is answering this request
            age = age if age is not None else 0.0
        elif age is None:
            level = "error"
        else:
            level = "ok" if age <= interval * STALE_FACTOR else "error"
        detail = None
        if value and name == "worker":
            detail = str(value.get("summary", ""))[:200]
        if value and name == "bot":
            detail = f"mode: {value.get('mode', 'unknown')}"
        rows.append({
            "name": name, "level": level, "last_seen": value.get("at") if value else None,
            "age_seconds": None if age is None else round(age), "interval_seconds": interval, "detail": detail,
        })
    return rows


# --- database ------------------------------------------------------------------------------


async def database(db: AsyncSession) -> dict[str, Any]:
    out: dict[str, Any] = {"level": "ok", "size_bytes": None, "connections": None, "max_connections": None,
                           "alembic_revision": None, "rows": {}}
    for name, model in (("users", User), ("watchlists", Watchlist), ("alerts", Alert), ("notifications", Notification)):
        out["rows"][name] = await db.scalar(select(func.count()).select_from(model)) or 0
    if db.bind.dialect.name == "postgresql":
        try:
            out["size_bytes"] = await db.scalar(text("SELECT pg_database_size(current_database())"))
            out["connections"] = await db.scalar(
                text("SELECT count(*) FROM pg_stat_activity WHERE datname = current_database()")
            )
            out["max_connections"] = int(await db.scalar(text("SHOW max_connections")) or 0) or None
        except SQLAlchemyError:
            await db.rollback()
            out["level"] = "unknown"
    try:
        out["alembic_revision"] = await db.scalar(text("SELECT version_num FROM alembic_version"))
    except SQLAlchemyError:
        await db.rollback()  # no alembic_version table (tests)
    if out["connections"] and out["max_connections"] and out["connections"] > 0.8 * out["max_connections"]:
        out["level"] = "warn"
    return out


# --- redis ---------------------------------------------------------------------------------


async def redis_info(redis: Redis) -> dict[str, Any]:
    out: dict[str, Any] = {"level": "unknown", "used_bytes": None, "max_bytes": None, "percent": None,
                           "keys": None, "evicted_keys": None, "oom_errors": None}
    try:
        memory = await redis.info("memory")
        out["used_bytes"] = memory.get("used_memory")
        out["max_bytes"] = memory.get("maxmemory") or None
        out["keys"] = await redis.dbsize()
        stats_info = await redis.info("stats")
        out["evicted_keys"] = stats_info.get("evicted_keys")
        try:
            errors = await redis.info("errorstats")
            oom = errors.get("errorstat_OOM")
            out["oom_errors"] = int(oom.get("count", 0)) if isinstance(oom, dict) else 0
        except (RedisError, AttributeError):
            pass
    except (RedisError, AttributeError, NotImplementedError):
        logger.debug("redis INFO failed", exc_info=True)
        return out
    if out["used_bytes"] is not None and out["max_bytes"]:
        out["percent"] = round(100 * out["used_bytes"] / out["max_bytes"], 1)
    percent = out["percent"] or 0
    out["level"] = "error" if (out["oom_errors"] or 0) > 0 and percent > 95 else (
        "warn" if percent > settings.REDIS_MEMORY_WARN_PERCENT or (out["oom_errors"] or 0) > 0 else "ok"
    )
    return out


# --- providers -----------------------------------------------------------------------------


async def providers(redis: Redis) -> dict[str, Any]:
    now_s, now_us = await redis.time()
    now_ms = int(now_s) * 1000 + int(now_us) // 1000
    rows = []
    for name, limit_setting in PROVIDER_LIMITS.items():
        calls = await redis.zcount(LIMITER_PREFIX + name, now_ms - 60_000, "+inf")
        limit = getattr(settings, limit_setting)
        last_error = await stats.get_status(redis, f"provider:{name}:last_error")
        rate_limited = await stats.total(redis, f"provider_rate_limited:{name}")
        configured = getattr(settings, f"{name.upper()}_API_KEY") is not None
        level: Level = "ok" if configured else "unknown"
        if rate_limited >= PROVIDER_RATE_LIMIT_ALERT:
            level = "warn"
        rows.append({"name": name, "configured": configured, "calls_last_minute": calls, "limit_per_minute": limit,
                     "rate_limited_last_hour": rate_limited, "last_error": last_error, "level": level})
    return {"items": rows, "quote_cache_hits_last_hour": await stats.total(redis, "quote_cache_hits"),
            "level": worst([r["level"] for r in rows if r["configured"]] or ["unknown"])}


# --- paper trading (v1.2.0) ------------------------------------------------------------------


async def paper_info(db: AsyncSession, redis: Redis, now: datetime) -> dict[str, Any]:
    """Mode, the last 24 h and the fill job's last run. Informational: never raises the level."""
    from app.services import paper

    last = await stats.get_status(redis, "fill_paper_orders")
    return {"mode": settings.PAPER_TRADING_ENABLED, **(await paper.admin_stats(db, now)),
            "last_run": last, "level": "unknown" if settings.PAPER_TRADING_ENABLED == "off" else "ok"}


# --- alerts --------------------------------------------------------------------------------


async def alerts(db: AsyncSession, redis: Redis, now: datetime) -> dict[str, Any]:
    active = await db.scalar(select(func.count()).select_from(Alert).where(Alert.is_active.is_(True))) or 0
    since = now - timedelta(hours=24)
    counts = {s.value: 0 for s in NotificationStatus}
    rows = await db.execute(
        select(Notification.status, func.count()).where(Notification.created_at >= since).group_by(Notification.status)
    )
    for status, count in rows:
        counts[NotificationStatus(status).value] = count
    last = await stats.get_status(redis, "check_alerts")
    level: Level = "warn" if counts.get("failed", 0) > 0 else "ok"
    return {"active": active, "notifications_24h": counts, "last_check": last, "level": level}


# --- security ------------------------------------------------------------------------------


async def rate_limited_ips(redis: Redis) -> int:
    count = 0
    async for key in redis.scan_iter(match="ratelimit:login:ip:*", count=500):
        value = await redis.get(key)
        if value and int(value) >= settings.LOGIN_MAX_ATTEMPTS_PER_IP:
            count += 1
    return count


async def recent_audit(db: AsyncSession, limit: int = 20) -> list[dict[str, Any]]:
    rows = await db.execute(
        select(AuditLog, User.email).outerjoin(User, User.id == AuditLog.user_id)
        .order_by(AuditLog.id.desc()).limit(limit)
    )
    return [audit_row(log, email) for log, email in rows]


def audit_row(log: AuditLog, email: str | None) -> dict[str, Any]:
    return {"id": log.id, "event": AuditEvent(log.event).value, "created_at": as_utc(log.created_at),
            "email": email, "ip": log.ip, "details": log.details}


async def security(db: AsyncSession, redis: Redis, now: datetime) -> dict[str, Any]:
    failed = await db.scalar(
        select(func.count()).select_from(AuditLog).where(
            AuditLog.event == AuditEvent.login_failed, AuditLog.created_at >= now - timedelta(hours=24)
        )
    ) or 0
    admin_failed = await db.scalar(
        select(func.count()).select_from(AuditLog).where(
            AuditLog.event.in_([AuditEvent.admin_login_failed, AuditEvent.admin_bot_unlock_failed]),
            AuditLog.created_at >= now - timedelta(hours=24),
        )
    ) or 0
    ips = await rate_limited_ips(redis)
    level: Level = "warn" if failed >= 20 or ips > 0 or admin_failed > 0 else "ok"
    return {"failed_logins_24h": failed, "failed_admin_attempts_24h": admin_failed, "rate_limited_ips": ips,
            "recent_events": await recent_audit(db), "level": level}


# --- host ----------------------------------------------------------------------------------


def _meminfo(path: str = "/proc/meminfo") -> dict[str, int]:
    values: dict[str, int] = {}
    with open(path, encoding="ascii") as f:
        for line in f:
            key, _, rest = line.partition(":")
            parts = rest.split()
            if parts and parts[0].isdigit():
                values[key] = int(parts[0]) * 1024  # kB -> bytes
    return values


def host(state_dir: str | None = None, meminfo_path: str = "/proc/meminfo", uptime_path: str = "/proc/uptime") -> dict[str, Any]:
    out: dict[str, Any] = {"level": "unknown", "mem_total": None, "mem_available": None, "swap_total": None,
                           "swap_free": None, "uptime_seconds": None, "disk_free": None, "disk_total": None}
    try:
        mem = _meminfo(meminfo_path)
        out.update(mem_total=mem.get("MemTotal"), mem_available=mem.get("MemAvailable"),
                   swap_total=mem.get("SwapTotal"), swap_free=mem.get("SwapFree"))
        with open(uptime_path, encoding="ascii") as f:
            out["uptime_seconds"] = int(float(f.read().split()[0]))
    except (OSError, ValueError, IndexError):
        return out
    try:
        disk = os.statvfs(state_dir or settings.STATE_DIR or "/")
        out["disk_free"] = disk.f_bavail * disk.f_frsize
        out["disk_total"] = disk.f_blocks * disk.f_frsize
    except OSError:
        pass
    available_mb = (out["mem_available"] or 0) / 1024 / 1024
    level: Level = "error" if available_mb < settings.HOST_MEMORY_MIN_MB else "ok"
    if out["disk_free"] is not None and out["disk_total"] and out["disk_free"] < 0.1 * out["disk_total"]:
        level = worst([level, "warn"])
    out["level"] = level
    return out


# --- app: version, certificate, backup -----------------------------------------------------


def certificate(state_dir: str, now: datetime) -> dict[str, Any] | None:
    if not state_dir:
        return None
    path = Path(state_dir) / "cert.pem"
    try:
        cert = x509.load_pem_x509_certificate(path.read_bytes())
    except (OSError, ValueError):
        return {"expires_at": None, "days_left": None, "level": "unknown"}
    expires = cert.not_valid_after_utc
    days = (expires - now).total_seconds() / 86400
    level: Level = "error" if days < 3 else ("warn" if days < settings.CERT_WARN_DAYS else "ok")
    return {"expires_at": expires, "days_left": int(days), "level": level}


def backup(state_dir: str, now: datetime) -> dict[str, Any] | None:
    if not state_dir:
        return None
    try:
        info = json.loads((Path(state_dir) / "backup.json").read_text())
        finished = as_utc(datetime.fromisoformat(str(info["finished_at"]).replace("Z", "+00:00")))
    except (OSError, ValueError, KeyError, TypeError):
        return {"finished_at": None, "age_hours": None, "level": "error", "file": None, "size_bytes": None,
                "encrypted": None, "offsite": None}
    age = (now - finished).total_seconds() / 3600
    return {"finished_at": finished, "age_hours": round(age, 1),
            "level": "ok" if age <= settings.BACKUP_MAX_AGE_HOURS else "error",
            "file": info.get("file"), "size_bytes": info.get("size_bytes"),
            "encrypted": info.get("encrypted"), "offsite": info.get("offsite")}


def app_info(now: datetime) -> dict[str, Any]:
    cert = certificate(settings.STATE_DIR, now)
    last_backup = backup(settings.STATE_DIR, now)
    levels: list[Level] = [x["level"] for x in (cert, last_backup) if x is not None]
    return {"version": settings.APP_VERSION or "dev", "environment": settings.ENV,
            "registration_mode": settings.registration_mode, "certificate": cert, "backup": last_backup,
            "level": worst(levels) if levels else "ok"}


# --- all -----------------------------------------------------------------------------------


async def collect(db: AsyncSession, redis: Redis, now: datetime | None = None) -> dict[str, Any]:
    now = now or utcnow()
    snapshot: dict[str, Any] = {
        "generated_at": now,
        "services": await services(redis, now),
        "database": await database(db),
        "redis": await redis_info(redis),
        "providers": await providers(redis),
        "alerts": await alerts(db, redis, now),
        "security": await security(db, redis, now),
        "host": host(),
        "app": app_info(now),
        "paper": await paper_info(db, redis, now),
    }
    levels: list[Level] = [s["level"] for s in snapshot["services"]]
    levels += [snapshot[k]["level"] for k in ("database", "redis", "providers", "alerts", "security", "host", "app")]
    snapshot["level"] = worst([lvl for lvl in levels if lvl != "unknown"])
    return snapshot


def issues(snapshot: dict[str, Any]) -> list[tuple[str, str]]:
    """(issue key, message) pairs worth a Telegram alert. The key de-duplicates per hour."""
    out: list[tuple[str, str]] = []
    for svc in snapshot["services"]:
        if svc["level"] == "error":
            age = svc["age_seconds"]
            seen = f"last seen {age // 60} min ago" if age is not None else "no heartbeat yet"
            out.append((f"stale:{svc['name']}", f"Service <b>{svc['name']}</b> heartbeat is stale ({seen})."))
    redis_ = snapshot["redis"]
    if redis_["percent"] is not None and redis_["percent"] > settings.REDIS_MEMORY_WARN_PERCENT:
        out.append(("redis_memory", f"Redis memory at {redis_['percent']}% of maxmemory."))
    host_ = snapshot["host"]
    if host_["mem_available"] is not None and host_["mem_available"] < settings.HOST_MEMORY_MIN_MB * 1024 * 1024:
        out.append(("host_memory", f"Host memory available: {host_['mem_available'] // 1048576} MB "
                                   f"(below {settings.HOST_MEMORY_MIN_MB} MB)."))
    for provider in snapshot["providers"]["items"]:
        if provider["rate_limited_last_hour"] >= PROVIDER_RATE_LIMIT_ALERT:
            out.append((f"provider_rate_limit:{provider['name']}",
                        f"{provider['name']} rate limit hit {provider['rate_limited_last_hour']} times in the last hour."))
    cert = snapshot["app"]["certificate"]
    if cert and cert["days_left"] is not None and cert["days_left"] < settings.CERT_WARN_DAYS:
        out.append(("certificate", f"The TLS certificate expires in {cert['days_left']} days. "
                                   "Check the renew_certs.sh cron job."))
    last_backup = snapshot["app"]["backup"]
    if last_backup and last_backup["level"] == "error":
        when = f"{last_backup['age_hours']} h ago" if last_backup["age_hours"] is not None else "never recorded"
        out.append(("backup", f"No successful backup in {settings.BACKUP_MAX_AGE_HOURS} h (last: {when})."))
    return out
