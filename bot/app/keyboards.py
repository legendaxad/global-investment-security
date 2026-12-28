"""Inline keyboards and their callback data (kept under Telegram's 64-byte limit).

Every screen ends with the same navigation row (`nav`), so Home is always one tap away.
Callback data only says what was pressed: the backend checks the user and the values again.
"""

from collections.abc import Iterable, Sequence
from decimal import Decimal

from aiogram.filters.callback_data import CallbackData
from aiogram.types import InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from app.i18n import LANGUAGES, t
from app.models import Alert, BotSettings, Condition, Features, PaperOrder, StockCard, Watchlist


class WatchCb(CallbackData, prefix="wl"):
    action: str  # "price" | "remove"
    symbol: str


class AlertCb(CallbackData, prefix="al"):
    action: str  # "pause" | "delete" (in the list) | "mute" (under an alert message, sent by the worker)
    alert_id: str


class UnlinkCb(CallbackData, prefix="ul"):
    confirm: bool


class PaperCb(CallbackData, prefix="pp"):
    action: str  # "ok" | "no"
    token: str  # the server-side confirmation token (16 characters); the backend checks it


class NavCb(CallbackData, prefix="go"):
    page: str  # home, market, movers, news, watchlist, alerts, calendar, paper, orders, reset, activity, ask, ...


class StockCb(CallbackData, prefix="st"):
    action: str  # "open" (this message) | "new" (a new message) | "news" | "watch" | "unwatch" | "alert" | "buy" | "sell"
    symbol: str


class NewAlertCb(CallbackData, prefix="an"):
    symbol: str
    condition: str  # a key of CONDITIONS
    value: str


class TradeCb(CallbackData, prefix="tr"):
    side: str  # "buy" | "sell"
    symbol: str
    qty: int


class OrderCb(CallbackData, prefix="po"):
    order_id: int


class SettingCb(CallbackData, prefix="se"):
    key: str  # "lang" | "tz" | "ann" | "earn" | "div"
    value: str  # a language code, an index into TIMEZONES, or "1" / "0"


CONDITIONS: dict[str, Condition] = {
    "pa": "price_above", "pb": "price_below", "cu": "pct_change_up", "cd": "pct_change_down",
}
CONDITION_CODES = {condition: code for code, condition in CONDITIONS.items()}
ALERT_PERCENTS = (3, 5, 10)
BUY_SIZES = (1, 5, 10, 25, 50, 100)
TIMEZONES = ("Asia/Seoul", "Asia/Tashkent", "Europe/Moscow", "Europe/London", "America/New_York", "UTC")


# --- building blocks ---------------------------------------------------------------------------

Button = tuple[str, CallbackData]


def grid(buttons: Iterable[Button], columns: int = 2) -> InlineKeyboardBuilder:
    kb = InlineKeyboardBuilder()
    for text, data in buttons:
        kb.button(text=text, callback_data=data)
    kb.adjust(columns)
    return kb


def nav(kb: InlineKeyboardBuilder, lang: str, *extra: Button) -> InlineKeyboardMarkup:
    """Add the last row: this screen's own buttons (Refresh, Back) and Home."""
    row = grid([*extra, (t(lang, "btn_home"), NavCb(page="home"))], columns=3)
    return kb.attach(row).as_markup()


def refresh(lang: str, page: str) -> Button:
    return t(lang, "btn_refresh"), NavCb(page=page)


def home_only(lang: str, *extra: Button) -> InlineKeyboardMarkup:
    return nav(InlineKeyboardBuilder(), lang, *extra)


def symbol_buttons(symbols: Iterable[str]) -> list[Button]:
    return [(f"📈 {symbol}", StockCb(action="new", symbol=symbol)) for symbol in dict.fromkeys(symbols)]


# --- home and onboarding -----------------------------------------------------------------------


def public_url(site_url: str | None, path: str = "") -> str | None:
    """A link Telegram accepts in a button: https only (it refuses localhost and plain http)."""
    return f"{site_url.rstrip('/')}{path}" if site_url and site_url.startswith("https://") else None


def home_keyboard(features: Features, lang: str) -> InlineKeyboardMarkup:
    pages = ["market", "movers", "watchlist", "alerts", "news", "calendar"]
    if features.paper_trading:
        pages.append("paper")
    if features.assistant:
        pages.append("ask")
    pages += ["activity", "settings", "help", "about"]
    return grid((t(lang, f"nav_{page}"), NavCb(page=page)) for page in pages).as_markup()


