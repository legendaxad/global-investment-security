"""/start, /start <code> (deep link), /link <code>, /help."""

from aiogram import Router
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.types import Message

from app.api_client import BackendClient
from app.formatting import linked_message
from app.handlers.common import best_effort_lang, lang_tz, private_router, telegram_lang
from app.i18n import t
from app.parsing import parse_link_code


async def _link(message: Message, args: str | None, api: BackendClient) -> None:
    user = message.from_user
    assert user is not None  # private chats always have a sender
    code = parse_link_code(args)
    if code is None:
        await message.answer(t(telegram_lang(user), "link_usage"))
        return
    result = await api.link(code, user.id, user.username)
    lang, _ = lang_tz(result, user)
    await message.answer(linked_message(result.data.display_name, lang))


async def start_with_code(message: Message, command: CommandObject, api: BackendClient) -> None:
    await _link(message, command.args, api)


async def start(message: Message, api: BackendClient) -> None:
    assert message.from_user is not None
    await message.answer(t(await best_effort_lang(api, message.from_user), "welcome"))


async def link(message: Message, command: CommandObject, api: BackendClient) -> None:
    await _link(message, command.args, api)


async def help_(message: Message, api: BackendClient) -> None:
    assert message.from_user is not None
    await message.answer(t(await best_effort_lang(api, message.from_user), "help"))


def build_router() -> Router:
    router = private_router("start")
    router.message.register(start_with_code, CommandStart(deep_link=True))
    router.message.register(start, CommandStart())
    router.message.register(link, Command("link"))
    router.message.register(help_, Command("help"))
    return router
