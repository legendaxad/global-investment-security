"""Pure functions that build message text (Telegram HTML). Every dynamic value is escaped."""

import re
from datetime import UTC, datetime
from decimal import Decimal
from html import escape, unescape
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.i18n import t
from app.models import (
    Activity,
    Alert,
    BotSettings,
    CalendarView,
    Condition,
    Home,
    MarketHours,
    Mover,
    Movers,
    NewsItem,
    Overview,
    PaperEstimate,
    PaperOrder,
    PaperPortfolio,
    Quote,
    StockCard,
    SymbolMatch,
    Watchlist,
)
from app.ui import header, range_bar, spark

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
    lines = [header(t(lang, "market_title")), ""]
    for item in overview.items:
        lines.append(f"{_quote_line(item.symbol, item.quote, lang)}  <i>{escape(item.label)}</i>")
    lines.append(f"⏱ {t(lang, 'delayed')} · {t(lang, 'as_of', time=fmt_time(overview.as_of, tz))}")
    if overview.stale:
        lines.append(t(lang, "stale_note"))
    lines.append(f"\n<i>{t(lang, 'disclaimer')}</i>")
    return "\n".join(lines)


def watchlist_message(watchlist: Watchlist, lang: str) -> str:
    title = header(t(lang, "watchlist_title", name=escape(watchlist.name), count=len(watchlist.items)))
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
        return f"{header(t(lang, 'nav_alerts'))}\n\n{t(lang, 'alerts_empty')}"
    lines = [header(t(lang, "alerts_title", count=len(alerts))), ""]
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


# --- screens --------------------------------------------------------------------------------


def market_hours(market: MarketHours, lang: str, tz: str) -> str:
    if market.is_open:
        return t(lang, "paper_market_open", time=fmt_time(market.closes_at, tz))
    return t(lang, "paper_market_closed", time=fmt_time(market.next_open, tz))


def _footer(lang: str, as_of: datetime | None, tz: str, stale: bool) -> list[str]:
    lines = ["", f"⏱ {t(lang, 'delayed')} · {t(lang, 'as_of', time=fmt_time(as_of, tz))}"]
    if stale:
        lines.append(t(lang, "stale_note"))
    return [*lines, f"<i>{t(lang, 'disclaimer')}</i>"]


def home_message(home: Home, lang: str, tz: str) -> str:
    lines = [header(t(lang, "tagline")), "", t(lang, "home_hello", name=escape(home.display_name)), "",
             market_hours(home.market, lang, tz)]
    lines += [_quote_line(item.symbol, item.quote, lang) for item in home.overview]
    if not home.overview:
        lines.append(t(lang, "home_no_market"))
    lines += ["", t(lang, "home_counts", watching=home.watchlist_count, alerts=home.active_alerts), "",
              t(lang, "home_hint")]
    if home.overview:
        lines += _footer(lang, home.as_of, tz, home.stale)
    return "\n".join(lines)


def _exchange(name: str | None) -> str | None:
    """'NASDAQ NMS - GLOBAL MARKET' -> 'NASDAQ', 'NEW YORK STOCK EXCHANGE, INC.' -> 'NYSE'."""
    if not name:
        return None
    upper = name.upper()
    if upper.startswith("NEW YORK STOCK EXCHANGE"):
        return "NYSE"
    return "NASDAQ" if upper.startswith("NASDAQ") else name


def stock_message(card: StockCard, lang: str, tz: str) -> str:
    q = card.quote
    lines = [header(f"<b>{escape(q.symbol)}</b>"), "", f"<b>{escape(card.name)}</b>"]
    about = [escape(x) for x in (_exchange(card.exchange), card.industry) if x]
    if about:
        lines.append(f"<i>{' · '.join(about)}</i>")
    lines += ["", f"<b>{fmt_money(q.price)}</b>  {_arrow(q.change)} {fmt_change(q.change)} ({fmt_pct(q.change_pct)})"]
    if chart := spark(card.closes):
        move = (card.closes[-1] / card.closes[0] - 1) * 100 if card.closes[0] else None
        lines.append(f"<code>{chart}</code>  {t(lang, 'card_sessions', n=len(card.closes), pct=fmt_pct(move))}")
    lines.append("")
    for label, low, high in (("day_range", q.low, q.high), ("card_52w", card.week52_low, card.week52_high)):
        if bar := range_bar(low, high, q.price):
            lines.append(f"{t(lang, label)}\n<code>{fmt_money(low)} {bar} {fmt_money(high)}</code>")
    facts = []
    if card.market_cap:
        facts.append(f"{t(lang, 'card_cap')} {fmt_compact(card.market_cap)}")
    if card.pe:
        facts.append(f"P/E {card.pe:.1f}")
    if card.dividend_yield:
        facts.append(f"{t(lang, 'card_yield')} {card.dividend_yield:.2f}%")
    if facts:
        lines += ["", " · ".join(facts)]
    mine = []
    if card.in_watchlist:
        mine.append(t(lang, "card_watching"))
    if card.active_alerts:
        mine.append(t(lang, "card_alerts", count=card.active_alerts))
    if card.held_qty and card.features.paper_trading:
        mine.append(t(lang, "card_held", qty=f"{card.held_qty:,}"))
    if mine:
        lines += ["", " · ".join(mine)]
    return "\n".join(lines + _footer(lang, q.ts or q.as_of, tz, q.stale))


