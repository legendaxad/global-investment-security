"""The AI assistant in the chat: /ask <question>, or the menu's AI button and then plain messages.

The backend answers with the website's assistant: the same rules (no predictions, no buy or sell
advice), data lookups and daily allowance. The bot keeps the last few turns in memory only, for
follow-up questions; they are gone after 15 quiet minutes, on Home, or when the bot restarts.
"""

import logging
import time

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, CommandObject
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message
from aiogram.utils.chat_action import ChatActionSender

from app.api_client import ApiError, BackendClient, ErrorKind
from app.formatting import plain
from app.handlers.common import best_effort_lang, lang_tz, private_router, telegram_lang
from app.i18n import normalize_language, t
from app.keyboards import NavCb, home_only
from app.ui import header, markdown_to_html, show, split_text

logger = logging.getLogger(__name__)

IDLE_SECONDS = 15 * 60
HISTORY_TURNS = 6  # messages kept for follow-up questions (three questions and answers)
HISTORY_CHARS = 2000  # per message


class Ask(StatesGroup):
    open = State()


class AssistantJobs:
    """People whose question is being answered: one at a time each."""

    def __init__(self) -> None:
        self.busy: set[int] = set()


async def _open(state: FSMContext, turns: list[dict[str, str]] | None = None) -> None:
    await state.set_state(Ask.open)
    await state.update_data(turns=(turns or [])[-HISTORY_TURNS:], at=time.monotonic())


async def _is_open(message: Message, state: FSMContext) -> bool:
    """Plain text belongs to the assistant while its chat is open (and not idle for too long)."""
    if message.text is None or message.text.startswith("/") or await state.get_state() != Ask.open.state:
        return False
    if time.monotonic() - (await state.get_data()).get("at", 0) > IDLE_SECONDS:
        await state.clear()
        return False
    return True


async def on_open(callback: CallbackQuery, api: BackendClient, state: FSMContext) -> None:
    result = await api.home(callback.from_user.id)
    lang, _ = lang_tz(result, callback.from_user)
    if not result.data.features.assistant:
        await callback.answer(plain(t(lang, "err_assistant_disabled")), show_alert=True)
        return
    await _open(state)
    await show(callback, f"{header(t(lang, 'nav_ask'))}\n\n{t(lang, 'ask_intro')}", home_only(lang))
    await callback.answer()


async def on_end(callback: CallbackQuery, api: BackendClient, state: FSMContext) -> None:
    """End chat: forget the turns. The answers stay in the conversation."""
    await state.clear()
    lang = await best_effort_lang(api, callback.from_user)
    if isinstance(callback.message, Message):
        await callback.message.edit_reply_markup(reply_markup=home_only(lang))
    await callback.answer(plain(t(lang, "ask_ended")))


async def ask_command(
    message: Message, command: CommandObject, bot: Bot, api: BackendClient, state: FSMContext, assistant_jobs: AssistantJobs
) -> None:
    question = (command.args or "").strip()
    if question:
        await _answer(message, question, bot, api, state, assistant_jobs)
        return
    assert message.from_user is not None
    result = await api.home(message.from_user.id)
    lang, _ = lang_tz(result, message.from_user)
    if not result.data.features.assistant:
        await message.answer(t(lang, "err_assistant_disabled"), reply_markup=home_only(lang))
        return
    await _open(state)
    await message.answer(f"{header(t(lang, 'nav_ask'))}\n\n{t(lang, 'ask_intro')}", reply_markup=home_only(lang))


async def question(message: Message, bot: Bot, api: BackendClient, state: FSMContext, assistant_jobs: AssistantJobs) -> None:
    await _answer(message, message.text or "", bot, api, state, assistant_jobs)


async def _answer(
    message: Message, text: str, bot: Bot, api: BackendClient, state: FSMContext, jobs: AssistantJobs
) -> None:
    user = message.from_user
    assert user is not None
    if user.id in jobs.busy:
        await message.answer(t(telegram_lang(user), "ask_busy"))
        return
    jobs.busy.add(user.id)
    try:
        data = await state.get_data()
        fresh = time.monotonic() - data.get("at", 0) <= IDLE_SECONDS
        turns: list[dict[str, str]] = data.get("turns", []) if fresh else []
        async with ChatActionSender.typing(bot=bot, chat_id=message.chat.id):
            result = await api.ask(user.id, text, turns)
        lang, _ = lang_tz(result, user)
        reply = result.data.reply
        await _open(state, [*turns, {"role": "user", "content": text[:HISTORY_CHARS]},
                            {"role": "assistant", "content": reply[:HISTORY_CHARS]}])
        await _send_reply(message, reply, result.data.remaining_today, lang)
    except ApiError as err:
        if err.kind == ErrorKind.not_linked:
            raise  # the usual answer, with the button to link
        lang = normalize_language(err.prefs.language) if err.prefs else telegram_lang(user)
        logger.info("assistant: %s (code=%s)", err.kind, err.code)
        await message.answer(t(lang, err.message_key), reply_markup=home_only(lang))
    finally:
        jobs.busy.discard(user.id)


async def _send_reply(message: Message, reply: str, remaining: int, lang: str) -> None:
    footer = f"\n\n<i>{t(lang, 'ask_footer', remaining=remaining)}</i>"
    keyboard = home_only(lang, (t(lang, "btn_end_chat"), NavCb(page="ask_end")))
    parts = split_text(reply)
    for n, part in enumerate(parts, start=1):
        last = n == len(parts)
        markup = keyboard if last else None
        try:
            await message.answer(markdown_to_html(part) + (footer if last else ""), reply_markup=markup)
        except TelegramBadRequest:  # formatting Telegram won't take: the same words, unformatted
            await message.answer(part, parse_mode=None, reply_markup=markup)


def build_router() -> Router:
    router = private_router("assistant")
    router.message.register(ask_command, Command("ask"))
    router.message.register(question, _is_open)
    router.callback_query.register(on_open, NavCb.filter(F.page == "ask"))
    router.callback_query.register(on_end, NavCb.filter(F.page == "ask_end"))
    return router
