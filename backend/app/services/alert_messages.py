"""Alert notification text in the user's language (en, uz, ko, ru).

The alert worker stores the facts on the notification (`Notification.data`, see AlertData)
plus the English text in `message`. The Telegram sender renders `data` in the user's
language at send time; rows without usable `data` (created before this existed) are sent
with their stored `message`, as they are.
"""

import logging
import re
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ValidationError

from app.models.features import AlertCondition

logger = logging.getLogger(__name__)

DEFAULT_LANGUAGE = "en"


class AlertData(BaseModel):
    """What triggered: stored as JSON on the notification (version 1)."""

    v: int = 1
    symbol: str
    condition: AlertCondition
    threshold: Decimal
    price: float
    change_pct: float | None = None

    def to_json(self) -> dict[str, Any]:
        return self.model_dump(mode="json")  # Decimal -> "200.0000" (exact)


# Placeholders: symbol, price, threshold, change (the optional " (+1.2% today)" part), pct.
TEMPLATES: dict[str, dict[str, str]] = {
    "en": {
        "title": "Price alert",
        "price_above": "{symbol} is {price}, above your alert at {threshold}{change}.",
        "price_below": "{symbol} is {price}, below your alert at {threshold}{change}.",
        "pct_change_up": "{symbol} is up {pct} today (at {price}), past your +{threshold} alert.",
        "pct_change_down": "{symbol} is down {pct} today (at {price}), past your -{threshold} alert.",
        "change": " ({change_pct} today)",
        "disclaimer": "Delayed data. Not financial advice.",
    },
    "uz": {
        "title": "Narx ogohlantirishi",
        "price_above": "{symbol} narxi {price}, ogohlantirishingizdagi {threshold} dan yuqori{change}.",
        "price_below": "{symbol} narxi {price}, ogohlantirishingizdagi {threshold} dan past{change}.",
        "pct_change_up": "{symbol} bugun {pct} o‘sdi ({price}), +{threshold} ogohlantirishingizdan oshdi.",
        "pct_change_down": "{symbol} bugun {pct} tushdi ({price}), -{threshold} ogohlantirishingizdan oshdi.",
        "change": " (bugun {change_pct})",
        "disclaimer": "Kechiktirilgan ma’lumot. Moliyaviy maslahat emas.",
    },
    "ko": {
        "title": "가격 알림",
        "price_above": "{symbol} 현재 {price}, 알림 기준 {threshold} 이상입니다{change}.",
        "price_below": "{symbol} 현재 {price}, 알림 기준 {threshold} 이하입니다{change}.",
        "pct_change_up": "{symbol} 오늘 {pct} 상승했습니다(현재 {price}). 알림 기준 +{threshold}을(를) 넘었습니다.",
        "pct_change_down": "{symbol} 오늘 {pct} 하락했습니다(현재 {price}). 알림 기준 -{threshold}을(를) 넘었습니다.",
        "change": " (오늘 {change_pct})",
        "disclaimer": "지연된 데이터입니다. 투자 조언이 아닙니다.",
    },
    "ru": {
        "title": "Ценовое оповещение",
        "price_above": "{symbol} стоит {price}, выше вашего порога {threshold}{change}.",
        "price_below": "{symbol} стоит {price}, ниже вашего порога {threshold}{change}.",
        "pct_change_up": "{symbol} вырос на {pct} за день (сейчас {price}) и превысил ваш порог +{threshold}.",
        "pct_change_down": "{symbol} упал на {pct} за день (сейчас {price}) и превысил ваш порог -{threshold}.",
        "change": " ({change_pct} за день)",
        "disclaimer": "Данные с задержкой. Не является финансовым советом.",
    },
}


def _money(value: Decimal | float) -> str:
    return f"${Decimal(str(value)):,.2f}"


def _lang(language: str | None) -> str:
    return language if language in TEMPLATES else DEFAULT_LANGUAGE


def title(language: str | None) -> str:
    return TEMPLATES[_lang(language)]["title"]


def render_alert(data: AlertData, language: str | None) -> str:
    """The notification text, always ending with the disclaimer."""
    t = TEMPLATES[_lang(language)]
    pct_condition = data.condition in (AlertCondition.pct_change_up, AlertCondition.pct_change_down)
    values = {
        "symbol": data.symbol,
        "price": _money(data.price),
        "threshold": f"{data.threshold:.1f}%" if pct_condition else _money(data.threshold),
        "pct": f"{abs(data.change_pct or 0):.1f}%",
        "change": t["change"].format(change_pct=f"{data.change_pct:+.1f}%") if data.change_pct is not None else "",
    }
    return f"{t[data.condition.value].format(**values)} {t['disclaimer']}"


def notification_text(message: str, data: dict[str, Any] | None, language: str | None) -> str:
    """Render structured alert data in `language`; fall back to the stored text."""
    if not data:
        return message
    try:
        return render_alert(AlertData.model_validate(data), language)
    except (ValidationError, KeyError, ValueError, TypeError):
        logger.warning("notification data could not be rendered; sending the stored text")
        return message


# --- announcements (/broadcast, v1.1.1) -----------------------------------------------------
# data = {"type": "announcement", "v": 1, "text": "..."}: the superadmin's text as written (one
# language), with a translated title and how to turn announcements off.

ANNOUNCEMENT: dict[str, dict[str, str]] = {
    "en": {"title": "Announcement", "footer": "Turn announcements off: /notify_off"},
    "uz": {"title": "E’lon", "footer": "E’lonlarni o‘chirish: /notify_off"},
    "ko": {"title": "공지", "footer": "공지 끄기: /notify_off"},
    "ru": {"title": "Объявление", "footer": "Отключить объявления: /notify_off"},
}


def is_announcement(data: dict[str, Any] | None) -> bool:
    return isinstance(data, dict) and data.get("type") == "announcement"


def announcement_parts(data: dict[str, Any], language: str | None) -> tuple[str, str, str]:
    """(title, text, footer) in `language`."""
    t = ANNOUNCEMENT.get(language or "", ANNOUNCEMENT[DEFAULT_LANGUAGE])
    return t["title"], str(data.get("text", "")), t["footer"]


# --- buttons under a Telegram message -------------------------------------------------------

PAUSE_LABELS = {
    "en": "⏸ Pause this alert",
    "uz": "⏸ Ogohlantirishni to‘xtatish",
    "ko": "⏸ 이 알림 일시정지",
    "ru": "⏸ Приостановить оповещение",
}
_SYMBOL_RE = re.compile(r"[A-Z0-9][A-Z0-9.\-]{0,15}")


def pause_label(language: str | None) -> str:
    return PAUSE_LABELS.get(language or "", PAUSE_LABELS[DEFAULT_LANGUAGE])


def symbols_in(data: dict[str, Any] | None) -> list[str]:
    """The stocks a notification is about: `symbol` (alerts, paper) or `items` (reminders)."""
    if not isinstance(data, dict):
        return []
    items = data.get("items")
    found = [data.get("symbol"), *(i.get("symbol") for i in items if isinstance(i, dict))] if isinstance(items, list) \
        else [data.get("symbol")]
    return list(dict.fromkeys(s for s in found if isinstance(s, str) and _SYMBOL_RE.fullmatch(s)))
