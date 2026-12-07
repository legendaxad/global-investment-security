"""/alert <symbol> <condition>, /alerts (with Pause / Delete buttons)."""

from aiogram import F, Router
from aiogram.filters import Command, CommandObject
from aiogram.types import CallbackQuery, Message, User

from app.api_client import BackendClient
from app.formatting import alert_created_message, alerts_message, plain
from app.handlers.common import lang_tz, private_router, telegram_lang
from app.i18n import t
from app.keyboards import AlertCb, alerts_keyboard
from app.parsing import parse_alert


async def _render(api: BackendClient, user: User) -> tuple[str, object, str]:
    result = await api.alerts(user.id, active=True)
    lang, _ = lang_tz(result, user)
    return alerts_message(result.data, lang), alerts_keyboard(result.data, lang), lang


async def create(message: Message, command: CommandObject, api: BackendClient) -> None:
    user = message.from_user
    assert user is not None
    request = parse_alert(command.args)
    if request is None:
        await message.answer(t(telegram_lang(user), "alert_usage"))
        return
    created = await api.create_alert(user.id, request.symbol, request.condition, str(request.threshold))
    lang, _ = lang_tz(created, user)
    alert = created.data
    if alert.current_price is None:  # the create response has no price; fetch it, best effort
        try:
            alert = alert.model_copy(update={"current_price": (await api.quote(user.id, alert.symbol)).data.price})
        except Exception:  # noqa: BLE001 - the alert exists; the price is a nicety
            pass
    await message.answer(alert_created_message(alert, lang))


async def show(message: Message, api: BackendClient) -> None:
    assert message.from_user is not None
    text, keyboard, _ = await _render(api, message.from_user)
    await message.answer(text, reply_markup=keyboard)  # type: ignore[arg-type]


async def on_action(callback: CallbackQuery, callback_data: AlertCb, api: BackendClient) -> None:
    user = callback.from_user
    if callback_data.action == "pause":
        result = await api.set_alert_active(user.id, callback_data.alert_id, False)
        key = "alert_paused"
    else:
        result = await api.delete_alert(user.id, callback_data.alert_id)
        key = "alert_deleted"
    lang, _ = lang_tz(result, user)
    if isinstance(callback.message, Message):
        text, keyboard, _ = await _render(api, user)
        await callback.message.edit_text(text, reply_markup=keyboard)  # type: ignore[arg-type]
    await callback.answer(plain(t(lang, key)))


def build_router() -> Router:
    router = private_router("alerts")
    router.message.register(create, Command("alert"))
    router.message.register(show, Command("alerts"))
    router.callback_query.register(on_action, AlertCb.filter(F.action.in_({"pause", "delete"})))
    return router
