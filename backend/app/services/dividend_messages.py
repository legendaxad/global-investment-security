"""Ex-dividend reminder text in en, uz, ko, ru.

Stored on Notification.data as {"type": "dividend", "v": 1, "date": "2027-01-08",
"items": [{"symbol": "AAPL", "amount": 0.27, "currency": "USD", "pay_date": "2027-01-11"}]}
and rendered in the user's language at send time.
"""

from datetime import date
from typing import Any

DEFAULT_LANGUAGE = "en"

TEMPLATES: dict[str, dict[str, str]] = {
    "en": {
        "title": "Ex-dividend tomorrow",
        "intro": "These stocks go ex-dividend on {date}. Only shares held before that day receive the payout:",
        "line": "{amount} per share, paid {pay_date}",
        "no_pay_date": "{amount} per share, pay date not announced",
        "footer": "Turn these off in Settings. Not financial advice.",
    },
    "uz": {
        "title": "Ertaga ex-dividend sanasi",
        "intro": "Bu aksiyalarning ex-dividend sanasi {date}. Dividendni faqat shu kundan oldin olingan aksiyalar oladi:",
        "line": "har bir aksiyaga {amount}, to‘lov {pay_date}",
        "no_pay_date": "har bir aksiyaga {amount}, to‘lov sanasi e’lon qilinmagan",
        "footer": "Buni Sozlamalarda o‘chirishingiz mumkin. Moliyaviy maslahat emas.",
    },
    "ko": {
        "title": "내일 배당락일",
        "intro": "다음 종목의 배당락일은 {date}입니다. 그 전날까지 보유한 주식만 배당을 받습니다:",
        "line": "주당 {amount}, 지급일 {pay_date}",
        "no_pay_date": "주당 {amount}, 지급일 미정",
        "footer": "설정에서 끌 수 있습니다. 투자 조언이 아닙니다.",
    },
    "ru": {
        "title": "Завтра экс-дивидендная дата",
        "intro": "Эти акции торгуются без дивиденда с {date}. Выплату получат только акции, купленные до этого дня:",
        "line": "{amount} на акцию, выплата {pay_date}",
        "no_pay_date": "{amount} на акцию, дата выплаты не объявлена",
        "footer": "Отключить можно в настройках. Не является финансовым советом.",
    },
}


def is_dividend(data: dict[str, Any] | None) -> bool:
    return isinstance(data, dict) and data.get("type") == "dividend"


def _lang(language: str | None) -> str:
    return language if language in TEMPLATES else DEFAULT_LANGUAGE


def dividend_title(language: str | None) -> str:
    return TEMPLATES[_lang(language)]["title"]


def _day(value: Any) -> str | None:
    try:
        return date.fromisoformat(str(value)).isoformat()
    except ValueError:
        return None


def _amount(value: Any, currency: Any) -> str:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return "?"
    code = str(currency)[:3].upper() if currency else "USD"
    # Payouts below a cent per share exist (some ETFs): keep up to 4 decimals, at least 2.
    text = f"{value:.4f}".rstrip("0")
    if len(text.split(".")[1]) < 2:
        text = f"{value:.2f}"
    return f"${text}" if code == "USD" else f"{text} {code}"


def render_dividend(data: dict[str, Any], language: str | None) -> str:
    """Plain text (the sender escapes it): an intro line, one line per stock, a footer."""
    t = TEMPLATES[_lang(language)]
    lines = [t["intro"].format(date=_day(data.get("date")) or "?")]
    for item in data.get("items") or []:
        if not isinstance(item, dict):
            continue
        amount = _amount(item.get("amount"), item.get("currency"))
        pay = _day(item.get("pay_date"))
        detail = t["line"].format(amount=amount, pay_date=pay) if pay else t["no_pay_date"].format(amount=amount)
        lines.append(f"• {str(item.get('symbol', '?'))[:16]}: {detail}")
    lines.append("")
    lines.append(t["footer"])
    return "\n".join(lines)
