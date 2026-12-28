"""Log what was asked (command name / button action) and by whom, never message text; and stop floods."""

import logging
import time
from collections import deque
from collections.abc import Awaitable, Callable
from typing import Any

from aiogram import BaseMiddleware
from aiogram.enums import ChatType
from aiogram.types import CallbackQuery, Message, TelegramObject

from app.formatting import plain
from app.handlers.common import telegram_lang
from app.i18n import t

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


class FloodMiddleware(BaseMiddleware):
    """Drop a user's updates above MAX_UPDATES per WINDOW_SECONDS, and a second tap on a button
    that is still being handled.

    The backend has its own per-user limit; this one also covers people who aren't linked and
    keeps a flood from costing backend calls and Telegram messages. The user is told once per
    window, then ignored until it passes. In memory only: a restart forgets it.
    """

    MAX_UPDATES = 25
    WINDOW_SECONDS = 10.0
    MAX_TRACKED = 5_000  # users; above this the idle ones are forgotten

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._seen: dict[int, deque[float]] = {}
        self._warned: dict[int, float] = {}
        self._running: set[tuple[int, int, str]] = set()

    def _over_limit(self, user_id: int) -> bool:
        now = self._clock()
        if user_id not in self._seen and len(self._seen) >= self.MAX_TRACKED:
            self._forget_idle(now)
        times = self._seen.setdefault(user_id, deque(maxlen=self.MAX_UPDATES + 1))
        while times and times[0] <= now - self.WINDOW_SECONDS:
            times.popleft()
        times.append(now)
        return len(times) > self.MAX_UPDATES

    def _forget_idle(self, now: float) -> None:
        old = now - self.WINDOW_SECONDS
        self._seen = {u: times for u, times in self._seen.items() if times and times[-1] > old}
        self._warned = {u: at for u, at in self._warned.items() if at > old}

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        if not isinstance(event, (Message, CallbackQuery)) or event.from_user is None:
            return await handler(event, data)
        if isinstance(event, Message) and event.chat.type != ChatType.PRIVATE:
            return await handler(event, data)  # ignored by every router anyway
        user = event.from_user
        if self._over_limit(user.id):
            now = self._clock()
            if now - self._warned.get(user.id, -self.WINDOW_SECONDS) >= self.WINDOW_SECONDS:
                self._warned[user.id] = now
                logger.warning("flood: dropping updates from telegram_id=%s", user.id)
                text = t(telegram_lang(user), "slow_down")
                await (event.answer(text) if isinstance(event, Message) else event.answer(plain(text), show_alert=True))
            return None
        if isinstance(event, CallbackQuery) and event.message is not None:
            key = (user.id, event.message.message_id, event.data or "")
            if key in self._running:
                await event.answer()
                return None
            self._running.add(key)
            try:
                return await handler(event, data)
            finally:
                self._running.discard(key)
        return await handler(event, data)
