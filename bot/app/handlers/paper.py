"""Paper trading (virtual money only): /paper, /buy, /sell, /orders, /cancel, /reset; and /forgot.

/buy, /sell and /reset are two-step: the backend prepares the action and returns a short token;
the [Confirm] button only carries that token, and the backend checks it belongs to this user.
"""

from html import escape

from aiogram import F, Router
from aiogram.filters import Command, CommandObject
from aiogram.types import CallbackQuery, Message

from app.api_client import ApiError, BackendClient
from app.formatting import (
    paper_estimate_message,
    paper_order_line,
    paper_orders_message,
    paper_portfolio_message,
    plain,
)
from app.handlers.common import lang_tz, private_router, telegram_lang
from app.i18n import normalize_language, t
from app.keyboards import PaperCb, paper_confirm_keyboard
from app.parsing import parse_order_id, parse_trade


async def portfolio(message: Message, api: BackendClient) -> None:
    user = message.from_user
    assert user is not None
    result = await api.paper_portfolio(user.id)
    lang, tz = lang_tz(result, user)
    await message.answer(paper_portfolio_message(result.data, lang, tz))


async def _trade(message: Message, command: CommandObject, api: BackendClient, side: str) -> None:
    user = message.from_user
    assert user is not None
    request = parse_trade(command.args)
    if request is None:
        await message.answer(t(telegram_lang(user), f"paper_{side}_usage"))
        return
    result = await api.paper_prepare_order(user.id, request.symbol, side, request.qty)
    lang, tz = lang_tz(result, user)
    prepared = result.data
    assert prepared.estimate is not None
    await message.answer(paper_estimate_message(prepared.estimate, lang, tz),
                         reply_markup=paper_confirm_keyboard(prepared.token, lang))


async def buy(message: Message, command: CommandObject, api: BackendClient) -> None:
    await _trade(message, command, api, "buy")


async def sell(message: Message, command: CommandObject, api: BackendClient) -> None:
    await _trade(message, command, api, "sell")


async def orders(message: Message, api: BackendClient) -> None:
    user = message.from_user
    assert user is not None
    result = await api.paper_orders(user.id, limit=10)
    lang, tz = lang_tz(result, user)
    await message.answer(paper_orders_message(result.data, lang, tz))


async def cancel(message: Message, command: CommandObject, api: BackendClient) -> None:
    user = message.from_user
    assert user is not None
    order_id = parse_order_id(command.args)
    if order_id is None:
        await message.answer(t(telegram_lang(user), "paper_cancel_usage"))
        return
    result = await api.paper_cancel_order(user.id, order_id)
    lang, tz = lang_tz(result, user)
    await message.answer(t(lang, "paper_cancelled", order=paper_order_line(result.data, lang, tz)))


async def reset(message: Message, api: BackendClient) -> None:
    user = message.from_user
    assert user is not None
    result = await api.paper_prepare_reset(user.id)
    lang, _ = lang_tz(result, user)
    left = result.data.resets_left or 0
    if left <= 0:
        await message.answer(t(lang, "err_paper_reset_limit"))
        return
    await message.answer(t(lang, "paper_reset_confirm", left=left),
                         reply_markup=paper_confirm_keyboard(result.data.token, lang))


async def on_confirm(callback: CallbackQuery, callback_data: PaperCb, api: BackendClient) -> None:
    user = callback.from_user
    if callback_data.action == "no":
        result_none = await api.paper_cancel_confirm(user.id, callback_data.token)
        lang = normalize_language(result_none.prefs.language) if result_none.prefs else telegram_lang(user)
        if isinstance(callback.message, Message):
            await callback.message.edit_text(t(lang, "paper_dismissed"))
        await callback.answer()
        return
    try:
        result = await api.paper_confirm(user.id, callback_data.token)
    except ApiError as err:
        if isinstance(callback.message, Message) and err.code in ("confirm_expired", "paper_conflict"):
            await callback.message.edit_reply_markup(reply_markup=None)
        raise
    lang, tz = lang_tz(result, user)
    if result.data.action == "reset":
        text = t(lang, "paper_reset_done")
    else:
        assert result.data.order is not None
        text = t(lang, "paper_placed", order=paper_order_line(result.data.order, lang, tz))
    if isinstance(callback.message, Message):
        await callback.message.edit_text(text)
    await callback.answer(plain(t(lang, "paper_ok")))


async def forgot(message: Message, api: BackendClient) -> None:
    user = message.from_user
    assert user is not None
    result = await api.forgot(user.id)
    lang, _ = lang_tz(result, user)
    # The link is only for this chat; Telegram must not fetch a preview of it.
    await message.answer(t(lang, "forgot_link", link=escape(result.data.link), minutes=result.data.minutes),
                         disable_web_page_preview=True)


def build_router() -> Router:
    router = private_router("paper")
    router.message.register(portfolio, Command("paper"))
    router.message.register(buy, Command("buy"))
    router.message.register(sell, Command("sell"))
    router.message.register(orders, Command("orders"))
    router.message.register(cancel, Command("cancel"))
    router.message.register(reset, Command("reset"))
    router.message.register(forgot, Command("forgot"))
    router.callback_query.register(on_confirm, PaperCb.filter(F.action.in_({"ok", "no"})))
    return router
