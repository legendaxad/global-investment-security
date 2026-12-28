"""Settings buttons, /lang <code>, /notify_off and /notify_on (announcements), and unlinking."""

from typing import Any

from aiogram import F, Router
from aiogram.filters import Command, CommandObject
from aiogram.types import CallbackQuery, Message

from app.api_client import BackendClient
from app.formatting import plain, settings_message
from app.handlers.common import best_effort_lang, lang_tz, private_router, telegram_lang
from app.i18n import t
from app.keyboards import (
    TIMEZONES,
    SettingCb,
    UnlinkCb,
    home_only,
    language_keyboard,
    onboarding_keyboard,
    settings_keyboard,
)
from app.parsing import parse_language
from app.site import SiteInfo
from app.ui import show

TOGGLES = {"ann": "announcements", "earn": "earnings_reminders", "div": "dividend_reminders"}


def _change(data: SettingCb) -> dict[str, Any] | None:
    """The PATCH body for a pressed settings button; None if it isn't one we offer."""
    if data.key in TOGGLES and data.value in ("0", "1"):
        return {TOGGLES[data.key]: data.value == "1"}
    if data.key == "lang" and parse_language(data.value):
        return {"language": data.value}
    if data.key == "tz" and data.value.isdecimal() and int(data.value) < len(TIMEZONES):
        return {"timezone": TIMEZONES[int(data.value)]}
    return None


async def on_setting(callback: CallbackQuery, callback_data: SettingCb, api: BackendClient) -> None:
    change = _change(callback_data)
    if change is None:
        await callback.answer()
        return
    result = await api.update_settings(callback.from_user.id, **change)
    lang, _ = lang_tz(result, callback.from_user)
    await show(callback, settings_message(result.data, lang), settings_keyboard(result.data, lang))
    await callback.answer(plain(t(lang, "saved")))


async def set_language(message: Message, command: CommandObject, api: BackendClient) -> None:
    user = message.from_user
    assert user is not None
    language = parse_language(command.args)
    if language is None:
        lang = telegram_lang(user)
        await message.answer(t(lang, "lang_usage"), reply_markup=language_keyboard(lang))
        return
    result = await api.set_language(user.id, language)
    lang, _ = lang_tz(result, user)
    await message.answer(t(lang, "lang_set"), reply_markup=home_only(lang))


async def notify_off(message: Message, api: BackendClient) -> None:
    await _announcements(message, api, enabled=False)


async def notify_on(message: Message, api: BackendClient) -> None:
    await _announcements(message, api, enabled=True)


async def _announcements(message: Message, api: BackendClient, *, enabled: bool) -> None:
    """Announcements from the site (the superadmin's /broadcast). Price alerts are not affected."""
    user = message.from_user
    assert user is not None
    result = await api.set_announcements(user.id, enabled)
    lang, _ = lang_tz(result, user)
    await message.answer(t(lang, "notify_on_done" if enabled else "notify_off_done"))


async def on_unlink(callback: CallbackQuery, callback_data: UnlinkCb, api: BackendClient, site: SiteInfo) -> None:
    lang = await best_effort_lang(api, callback.from_user)
    if callback_data.confirm:
        await api.unlink(callback.from_user.id)
        await show(callback, t(lang, "unlinked"), onboarding_keyboard(site.url, lang))
    else:
        await show(callback, t(lang, "cancelled"), home_only(lang))
    await callback.answer()


def build_router() -> Router:
    router = private_router("settings")
    router.message.register(set_language, Command("lang"))
    router.message.register(notify_off, Command("notify_off"))
    router.message.register(notify_on, Command("notify_on"))
    router.callback_query.register(on_unlink, UnlinkCb.filter())
    router.callback_query.register(on_setting, SettingCb.filter(F.key.in_({*TOGGLES, "lang", "tz"})))
    return router