def search_message(query: str, results: list[SymbolMatch], lang: str) -> str:
    title = header(t(lang, "search_title"))
    if not results:
        return f"{title}\n\n{t(lang, 'search_none', query=escape(query))}"
    lines = [title, "", t(lang, "search_pick", query=escape(query)), ""]
    return "\n".join(lines + [f"<b>{escape(r.symbol)}</b> · {escape(r.name)}" for r in results])


def movers_message(movers: Movers, lang: str, tz: str) -> str:
    def block(title: str, items: list[Mover]) -> list[str]:
        rows = [f"<b>{escape(m.symbol)}</b> · {fmt_money(m.price)} {_arrow(m.change_pct)} {fmt_pct(m.change_pct)}" for m in items]
        return ["", f"<b>{t(lang, title)}</b>", *(rows or [t(lang, "movers_none")])]

    lines = [header(t(lang, "nav_movers")), "", f"<i>{t(lang, 'movers_note', count=movers.universe)}</i>"]
    lines += block("movers_up", movers.gainers) + block("movers_down", movers.losers)
    return "\n".join(lines + _footer(lang, movers.as_of, tz, movers.stale))


NEWS_ITEMS = 6


def news_message(items: list[NewsItem], symbol: str | None, lang: str, tz: str) -> str:
    title = header(t(lang, "nav_news") + (f" · {escape(symbol)}" if symbol else ""))
    if not items:
        return f"{title}\n\n{t(lang, 'news_none')}"
    lines = [title]
    for item in items[:NEWS_ITEMS]:
        headline = item.headline if len(item.headline) <= 160 else item.headline[:157] + "…"
        lines += ["", f'<a href="{escape(item.url)}">{escape(headline)}</a>',
                  f"<i>{escape(item.source or '')}{' · ' if item.source else ''}{fmt_time(item.published_at, tz)}</i>"]
    return "\n".join(lines)


def calendar_message(view: CalendarView, lang: str) -> str:
    lines = [header(t(lang, "nav_calendar")), ""]
    if not view.items:
        lines.append(t(lang, "calendar_empty"))
    day = None
    for item in view.items:
        if item.date != day:
            day = item.date
            lines += ([""] if lines[-1] else []) + [f"<b>{day.isoformat()}</b>"]
        detail = t(lang, f"cal_{item.kind}")
        if item.kind == "earnings":
            if item.hour in ("bmo", "amc", "dmh"):
                detail += f", {t(lang, f'cal_{item.hour}')}"
        elif item.amount is not None:
            amount = f"{item.amount:.4f}".rstrip("0").rstrip(".")
            detail += f" · {'$' if item.currency in (None, 'USD') else escape(item.currency) + ' '}{amount}"
        lines.append(f"<b>{escape(item.symbol)}</b> · {detail}")
    if view.more:
        lines += ["", t(lang, "calendar_more", count=view.more)]
    if view.incomplete:
        lines += ["", t(lang, "calendar_incomplete")]
    return "\n".join(lines)


def activity_message(activity: Activity, lang: str, tz: str) -> str:
    lines = [header(t(lang, "nav_activity")), "",
             t(lang, "activity_alerts", active=activity.alerts_active, paused=activity.alerts_paused),
             t(lang, "activity_messages", count=activity.messages_total)]
    if activity.features.paper_trading:
        lines.append(t(lang, "activity_orders", filled=activity.orders_filled, pending=activity.orders_pending))
    lines += ["", f"<b>{t(lang, 'activity_latest')}</b>"]
    if not activity.items:
        lines.append(t(lang, "activity_none"))
    for item in activity.items:
        text = item.text if len(item.text) <= 200 else item.text[:197] + "…"
        status = "" if item.status == "sent" else f" · {t(lang, f'activity_{item.status}')}"
        lines += ["", f"{escape(item.icon)} <b>{escape(item.title)}</b> · <i>{fmt_time(item.created_at, tz)}{status}</i>",
                  escape(text, quote=False)]
    return "\n".join(lines)