def onboarding_keyboard(site_url: str | None, lang: str) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    if url := public_url(site_url, "/settings"):
        kb.button(text=t(lang, "btn_link_account"), url=url)
    if url := public_url(site_url, "/register"):
        kb.button(text=t(lang, "btn_register"), url=url)
    kb.adjust(1)
    return kb.attach(grid([(t(lang, "nav_help"), NavCb(page="help")), (t(lang, "nav_about"), NavCb(page="about"))])).as_markup()


def link_keyboard(site_url: str | None, lang: str) -> InlineKeyboardMarkup | None:
    """Under "your account isn't linked": the button to the page with the code."""
    url = public_url(site_url, "/settings")
    if url is None:
        return None
    kb = InlineKeyboardBuilder()
    kb.button(text=t(lang, "btn_link_account"), url=url)
    return kb.as_markup()


# --- stocks ------------------------------------------------------------------------------------


def stock_keyboard(card: StockCard, lang: str, site_url: str | None = None) -> InlineKeyboardMarkup:
    symbol = card.quote.symbol

    def button(key: str, action: str) -> Button:
        return t(lang, key), StockCb(action=action, symbol=symbol)

    buttons = [
        button("btn_unwatch", "unwatch") if card.in_watchlist else button("btn_watch", "watch"),
        button("btn_set_alert", "alert"),
        button("btn_news", "news"),
        button("btn_refresh", "open"),
    ]
    if card.features.paper_trading:
        buttons.append(button("btn_paper_buy", "buy"))
        if card.held_qty:
            buttons.append(button("btn_paper_sell", "sell"))
    kb = grid(buttons)
    if url := public_url(site_url, f"/stocks/{symbol}"):
        site = InlineKeyboardBuilder()
        site.button(text=t(lang, "btn_open_site"), url=url)
        kb.attach(site)
    return nav(kb, lang)


def back_to_stock(symbol: str, lang: str) -> Button:
    return t(lang, "btn_back"), StockCb(action="open", symbol=symbol)


def nice_level(value: float) -> Decimal:
    """Round a price level to something people would type: 363.16 -> 363, 24.31 -> 24.5, 3.127 -> 3.13."""
    amount = Decimal(str(value))
    step = Decimal("1") if amount >= 100 else Decimal("0.5") if amount >= 20 else Decimal("0.01") if amount >= 1 else Decimal("0.0001")
    return (amount / step).to_integral_value() * step


def alert_keyboard(symbol: str, price: float, lang: str) -> InlineKeyboardMarkup:
    """Today's move in % and round price levels around the current price."""
    def button(code: str, label: str, value: object) -> Button:
        return label, NewAlertCb(symbol=symbol, condition=code, value=f"{value}")

    current = Decimal(str(price))
    up = dict.fromkeys(level for pct in ALERT_PERCENTS if (level := nice_level(price * (1 + pct / 100))) > current)
    down = dict.fromkeys(level for pct in ALERT_PERCENTS if 0 < (level := nice_level(price * (1 - pct / 100))) < current)
    kb = InlineKeyboardBuilder()
    for row in (
        [button("cu", f"▲ +{p}%", p) for p in ALERT_PERCENTS],
        [button("cd", f"▼ -{p}%", p) for p in ALERT_PERCENTS],
        [button("pa", f"≥ ${level:,f}", level) for level in up],
        [button("pb", f"≤ ${level:,f}", level) for level in down],
    ):
        kb.attach(grid(row, columns=3))
    return nav(kb, lang, back_to_stock(symbol, lang))


def alert_created_keyboard(alert: Alert, lang: str) -> InlineKeyboardMarkup:
    kb = grid([(f"📈 {alert.symbol}", StockCb(action="open", symbol=alert.symbol)),
               (t(lang, "nav_alerts"), NavCb(page="alerts"))])
    return nav(kb, lang)


def size_keyboard(side: str, symbol: str, sizes: Sequence[int], lang: str) -> InlineKeyboardMarkup:
    kb = grid(((f"{qty:,}", TradeCb(side=side, symbol=symbol, qty=qty)) for qty in sizes), columns=3)
    return nav(kb, lang, back_to_stock(symbol, lang))


