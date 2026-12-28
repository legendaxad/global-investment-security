"""/alert <symbol> <condition>, alert levels by button, and Pause / Delete (the list itself:
app.handlers.home)."""

from aiogram import F, Router
from aiogram.filters import Command, CommandObject
from aiogram.types import CallbackQuery, Message, User

from app.api_client import BackendClient
from app.formatting import alert_created_message, plain
from app.handlers import home
from app.handlers.common import lang_tz, private_router, telegram_lang
from app.i18n import t
from app.keyboards import CONDITION_CODES, CONDITIONS, AlertCb, NewAlertCb, alert_created_keyboard, home_only
from app.models import Alert
from app.parsing import SYMBOL_PATTERN, AlertRequest, parse_alert, parse_number
from app.site import SiteInfo
from app.ui import show


async def _create(request: AlertRequest, user: User, api: BackendClient) -> tuple[Alert, str]:
    created = await api.create_alert(user.id, request.symbol, request.condition, str(request.threshold))
    lang, _ = lang_tz(created, user)
    alert = created.data
    if alert.current_price is None:  # the create response has no price; fetch it, best effort
        try:
            alert = alert.model_copy(update={"current_price": (await api.quote(user.id, alert.symbol)).data.price})
        except Exception:  # noqa: BLE001 - the alert exists; the price is a nicety
            pass
    return alert, lang


async def create_from(message: Message, request: AlertRequest, api: BackendClient) -> None:
    assert message.from_user is not None
    alert, lang = await _create(request, message.from_user, api)
    await message.answer(alert_created_message(alert, lang), reply_markup=alert_created_keyboard(alert, lang))


async def create(message: Message, command: CommandObject, api: BackendClient) -> None:
    request = parse_alert(command.args)
    if request is None:
        lang = telegram_lang(message.from_user)
        await message.answer(t(lang, "alert_usage"), reply_markup=home_only(lang))
        return
    await create_from(message, request, api)


async def on_level(callback: CallbackQuery, callback_data: NewAlertCb, api: BackendClient) -> None:
    """A level picked on the stock card. The backend checks the value like a typed one."""
    threshold = parse_number(callback_data.value)
    if threshold is None:
        await callback.answer()
        return
    request = AlertRequest(callback_data.symbol, CONDITIONS[callback_data.condition], threshold)
    alert, lang = await _create(request, callback.from_user, api)
    await show(callback, alert_created_message(alert, lang), alert_created_keyboard(alert, lang))
    await callback.answer()


async def on_action(callback: CallbackQuery, callback_data: AlertCb, api: BackendClient, site: SiteInfo) -> None:
    user = callback.from_user
    if callback_data.action == "pause":
        result = await api.set_alert_active(user.id, callback_data.alert_id, False)
        key = "alert_paused"
    else:
        result = await api.delete_alert(user.id, callback_data.alert_id)
        key = "alert_deleted"
    lang, _ = lang_tz(result, user)
    await home.update(callback, "alerts", api, site)
    await callback.answer(plain(t(lang, key)))


async def on_mute(callback: CallbackQuery, callback_data: AlertCb, api: BackendClient) -> None:
    """Pause from an alert message: the message stays, only its buttons go."""
    result = await api.set_alert_active(callback.from_user.id, callback_data.alert_id, False)
    lang, _ = lang_tz(result, callback.from_user)
    await callback.answer(plain(t(lang, "alert_paused")))
    if isinstance(callback.message, Message):
        await callback.message.edit_reply_markup(reply_markup=home_only(lang))


def build_router() -> Router:
    router = private_router("alerts")
    router.message.register(create, Command("alert"))
    router.callback_query.register(on_action, AlertCb.filter(F.action.in_({"pause", "delete"})))
    router.callback_query.register(on_mute, AlertCb.filter(F.action == "mute"))
    router.callback_query.register(
        on_level, NewAlertCb.filter(F.condition.in_(set(CONDITION_CODES.values())) & F.symbol.regexp(SYMBOL_PATTERN))
    )
    return router