def settings_message(s: BotSettings, lang: str) -> str:
    return "\n".join([
        header(t(lang, "nav_settings")), "",
        t(lang, "settings_account", name=escape(s.display_name)),
        t(lang, "settings_language", language=t(lang, "lang_name")),
        t(lang, "settings_timezone", timezone=escape(s.timezone)), "",
        t(lang, "settings_hint"),
    ])


# --- paper trading (virtual money only) ------------------------------------------------------


def fmt_signed_money(value: float | None) -> str:
    """+$12.50 / -$3.00"""
    if value is None:
        return DASH
    return ("+" if value >= 0 else "") + fmt_money(value)


def paper_portfolio_message(p: PaperPortfolio, lang: str, tz: str) -> str:
    lines = [
        t(lang, "paper_banner"),
        "",
        t(lang, "paper_summary", equity=fmt_money(p.equity), cash=fmt_money(p.cash),
          available=fmt_money(p.available_cash), pnl=fmt_signed_money(p.total_pnl), pct=fmt_pct(p.total_pnl_pct)),
    ]
    if p.positions:
        lines += ["", t(lang, "paper_positions")]
        for pos in p.positions:
            lines.append(t(lang, "paper_position", symbol=escape(pos.symbol), qty=pos.qty, avg=fmt_money(pos.avg_cost),
                           price=fmt_money(pos.price), pnl=fmt_signed_money(pos.unrealized_pnl),
                           pct=fmt_pct(pos.unrealized_pnl_pct)))
    else:
        lines += ["", t(lang, "paper_no_positions")]
    if p.pending_orders:
        lines += ["", t(lang, "paper_pending_count", count=len(p.pending_orders))]
    lines += ["", market_hours(p.market, lang, tz), t(lang, "paper_help_short")]
    return "\n".join(lines)


def paper_estimate_message(e: PaperEstimate, lang: str, tz: str) -> str:
    key = "paper_confirm_buy" if e.side == "buy" else "paper_confirm_sell"
    lines = [
        t(lang, "paper_banner"),
        "",
        t(lang, key, qty=e.qty, symbol=escape(e.symbol), name=escape(e.name)),
        t(lang, "paper_est_quote", quote=fmt_money(e.quote_price), price=fmt_money(e.price)),
        t(lang, "paper_est_total", amount=fmt_money(e.amount), fee=fmt_money(e.fee), total=fmt_money(e.total)),
    ]
    if e.side == "buy":
        lines.append(t(lang, "paper_est_reserve", reserve=fmt_money(e.reserve)))
    if e.quote_stale:
        lines.append(t(lang, "stale_note"))
    lines.append(t(lang, "paper_fill_rule", time=fmt_time(e.fill_after, tz)))
    return "\n".join(lines)


def paper_order_line(o: PaperOrder, lang: str, tz: str) -> str:
    side = t(lang, f"paper_side_{o.side}")
    status = t(lang, f"paper_status_{o.status}")
    text = f"#{o.id} {side} {o.qty} <b>{escape(o.symbol)}</b> · {status}"
    if o.status == "pending":
        text += " · " + t(lang, "paper_fills_after", time=fmt_time(o.fill_after, tz))
    elif o.status == "filled" and o.fill_price is not None:
        text += f" · {fmt_money(o.fill_price)}"
        if o.realized_pnl is not None:
            text += f" ({fmt_signed_money(o.realized_pnl)})"
    return text


def paper_orders_message(orders: list[PaperOrder], lang: str, tz: str) -> str:
    if not orders:
        return t(lang, "paper_banner") + "\n\n" + t(lang, "paper_no_orders")
    lines = [t(lang, "paper_banner"), "", t(lang, "paper_orders_title")]
    lines += [paper_order_line(o, lang, tz) for o in orders]
    if any(o.status == "pending" for o in orders):
        lines += ["", t(lang, "paper_cancel_hint")]
    return "\n".join(lines)


def plain(html_text: str) -> str:
    """HTML message -> plain text (for callback answers, which don't support HTML)."""
    return unescape(_TAG_RE.sub("", html_text))[:200]
