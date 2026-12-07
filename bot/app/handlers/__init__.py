"""All routers, in priority order (fallback last). Built fresh for each Dispatcher."""

from aiogram import Router

from app.handlers import alerts, errors, fallback, market, settings, start, watchlist


def routers() -> list[Router]:
    modules = (errors, start, market, watchlist, alerts, settings, fallback)
    return [module.build_router() for module in modules]
