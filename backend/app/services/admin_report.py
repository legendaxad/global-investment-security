"""The superadmin's numbers: /stats in the bot and the daily report (worker job daily_report).

collect() gathers counts from the database plus the same host / Redis / certificate / backup
checks as the /admin status page; render() turns them into one Telegram HTML message
(English: an operator view). Nothing here contains a password hash, a secret or a Telegram id.

Provider peaks: the worker's admin_watch job (every minute) records the calls of the last
minute per provider; the highest value per hour is kept for 2 days, and the report shows the
highest of the last 24 hours.
"""

import html
import logging
import time
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from redis.asyncio import Redis
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.base import utcnow
from app.models.features import Alert, Notification, NotificationStatus
from app.models.user import AuditEvent, AuditLog, User
from app.services import admin_status, paper

logger = logging.getLogger(__name__)

PEAK_PREFIX = "stats:provider_peak:"
PEAK_TTL = 2 * 86400
REPORT_SENT_PREFIX = "admin:daily_report:"


# --- provider peaks --------------------------------------------------------------------------


def _hour(now: float | None = None) -> int:
    return int((now if now is not None else time.time()) // 3600)


async def record_provider_peaks(redis: Redis, calls: dict[str, int], now: float | None = None) -> None:
    """Keep the highest calls-per-minute seen in this hour, per provider."""
    hour = _hour(now)
    for name, value in calls.items():
        key = f"{PEAK_PREFIX}{name}:{hour}"
        current = await redis.get(key)
        if current is None or int(current) < value:
            await redis.set(key, value, ex=PEAK_TTL)


async def provider_peaks(redis: Redis, hours: int = 24, now: float | None = None) -> dict[str, int]:
    current = _hour(now)
    out: dict[str, int] = {}
    for name in admin_status.PROVIDER_LIMITS:
        keys = [f"{PEAK_PREFIX}{name}:{h}" for h in range(current - hours + 1, current + 1)]
        values = [int(v) for v in await redis.mget(keys) if v]
        out[name] = max(values, default=0)
    return out


# --- numbers ---------------------------------------------------------------------------------


async def _count(db: AsyncSession, model: Any, *conditions: Any) -> int:
    return await db.scalar(select(func.count()).select_from(model).where(*conditions)) or 0


async def collect(db: AsyncSession, redis: Redis, now: datetime | None = None) -> dict[str, Any]:
    now = now or utcnow()
    day, week = now - timedelta(hours=24), now - timedelta(days=7)
    live = (User.deleted_at.is_(None),)
    users = {
        "total": await _count(db, User, *live),
        "new_24h": await _count(db, User, *live, User.created_at >= day),
        "new_7d": await _count(db, User, *live, User.created_at >= week),
        "active_24h": await _count(db, User, *live, User.last_login_at >= day),
        "active_7d": await _count(db, User, *live, User.last_login_at >= week),
        "telegram_linked": await _count(db, User, *live, User.telegram_id.is_not(None)),
        "disabled": await _count(db, User, *live, User.is_active.is_(False)),
    }
    alerts = {
        "active": await _count(db, Alert, Alert.is_active.is_(True)),
        "created_24h": await _count(db, Alert, Alert.created_at >= day),
        "fired_24h": await _count(db, Notification, Notification.alert_id.is_not(None), Notification.created_at >= day),
    }
    telegram = {
        "linked_24h": await _count(db, AuditLog, AuditLog.event == AuditEvent.telegram_linked, AuditLog.created_at >= day),
        "notifications_failed_24h": await _count(
            db, Notification, Notification.status == NotificationStatus.failed, Notification.created_at >= day
        ),
        "notifications_sent_24h": await _count(
            db, Notification, Notification.status == NotificationStatus.sent, Notification.created_at >= day
        ),
    }
    security = {
        "failed_logins_24h": await _count(db, AuditLog, AuditLog.event == AuditEvent.login_failed,
                                          AuditLog.created_at >= day),
        "signup_cap_hits_24h": await _count(db, AuditLog, AuditLog.event == AuditEvent.signup_cap_reached,
                                            AuditLog.created_at >= day),
    }
    redis_ = await admin_status.redis_info(redis)
    app = admin_status.app_info(now)
    return {
        "generated_at": now.isoformat(),
        "registration_mode": settings.registration_mode,
        "users": users,
        "alerts": alerts,
        "telegram": telegram,
        "security": security,
        "host": admin_status.host(),
        "redis_percent": redis_["percent"],
        "provider_peaks_24h": await provider_peaks(redis),
        # Right now (the limiter's last 60 s), next to the peak: the Finnhub budget at a glance.
        "provider_calls_now": {p["name"]: p["calls_last_minute"] for p in (await admin_status.providers(redis))["items"]},
        "paper": {"mode": settings.PAPER_TRADING_ENABLED, **(await paper.admin_stats(db, now))},
        "provider_limits": {name: getattr(settings, s) for name, s in admin_status.PROVIDER_LIMITS.items()},
        "certificate_days_left": (app["certificate"] or {}).get("days_left"),
        "backup_age_hours": (app["backup"] or {}).get("age_hours"),
        "backup_known": app["backup"] is not None,
        "version": app["version"],
    }


# --- text ------------------------------------------------------------------------------------


def _mb(value: object) -> str:
    return f"{int(value) // 1048576} MB" if isinstance(value, (int, float)) else "?"


def _gb(value: object) -> str:
    return f"{value / 1073741824:.1f} GB" if isinstance(value, (int, float)) else "?"


def _paper_line(p: dict[str, Any] | None) -> str:
    if not p:
        return "\U0001f9ea <b>Paper trading</b> unknown"
    if p.get("mode") == "off" and not p.get("portfolios"):
        return "\U0001f9ea <b>Paper trading</b> off"
    line = (f"\U0001f9ea <b>Paper trading</b> ({html.escape(str(p.get('mode')))}) portfolios {p['portfolios']} · "
            f"orders {p['orders_24h']} · fills {p['fills_24h']} · rejects {p['rejects_24h']} (24 h) · "
            f"pending {p['pending']}")
    if p.get("expired_24h"):
        line += f" · expired {p['expired_24h']}"
    if p.get("resets_24h"):
        line += f" · resets {p['resets_24h']}"
    return line


def render(data: dict[str, Any], title: str = "Stats") -> str:
    u, a, tg, sec, host = data["users"], data["alerts"], data["telegram"], data["security"], data["host"]
    lines = [
        f"\U0001f4ca <b>{html.escape(title)}</b> · {html.escape(str(data['version']))} · sign-up: "
        f"{html.escape(str(data['registration_mode']))}",
        "",
        f"\U0001f465 <b>Users</b> {u['total']} · new {u['new_24h']} (24 h) / {u['new_7d']} (7 d)",
        f"active {u['active_24h']} (24 h) / {u['active_7d']} (7 d) · Telegram {u['telegram_linked']}"
        + (f" · disabled {u['disabled']}" if u["disabled"] else ""),
        f"\U0001f514 <b>Alerts</b> {a['active']} active · created {a['created_24h']} · fired {a['fired_24h']} (24 h)",
        f"✉️ <b>Telegram</b> links {tg['linked_24h']} · sent {tg['notifications_sent_24h']} · "
        f"failed {tg['notifications_failed_24h']} (24 h)",
        _paper_line(data.get("paper")),
        f"\U0001f6e1 <b>Security</b> failed logins {sec['failed_logins_24h']} (24 h)"
        + (f" · sign-up cap hit {sec['signup_cap_hits_24h']}×" if sec["signup_cap_hits_24h"] else ""),
        "",
    ]
    if host.get("mem_total"):
        swap_used = (host.get("swap_total") or 0) - (host.get("swap_free") or 0)
        lines.append(f"\U0001f5a5 memory {_mb(host.get('mem_available'))} free of {_mb(host.get('mem_total'))}"
                     f" · swap used {_mb(swap_used)} of {_mb(host.get('swap_total'))}")
    if host.get("disk_total"):
        lines.append(f"\U0001f4be disk {_gb(host.get('disk_free'))} free of {_gb(host.get('disk_total'))}")
    if data["redis_percent"] is not None:
        lines.append(f"\U0001f9f0 redis {data['redis_percent']}% of maxmemory")
    peaks = " · ".join(
        f"{html.escape(name)} {value}/{data['provider_limits'].get(name, '?')}"
        for name, value in data["provider_peaks_24h"].items()
    )
    lines.append(f"\U0001f4c8 provider calls/min, 24 h peak: {peaks}")
    current = " · ".join(
        f"{html.escape(name)} {value}/{data['provider_limits'].get(name, '?')}"
        for name, value in data.get("provider_calls_now", {}).items()
    )
    if current:
        lines.append(f"\U0001f4c9 provider calls in the last minute: {current}")
    cert = data["certificate_days_left"]
    lines.append(f"\U0001f512 certificate: {cert} days left" if cert is not None else "\U0001f512 certificate: unknown")
    if data["backup_known"]:
        age = data["backup_age_hours"]
        lines.append(f"\U0001f5c4 backup: {age} h ago" if age is not None else "\U0001f5c4 backup: none recorded")
    return "\n".join(lines)


# --- the daily job ---------------------------------------------------------------------------


def report_due(now: datetime, cfg: Any = settings) -> str | None:
    """The local date (YYYY-MM-DD) if `now` is in the report hour in ADMIN_REPORT_TIMEZONE."""
    local = now.astimezone(ZoneInfo(cfg.ADMIN_REPORT_TIMEZONE))
    return local.date().isoformat() if local.hour == cfg.ADMIN_DAILY_REPORT_HOUR else None


async def daily_report(db: AsyncSession, redis: Redis, now: datetime | None = None) -> bool:
    """Queue the report once per local day, during ADMIN_DAILY_REPORT_HOUR. True if queued."""
    from app.services import admin_notify

    if not settings.ADMIN_DAILY_REPORT:
        return False
    now = now or utcnow()
    day = report_due(now)
    if day is None:
        return False
    if not await redis.set(REPORT_SENT_PREFIX + day, "1", nx=True, ex=2 * 86400):
        return False
    data = await collect(db, redis, now)
    await admin_notify.queue(redis, render(data, title=f"Daily report {day}"))
    return True
