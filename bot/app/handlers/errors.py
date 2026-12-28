"""Turn errors into short, translated replies. Users never see raw errors or stack traces."""

import logging

from aiogram import Router
from aiogram.exceptions import TelegramForbiddenError, TelegramNetworkError, TelegramRetryAfter
from aiogram.filters import ExceptionTypeFilter
from aiogram.types import ErrorEvent

from app.api_client import ApiError, ErrorKind
from app.formatting import plain
from app.handlers.common import telegram_lang
from app.i18n import normalize_language, t
from app.keyboards import link_keyboard
from app.site import SiteInfo

logger = logging.getLogger(__name__)


async def _reply(event: ErrorEvent, key: str, lang: str | None = None, site: SiteInfo | None = None) -> None:
    update = event.update
    origin = update.message or update.callback_query
    user = origin.from_user if origin else None
    lang = normalize_language(lang) if lang else telegram_lang(user)
    text = t(lang, key)
    try:
        if update.callback_query is not None:
            await update.callback_query.answer(plain(text), show_alert=True)
        elif update.message is not None:
            await update.message.answer(text, reply_markup=link_keyboard(site.url, lang) if site else None)
    except Exception as exc:  # noqa: BLE001 - nothing more we can do
        logger.warning("could not send error reply: %s", type(exc).__name__)


async def on_api_error(event: ErrorEvent, site: SiteInfo) -> None:
    err = event.exception
    assert isinstance(err, ApiError)
    logger.info("update %s: backend %s (status=%s code=%s)", event.update.update_id, err.kind, err.status, err.code)
    await _reply(event, err.message_key, err.prefs.language if err.prefs else None,
                 site if err.kind == ErrorKind.not_linked else None)


async def on_telegram_unreachable(event: ErrorEvent) -> None:
    """Blocked by the user, told to slow down, or no connection: another message can't help."""
    logger.warning("update %s: telegram %s", event.update.update_id, type(event.exception).__name__)


async def on_unexpected_error(event: ErrorEvent) -> None:
    # Only the type: exception messages can contain user text.
    logger.error("update %s: unexpected %s", event.update.update_id, type(event.exception).__name__)
    logger.debug("traceback", exc_info=event.exception)
    await _reply(event, "err_generic")


def build_router() -> Router:
    router = Router(name="errors")
    router.error.register(on_api_error, ExceptionTypeFilter(ApiError))
    router.error.register(
        on_telegram_unreachable, ExceptionTypeFilter(TelegramForbiddenError, TelegramRetryAfter, TelegramNetworkError)
    )
    router.error.register(on_unexpected_error)
    return router
