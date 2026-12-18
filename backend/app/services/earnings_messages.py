"""Earnings reminder text in en, uz, ko, ru.

Stored on Notification.data as {"type": "earnings", "v": 1, "date": "2027-01-28",
"items": [{"symbol": "AAPL", "hour": "amc"}]} and rendered in the user's language at send time.
"""

from datetime import date
from typing import Any

DEFAULT_LANGUAGE = "en"

TEMPLATES: dict[str, dict[str, str]] = {
    "en": {
        "title": "Earnings tomorrow",
        "intro": "Stocks on your watchlist report earnings on {date}:",
        "bmo": "before the open",
        "amc": "after the close",
        "dmh": "during market hours",
        "unknown": "time not announced",
        "footer": "Turn these off in Settings. Not financial advice.",
    },
    "uz": {
        "title": "Ertaga hisobot",
        "intro": "Kuzatuv ro‘yxatingizdagi aksiyalar {date} kuni moliyaviy hisobot e’lon qiladi:",
        "bmo": "savdo ochilishidan oldin",
        "amc": "savdo yopilgandan keyin",
        "dmh": "savdo vaqtida",
        "unknown": "vaqti e’lon qilinmagan",
        "footer": "Buni Sozlamalarda o‘chirishingiz mumkin. Moliyaviy maslahat emas.",
    },
    "ko": {
        "title": "내일 실적 발표",
        "intro": "관심 목록의 종목이 {date}에 실적을 발표합니다:",
        "bmo": "장 시작 전",
        "amc": "장 마감 후",
        "dmh": "장중",
        "unknown": "시간 미정",
        "footer": "설정에서 끌 수 있습니다. 투자 조언이 아닙니다.",
    },
    "ru": {
        "title": "Отчётность завтра",
        "intro": "Компании из вашего списка отчитываются {date}:",
        "bmo": "до открытия",
        "amc": "после закрытия",
        "dmh": "во время торгов",
        "unknown": "время не объявлено",
        "footer": "Отключить можно в настройках. Не является финансовым советом.",
    },
}


def is_earnings(data: dict[str, Any] | None) -> bool:
    return isinstance(data, dict) and data.get("type") == "earnings"


def _lang(language: str | None) -> str:
    return language if language in TEMPLATES else DEFAULT_LANGUAGE


def earnings_title(language: str | None) -> str:
    return TEMPLATES[_lang(language)]["title"]


def render_earnings(data: dict[str, Any], language: str | None) -> str:
    """Plain text (the sender escapes it): an intro line, one line per stock, a footer."""
    t = TEMPLATES[_lang(language)]
    try:
        day = date.fromisoformat(str(data.get("date"))).isoformat()
    except ValueError:
        day = "?"
    lines = [t["intro"].format(date=day)]
    for item in data.get("items") or []:
        if not isinstance(item, dict):
            continue
        hour = item.get("hour")
        when = t[hour] if hour in ("bmo", "amc", "dmh") else t["unknown"]
        lines.append(f"• {str(item.get('symbol', '?'))[:16]}: {when}")
    lines.append("")
    lines.append(t["footer"])
    return "\n".join(lines)
