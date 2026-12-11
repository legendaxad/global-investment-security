"""Inline keyboards and their callback data (kept under Telegram's 64-byte limit)."""

from aiogram.filters.callback_data import CallbackData
from aiogram.types import InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from app.i18n import t
from app.models import Alert, Watchlist


class WatchCb(CallbackData, prefix="wl"):
    action: str  # "price" | "remove"
    symbol: str


class AlertCb(CallbackData, prefix="al"):
    action: str  # "pause" | "delete"
    alert_id: str


class UnlinkCb(CallbackData, prefix="ul"):
    confirm: bool


class PaperCb(CallbackData, prefix="pp"):
    action: str  # "ok" | "no"
    token: str  # the server-side confirmation token (16 characters); the backend checks it


def paper_confirm_keyboard(token: str, lang: str) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text=t(lang, "btn_paper_confirm"), callback_data=PaperCb(action="ok", token=token))
    kb.button(text=t(lang, "btn_cancel"), callback_data=PaperCb(action="no", token=token))
    return kb.as_markup()


def watchlist_keyboard(watchlist: Watchlist, lang: str) -> InlineKeyboardMarkup | None:
    if not watchlist.items:
        return None
    kb = InlineKeyboardBuilder()
    for item in watchlist.items:
        kb.button(text=t(lang, "btn_price", symbol=item.symbol), callback_data=WatchCb(action="price", symbol=item.symbol))
        kb.button(text=t(lang, "btn_remove"), callback_data=WatchCb(action="remove", symbol=item.symbol))
    kb.adjust(2)
    return kb.as_markup()


def alerts_keyboard(alerts: list[Alert], lang: str) -> InlineKeyboardMarkup | None:
    if not alerts:
        return None
    kb = InlineKeyboardBuilder()
    for n, alert in enumerate(alerts, start=1):
        kb.button(text=t(lang, "btn_pause", n=n), callback_data=AlertCb(action="pause", alert_id=alert.id))
        kb.button(text=t(lang, "btn_delete", n=n), callback_data=AlertCb(action="delete", alert_id=alert.id))
    kb.adjust(2)
    return kb.as_markup()


def unlink_keyboard(lang: str) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text=t(lang, "btn_unlink_yes"), callback_data=UnlinkCb(confirm=True))
    kb.button(text=t(lang, "btn_cancel"), callback_data=UnlinkCb(confirm=False))
    return kb.as_markup()
