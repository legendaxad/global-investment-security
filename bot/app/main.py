"""Bot entry point: long polling (BOT_MODE=polling, default) or a webhook (BOT_MODE=webhook).

Run:  python -m app.main
"""

import asyncio
import logging
import sys

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramAPIError
from aiogram.types import BotCommand

from app.api_client import ApiError, BackendClient
from app.config import Settings, get_settings
from app.handlers import routers
from app.handlers.admin import AdminPrompts
from app.handlers.assistant import AssistantJobs
from app.health import heartbeat_loop
from app.i18n import LANGUAGES, t
from app.logging_setup import init_sentry, setup_logging
from app.middlewares import FloodMiddleware, LogUpdatesMiddleware
from app.site import SiteInfo

logger = logging.getLogger("app")

# The "/" list. Every other command (/add, /alert, /buy, ...) still works and is in /help.
MENU = ("menu", "price", "market", "movers", "news", "watchlist", "alerts", "calendar", "paper", "activity", "settings",
        "help")


async def backend_heartbeat_loop(api: BackendClient, mode: str, site: SiteInfo, every: float = 60) -> None:
    """Tell the backend we're alive (shown on /admin). The bot still never touches Redis.
    Also asks for the website's address until it is known."""
    while True:
        await site.refresh(api)
        try:
            await api.heartbeat(mode)
        except ApiError:
            pass  # backend down: the status page shows the bot as stale, which is the point
        await asyncio.sleep(every)


def build_dispatcher(api: BackendClient, site: SiteInfo | None = None) -> Dispatcher:
    dp = Dispatcher()
    dp["api"] = api  # injected into handlers as `api`
    dp["site"] = site or SiteInfo()
    dp["assistant_jobs"] = AssistantJobs()
    dp["admin_prompts"] = AdminPrompts()  # chats asked for the admin unlock code (2 minutes)
    flood = FloodMiddleware()  # one for both, so messages and taps share the limit; before logging
    dp.message.outer_middleware(flood)
    dp.callback_query.outer_middleware(flood)
    dp.message.outer_middleware(LogUpdatesMiddleware())
    dp.callback_query.outer_middleware(LogUpdatesMiddleware())
    dp.include_routers(*routers())
    return dp


async def set_menu(bot: Bot) -> None:
    """The '/' command list, translated per Telegram app language."""
    for lang in LANGUAGES:
        commands = [BotCommand(command=c, description=t(lang, f"cmd_{c}")) for c in MENU]
        await bot.set_my_commands(commands, language_code=None if lang == "en" else lang)


async def set_profile(bot: Bot) -> None:
    """The text shown before someone presses Start, per language. Best effort, and only where it is
    empty: a description written in BotFather is never replaced."""
    try:
        # English is Telegram's default for every other language, so it goes last.
        for lang in reversed(LANGUAGES):
            code = None if lang == "en" else lang
            if not (await bot.get_my_description(language_code=code)).description:
                await bot.set_my_description(t(lang, "bot_description"), language_code=code)
            if not (await bot.get_my_short_description(language_code=code)).short_description:
                await bot.set_my_short_description(t(lang, "bot_short_description"), language_code=code)
    except TelegramAPIError as exc:
        logger.warning("could not set the bot's description: %s", type(exc).__name__)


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
    site = SiteInfo()
    dp = build_dispatcher(api, site)
    heartbeat = asyncio.create_task(heartbeat_loop(settings.HEARTBEAT_FILE))
    backend_beat = asyncio.create_task(backend_heartbeat_loop(api, settings.BOT_MODE, site))
    try:
        await set_menu(bot)
        await set_profile(bot)
        me = await bot.get_me()
        if settings.BOT_MODE == "webhook":
            logger.info("bot @%s started (webhook); backend %s", me.username, settings.BACKEND_URL)
            await run_webhook(bot, dp, settings)
        else:
            # A webhook left over from webhook mode blocks getUpdates: remove it first.
            await bot.delete_webhook(drop_pending_updates=settings.DROP_PENDING_UPDATES)
            logger.info("bot @%s started (long polling); backend %s", me.username, settings.BACKEND_URL)
            await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types(), handle_signals=True)
    finally:
        heartbeat.cancel()
        backend_beat.cancel()
        await api.aclose()
        await bot.session.close()
    return 0


async def run_webhook(bot: Bot, dp: Dispatcher, settings: Settings) -> None:
    """Serve updates on WEBHOOK_HOST:WEBHOOK_PORT until SIGTERM/SIGINT, then stop cleanly."""
    import signal

    from aiohttp import web

    from app.webhook import build_app, set_webhook

    assert settings.TELEGRAM_WEBHOOK_SECRET is not None
    secret = settings.TELEGRAM_WEBHOOK_SECRET.get_secret_value()
    runner = web.AppRunner(build_app(dp, bot, route=settings.webhook_route, secret=secret), access_log=None)
    await runner.setup()
    site = web.TCPSite(runner, settings.WEBHOOK_HOST, settings.WEBHOOK_PORT)
    await site.start()
    await set_webhook(bot, dp, url=settings.webhook_url, secret=secret, drop_pending=settings.DROP_PENDING_UPDATES)
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)
    try:
        await stop.wait()
    finally:
        # Leave the webhook registered: Telegram queues updates while we restart. Switching
        # to polling removes it (deleteWebhook above).
        await runner.cleanup()
        logger.info("webhook server stopped")


def main() -> None:
    settings = get_settings()
    secrets = [s.get_secret_value() for s in (settings.TELEGRAM_BOT_TOKEN, settings.BOT_API_SECRET) if s]
    secrets += [s.get_secret_value() for s in (settings.TELEGRAM_WEBHOOK_SECRET, settings.TELEGRAM_WEBHOOK_PATH) if s]
    setup_logging(settings.LOG_LEVEL, secrets, settings.LOG_FORMAT)
    init_sentry(settings.SENTRY_DSN.get_secret_value() if settings.SENTRY_DSN else None, settings.SENTRY_ENVIRONMENT, secrets)
    sys.exit(asyncio.run(run(settings)))


if __name__ == "__main__":
    main()
