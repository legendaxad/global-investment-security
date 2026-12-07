"""Message lookup: t(lang, key, **values). Never raises.

Order: the user's language, then English, then the key itself. A template that fails to
format (missing placeholder) also falls back to English.
"""

import logging

from app.i18n import en, ko, ru, uz

logger = logging.getLogger(__name__)

DEFAULT_LANGUAGE = "en"
CATALOGS: dict[str, dict[str, str]] = {
    "en": en.MESSAGES,
    "uz": uz.MESSAGES,
    "ko": ko.MESSAGES,
    "ru": ru.MESSAGES,
}
LANGUAGES = tuple(CATALOGS)


def normalize_language(code: str | None) -> str:
    """'uz', 'ru-RU', 'ko_KR' -> supported code; anything else -> 'en'."""
    if not code:
        return DEFAULT_LANGUAGE
    base = code.replace("_", "-").split("-")[0].lower()
    return base if base in CATALOGS else DEFAULT_LANGUAGE


def t(lang: str | None, key: str, **values: object) -> str:
    for catalog in (CATALOGS.get(normalize_language(lang), {}), CATALOGS[DEFAULT_LANGUAGE]):
        template = catalog.get(key)
        if template is None:
            continue
        try:
            return template.format(**values)
        except (KeyError, IndexError, ValueError):
            logger.warning("i18n: bad template %s for %s", key, lang)
    return key
