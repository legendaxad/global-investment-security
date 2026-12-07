"""Pure functions that build message text (Telegram HTML). Every dynamic value is escaped."""

import re
from datetime import UTC, datetime
from decimal import Decimal
from html import escape, unescape
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.i18n import t
from app.models import Alert, Condition, Overview, Quote, Watchlist

DASH = "—"
_TAG_RE = re.compile(r"<[^>]+>")


# --- numbers --------------------------------------------------------------------------------


def fmt_money(value: float | Decimal | None) -> str:
    """$345.87, $1,234.50, $0.5432 (4 decimals under $1)."""
    if value is None:
        return DASH
    number = Decimal(str(value))
    decimals = 2 if abs(number) >= 1 or number == 0 else 4
    sign = "-" if number < 0 else ""
    return f"{sign}${abs(number):,.{decimals}f}"


def fmt_change(value: float | None) -> str:
    """+1.25 / -0.98 / 0.00"""
    if value is None:
        return DASH
    return f"{value:+,.2f}" if value else "0.00"


def fmt_pct(value: float | None) -> str:
    """+1.25% / -0.28% / 0.00%"""
    if value is None:
        return DASH
    return f"{value:+.2f}%" if value else "0.00%"


def fmt_compact(value: float | None) -> str:
    """5.03T, 1.50B, 350.00M, 12.30K, 999."""
    if value is None:
        return DASH
    for size, suffix in ((1e12, "T"), (1e9, "B"), (1e6, "M"), (1e3, "K")):
        if abs(value) >= size:
            return f"{value / size:.2f}{suffix}"
    return f"{value:,.0f}"


def fmt_threshold(condition: Condition, value: float | Decimal) -> str:
    """$200.00 for price conditions, 5% / 2.5% for percentage ones."""
    if condition in ("price_above", "price_below"):
        return fmt_money(value)
    number = Decimal(str(value)).normalize()
    return f"{number:f}%"


def fmt_time(value: datetime | None, tz_name: str | None) -> str:
    """'2026-12-05 06:00 KST' in the user's timezone (UTC if unknown)."""
    if value is None:
        return DASH
    try:
        tz = ZoneInfo(tz_name or "UTC")
    except (ZoneInfoNotFoundError, ValueError):
        tz = ZoneInfo("UTC")
    aware = value if value.tzinfo else value.replace(tzinfo=UTC)
    return aware.astimezone(tz).strftime("%Y-%m-%d %H:%M %Z")


def _arrow(change: float | None) -> str:
    if not change:
        return "▪"
    return "▲" if change > 0 else "▼"


# --- messages -------------------------------------------------------------------------------


def price_message(quote: Quote, lang: str, tz: str) -> str:
    lines = [
        f"<b>{escape(quote.symbol)}</b> · <b>{fmt_money(quote.price)}</b>",
        f"{_arrow(quote.change)} {fmt_change(quote.change)} ({fmt_pct(quote.change_pct)})",
        f"{t(lang, 'day_range')}: {fmt_money(quote.low)} – {fmt_money(quote.high)}",
    ]
    if quote.prev_close is not None:
        lines.append(f"{t(lang, 'prev_close')}: {fmt_money(quote.prev_close)}")
    lines.append(f"⏱ {t(lang, 'delayed')} · {t(lang, 'as_of', time=fmt_time(quote.ts or quote.as_of, tz))}")
    if quote.stale:
        lines.append(t(lang, "stale_note"))
    lines.append(f"\n<i>{t(lang, 'disclaimer')}</i>")
    return "\n".join(lines)


def _quote_line(symbol: str, quote: Quote | None, lang: str) -> str:
    if quote is None:
        return f"<b>{escape(symbol)}</b> · {t(lang, 'no_price')}"
    return (
        f"<b>{escape(symbol)}</b> · {fmt_money(quote.price)} "
        f"{_arrow(quote.change_pct)} {fmt_pct(quote.change_pct)}"
    )


def market_message(overview: Overview, lang: str, tz: str) -> str:
    lines = [t(lang, "market_title")]
    for item in overview.items:
        lines.append(f"{_quote_line(item.symbol, item.quote, lang)}  <i>{escape(item.label)}</i>")
    lines.append(f"⏱ {t(lang, 'delayed')} · {t(lang, 'as_of', time=fmt_time(overview.as_of, tz))}")
    if overview.stale:
        lines.append(t(lang, "stale_note"))
    lines.append(f"\n<i>{t(lang, 'disclaimer')}</i>")
    return "\n".join(lines)


def watchlist_message(watchlist: Watchlist, lang: str) -> str:
    title = t(lang, "watchlist_title", name=escape(watchlist.name), count=len(watchlist.items))
    if not watchlist.items:
        return f"{title}\n\n{t(lang, 'watchlist_empty')}"
    lines = [title, ""]
    lines += [_quote_line(item.symbol, item.quote, lang) for item in watchlist.items]
    lines.append(f"\n<i>{t(lang, 'disclaimer')}</i>")
    return "\n".join(lines)


def condition_text(lang: str, symbol: str, condition: Condition, threshold: float | Decimal) -> str:
    return t(lang, f"cond_{condition}", symbol=escape(symbol), value=fmt_threshold(condition, threshold))


def alert_created_message(alert: Alert, lang: str) -> str:
    return t(
        lang,
        "alert_created",
        condition=condition_text(lang, alert.symbol, alert.condition, alert.threshold),
        price=fmt_money(alert.current_price),
    )


def alerts_message(alerts: list[Alert], lang: str) -> str:
    if not alerts:
        return t(lang, "alerts_empty")
    lines = [t(lang, "alerts_title", count=len(alerts)), ""]
    for n, alert in enumerate(alerts, start=1):
        condition = condition_text(lang, alert.symbol, alert.condition, alert.threshold)
        lines.append(t(lang, "alert_line", n=n, condition=condition, price=fmt_money(alert.current_price)))
    return "\n".join(lines)


def added_message(symbol: str, name: str, lang: str) -> str:
    return t(lang, "added", symbol=escape(symbol), name=escape(name))


def removed_message(symbol: str, lang: str) -> str:
    return t(lang, "removed", symbol=escape(symbol))


def linked_message(display_name: str, lang: str) -> str:
    return t(lang, "linked", name=escape(display_name))


def plain(html_text: str) -> str:
    """HTML message -> plain text (for callback answers, which don't support HTML)."""
    return unescape(_TAG_RE.sub("", html_text))[:200]
