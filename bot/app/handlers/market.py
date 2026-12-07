"""/price SYMBOL and /market."""

from aiogram import Router
from aiogram.filters import Command, CommandObject
from aiogram.types import Message

from app.api_client import BackendClient
from app.formatting import market_message, price_message
from app.handlers.common import lang_tz, private_router, telegram_lang
from app.i18n import t
from app.parsing import parse_symbol


async def price(message: Message, command: CommandObject, api: BackendClient) -> None:
    user = message.from_user
    assert user is not None
    symbol = parse_symbol(command.args)
    if symbol is None:
        await message.answer(t(telegram_lang(user), "symbol_usage", command="price"))
        return
    result = await api.quote(user.id, symbol)
    lang, tz = lang_tz(result, user)
    await message.answer(price_message(result.data, lang, tz))


async def market(message: Message, api: BackendClient) -> None:
    user = message.from_user
    assert user is not None
    result = await api.market(user.id)
    lang, tz = lang_tz(result, user)
    await message.answer(market_message(result.data, lang, tz))


def build_router() -> Router:
    router = private_router("market")
    router.message.register(price, Command("price"))
    router.message.register(market, Command("market"))
    return router