def sell_sizes(held: int) -> list[int]:
    """1, a quarter, half and everything (without repeats); nothing when nothing is held."""
    return sorted({q for q in (1, held // 4, held // 2, held) if 0 < q <= held})


# --- paper trading -----------------------------------------------------------------------------


def portfolio_keyboard(symbols: Sequence[str], lang: str) -> InlineKeyboardMarkup:
    kb = grid(symbol_buttons(symbols[:9]), columns=3)
    kb.attach(grid([(t(lang, "btn_orders"), NavCb(page="orders")), (t(lang, "btn_reset"), NavCb(page="reset"))]))
    return nav(kb, lang, refresh(lang, "paper"))


def orders_keyboard(orders: list[PaperOrder], lang: str) -> InlineKeyboardMarkup:
    kb = grid(((t(lang, "btn_cancel_order", id=o.id), OrderCb(order_id=o.id)) for o in orders if o.status == "pending"))
    return nav(kb, lang, (t(lang, "btn_portfolio"), NavCb(page="paper")))


# --- settings ----------------------------------------------------------------------------------


def settings_keyboard(s: BotSettings, lang: str) -> InlineKeyboardMarkup:
    def toggle(key: str, label: str, on: bool) -> Button:
        return f"{'🟢' if on else '⚪'} {t(lang, label)}", SettingCb(key=key, value="0" if on else "1")

    kb = grid([(t(lang, "btn_language"), NavCb(page="lang")), (t(lang, "btn_timezone"), NavCb(page="tz"))])
    kb.attach(grid([
        toggle("earn", "set_earnings", s.earnings_reminders),
        toggle("div", "set_dividends", s.dividend_reminders),
        toggle("ann", "set_announcements", s.announcements),
    ], columns=1))
    kb.attach(grid([(t(lang, "btn_forgot"), NavCb(page="forgot")), (t(lang, "btn_unlink"), NavCb(page="unlink"))]))
    return nav(kb, lang)


def language_keyboard(lang: str) -> InlineKeyboardMarkup:
    kb = grid((("● " if code == lang else "") + t(code, "lang_name"), SettingCb(key="lang", value=code)) for code in LANGUAGES)
    return nav(kb, lang, (t(lang, "btn_back"), NavCb(page="settings")))


def timezone_keyboard(current: str, lang: str) -> InlineKeyboardMarkup:
    kb = grid((("● " if zone == current else "") + zone.split("/")[-1].replace("_", " "), SettingCb(key="tz", value=str(i)))
              for i, zone in enumerate(TIMEZONES))
    return nav(kb, lang, (t(lang, "btn_back"), NavCb(page="settings")))


# --- confirmations and lists -------------------------------------------------------------------


def paper_confirm_keyboard(token: str, lang: str) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text=t(lang, "btn_paper_confirm"), callback_data=PaperCb(action="ok", token=token))
    kb.button(text=t(lang, "btn_cancel"), callback_data=PaperCb(action="no", token=token))
    return kb.as_markup()


MAX_REMOVE_ROWS = 20  # Telegram allows 100 buttons; a full watchlist has 50 stocks


def watchlist_keyboard(watchlist: Watchlist, lang: str) -> InlineKeyboardMarkup:
    """Open and Remove per stock; a long list only gets Open (its card can remove it)."""
    symbols = [item.symbol for item in watchlist.items]
    if len(symbols) > MAX_REMOVE_ROWS:
        kb = grid(symbol_buttons(symbols), columns=3)
    else:
        kb = grid(button for symbol in symbols for button in (
            (t(lang, "btn_price", symbol=symbol), StockCb(action="new", symbol=symbol)),
            (t(lang, "btn_remove"), WatchCb(action="remove", symbol=symbol)),
        ))
    return nav(kb, lang, refresh(lang, "watchlist"))


def alerts_keyboard(alerts: list[Alert], lang: str) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    for n, alert in enumerate(alerts, start=1):
        kb.button(text=t(lang, "btn_pause", n=n), callback_data=AlertCb(action="pause", alert_id=alert.id))
        kb.button(text=t(lang, "btn_delete", n=n), callback_data=AlertCb(action="delete", alert_id=alert.id))
    kb.adjust(2)
    return nav(kb, lang, refresh(lang, "alerts"))


def unlink_keyboard(lang: str) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text=t(lang, "btn_unlink_yes"), callback_data=UnlinkCb(confirm=True))
    kb.button(text=t(lang, "btn_cancel"), callback_data=UnlinkCb(confirm=False))
    return kb.as_markup()
