"""/start, /start <code> (deep link) and /link <code>."""

from aiogram import Router
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import Message

from app.api_client import BackendClient
from app.formatting import linked_message
from app.handlers import home
from app.handlers.common import lang_tz, private_router, telegram_lang
from app.i18n import t
from app.keyboards import NavCb, grid
from app.parsing import parse_link_code
from app.site import SiteInfo


async def _link(message: Message, args: str | None, api: BackendClient) -> None:
    user = message.from_user
    assert user is not None  # private chats always have a sender
    code = parse_link_code(args)
    if code is None:
        await message.answer(t(telegram_lang(user), "link_usage"))
        return
    result = await api.link(code, user.id, user.username)
    lang, _ = lang_tz(result, user)
    keyboard = grid([(t(lang, "btn_open_home"), NavCb(page="home")), (t(lang, "btn_language"), NavCb(page="lang"))])
    await message.answer(linked_message(result.data.display_name, lang), reply_markup=keyboard.as_markup())


async def start_with_code(message: Message, command: CommandObject, api: BackendClient) -> None:
    await _link(message, command.args, api)


async def start(message: Message, api: BackendClient, site: SiteInfo, state: FSMContext) -> None:
    await state.clear()
    await home.send(message, "home", api, site)


async def link(message: Message, command: CommandObject, api: BackendClient) -> None:
    await _link(message, command.args, api)


def build_router() -> Router:
    router = private_router("start")
    router.message.register(start_with_code, CommandStart(deep_link=True))
    router.message.register(start, CommandStart())
    router.message.register(link, Command("link"))
    return router
