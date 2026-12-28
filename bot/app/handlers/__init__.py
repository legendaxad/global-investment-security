"""All routers, in priority order (fallback last). Built fresh for each Dispatcher."""

from aiogram import Router

from app.handlers import admin, alerts, assistant, errors, fallback, home, paper, settings, start, stocks, watchlist


def routers() -> list[Router]:
    # admin first: while an unlock code is expected, the next text message is that code.
    # assistant next: while its chat is open, plain text is a question.
    # home handles every navigation button left over, so it comes after paper and assistant.
    modules = (errors, admin, assistant, start, stocks, watchlist, alerts, paper, settings, home)
    return [*(module.build_router() for module in modules), stocks.build_text_router(), fallback.build_router()]
