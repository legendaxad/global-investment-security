"""Bot entry point: long polling (a webhook comes in Week 5).

Run:  python -m app.main
"""

import asyncio
import logging
import sys

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.types import BotCommand

from app.api_client import BackendClient
from app.config import Settings, get_settings
from app.handlers import routers
from app.i18n import LANGUAGES, t
from app.logging_setup import setup_logging
from app.middlewares import LogUpdatesMiddleware

logger = logging.getLogger("app")

MENU = ("price", "market", "watchlist", "add", "remove", "alert", "alerts", "lang", "help", "unlink")


def build_dispatcher(api: BackendClient) -> Dispatcher:
    dp = Dispatcher()
    dp["api"] = api  # injected into handlers as `api`
    dp.message.outer_middleware(LogUpdatesMiddleware())
    dp.callback_query.outer_middleware(LogUpdatesMiddleware())
    dp.include_routers(*routers())
    return dp


async def set_menu(bot: Bot) -> None:
    """The '/' command list, translated per Telegram app language."""
    for lang in LANGUAGES:
        commands = [BotCommand(command=c, description=t(lang, f"cmd_{c}")) for c in MENU]
        await bot.set_my_commands(commands, language_code=None if lang == "en" else lang)


async def run(settings: Settings) -> int:
    if settings.TELEGRAM_BOT_TOKEN is None or settings.BOT_API_SECRET is None:
        logger.error("TELEGRAM_BOT_TOKEN and BOT_API_SECRET must be set; the bot is not started")
        return 0  # not a crash: compose restarts on failure only
    api = BackendClient(
        settings.BACKEND_URL, settings.BOT_API_SECRET.get_secret_value(), timeout=settings.BACKEND_TIMEOUT_SECONDS
    )
    bot = Bot(
        settings.TELEGRAM_BOT_TOKEN.get_secret_value(),
        default=DefaultBotProperties(parse_mode=ParseMode.HTML, link_preview_is_disabled=True),
    )
    dp = build_dispatcher(api)
    try:
        await set_menu(bot)
        me = await bot.get_me()
        logger.info("bot @%s started (long polling); backend %s", me.username, settings.BACKEND_URL)
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types(), handle_signals=True)
    finally:
        await api.aclose()
        await bot.session.close()
    return 0


def main() -> None:
    settings = get_settings()
    secrets = [s.get_secret_value() for s in (settings.TELEGRAM_BOT_TOKEN, settings.BOT_API_SECRET) if s]
    setup_logging(settings.LOG_LEVEL, secrets)
    sys.exit(asyncio.run(run(settings)))


if __name__ == "__main__":
    main()
