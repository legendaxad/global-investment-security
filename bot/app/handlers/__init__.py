"""All routers, in priority order (fallback last). Built fresh for each Dispatcher."""

from aiogram import Router

from app.handlers import admin, alerts, errors, fallback, market, paper, settings, start, watchlist


def routers() -> list[Router]:
    # admin early: while an unlock code is expected, the next text message is that code.
    modules = (errors, admin, start, market, watchlist, alerts, paper, settings, fallback)
    return [module.build_router() for module in modules]
