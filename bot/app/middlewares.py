"""Log what was asked (command name / button action) and by whom. Never message text."""

import logging
from collections.abc import Awaitable, Callable
from typing import Any

from aiogram import BaseMiddleware
from aiogram.enums import ChatType
from aiogram.types import CallbackQuery, Message, TelegramObject

logger = logging.getLogger("app.updates")


def command_name(text: str | None) -> str:
    """'/price@MyBot aapl' -> '/price'; plain text -> 'text'."""
    if not text:
        return "non-text"
    if not text.startswith("/"):
        return "text"
    return text.split(maxsplit=1)[0].split("@")[0][:32]


def callback_name(data: str | None) -> str:
    """'wl:price:AAPL' -> 'button wl:price' (no symbol or ids)."""
    return "button " + ":".join((data or "").split(":")[:2])[:32]


class LogUpdatesMiddleware(BaseMiddleware):
    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        if isinstance(event, Message) and event.chat.type == ChatType.PRIVATE:
            logger.info("%s from telegram_id=%s", command_name(event.text), event.from_user.id if event.from_user else "?")
        elif isinstance(event, CallbackQuery):
            logger.info("%s from telegram_id=%s", callback_name(event.data), event.from_user.id)
        return await handler(event, data)
