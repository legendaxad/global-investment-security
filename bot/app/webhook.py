"""Webhook mode: an aiohttp server Telegram POSTs updates to (behind Nginx).

* The update route is /telegram/webhook/<TELEGRAM_WEBHOOK_PATH>; anything else is 404.
* Every request must carry X-Telegram-Bot-Api-Secret-Token equal to TELEGRAM_WEBHOOK_SECRET.
  aiogram compares it with secrets.compare_digest (constant time); a mismatch is 401.
* GET /healthz answers for the container health check (not routed by Nginx).
"""

import logging

from aiogram import Bot, Dispatcher
from aiogram.webhook.aiohttp_server import SimpleRequestHandler
from aiohttp import web

logger = logging.getLogger("app.webhook")

MAX_UPDATE_BYTES = 1024 * 1024  # Telegram updates are small; refuse anything big


class SecretCheckedHandler(SimpleRequestHandler):
    """SimpleRequestHandler that refuses (and logs) a missing or wrong secret header."""

    def verify_secret(self, telegram_secret_token: str, bot: Bot) -> bool:
        ok = bool(self.secret_token) and super().verify_secret(telegram_secret_token, bot)
        if not ok:
            logger.warning("webhook request with a missing or wrong secret token rejected")
        return ok


async def _healthz(_: web.Request) -> web.Response:
    return web.json_response({"status": "ok"})


def build_app(dp: Dispatcher, bot: Bot, *, route: str, secret: str) -> web.Application:
    app = web.Application(client_max_size=MAX_UPDATE_BYTES)
    SecretCheckedHandler(dispatcher=dp, bot=bot, secret_token=secret).register(app, path=route)
    app.router.add_get("/healthz", _healthz)
    return app


async def set_webhook(bot: Bot, dp: Dispatcher, *, url: str, secret: str, drop_pending: bool) -> None:
    await bot.set_webhook(
        url=url,
        secret_token=secret,
        allowed_updates=dp.resolve_used_update_types(),
        drop_pending_updates=drop_pending,
        max_connections=20,
    )
    logger.info("webhook set (url path hidden); drop_pending_updates=%s", drop_pending)
