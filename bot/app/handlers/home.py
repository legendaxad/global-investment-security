"""The home screen, the main menu, help and about; and `navigate`, which opens any screen by name.

Every navigation button (NavCb) lands in `on_nav`. A screen is a function that returns its text and
keyboard, so the same screen serves the command (/market) and the button.
"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from aiogram import Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message, User

from app.api_client import ApiError, BackendClient, ErrorKind
from app.formatting import (
    activity_message,
    alerts_message,
    calendar_message,
    home_message,
    market_message,
    movers_message,
    news_message,
    paper_orders_message,
    paper_portfolio_message,
    settings_message,
    watchlist_message,
)
from app.handlers.common import best_effort_lang, lang_tz, private_router, telegram_lang
from app.i18n import t
from app.keyboards import (
    NavCb,
    alerts_keyboard,
    grid,
    home_keyboard,
    home_only,
    language_keyboard,
    nav,
    onboarding_keyboard,
    orders_keyboard,
    portfolio_keyboard,
    refresh,
    settings_keyboard,
    symbol_buttons,
    timezone_keyboard,
    unlink_keyboard,
    watchlist_keyboard,
)
from app.site import SiteInfo
from app.ui import header, show


@dataclass(frozen=True)
class Screen:
    text: str
    keyboard: InlineKeyboardMarkup | None


Render = Callable[[BackendClient, User, SiteInfo], Awaitable[Screen]]


# --- screens -----------------------------------------------------------------------------------


async def home(api: BackendClient, user: User, site: SiteInfo) -> Screen:
    """The dashboard; for someone without a linked account, how to start."""
    try:
        result = await api.home(user.id)
    except ApiError as err:
        if err.kind != ErrorKind.not_linked:
            raise
        lang = telegram_lang(user)
        return Screen(f"{header(t(lang, 'tagline'))}\n\n{t(lang, 'welcome')}", onboarding_keyboard(site.url, lang))
    lang, tz = lang_tz(result, user)
    return Screen(home_message(result.data, lang, tz), home_keyboard(result.data.features, lang))


async def market(api: BackendClient, user: User, _: SiteInfo) -> Screen:
    result = await api.market(user.id)
    lang, tz = lang_tz(result, user)
    kb = grid(symbol_buttons(item.symbol for item in result.data.items), columns=3)
    kb.attach(grid([(t(lang, "nav_movers"), NavCb(page="movers")), (t(lang, "nav_news"), NavCb(page="news"))]))
    return Screen(market_message(result.data, lang, tz), nav(kb, lang, refresh(lang, "market")))


async def movers(api: BackendClient, user: User, _: SiteInfo) -> Screen:
    result = await api.movers(user.id)
    lang, tz = lang_tz(result, user)
    kb = grid(symbol_buttons(m.symbol for m in [*result.data.gainers, *result.data.losers]), columns=3)
    return Screen(movers_message(result.data, lang, tz), nav(kb, lang, refresh(lang, "movers")))


async def news(api: BackendClient, user: User, _: SiteInfo) -> Screen:
    result = await api.news(user.id)
    lang, tz = lang_tz(result, user)
    return Screen(news_message(result.data, None, lang, tz), home_only(lang, refresh(lang, "news")))


async def watchlist(api: BackendClient, user: User, _: SiteInfo) -> Screen:
    result = await api.watchlist(user.id)
    lang, _tz = lang_tz(result, user)
    return Screen(watchlist_message(result.data, lang), watchlist_keyboard(result.data, lang))


async def alerts(api: BackendClient, user: User, _: SiteInfo) -> Screen:
    result = await api.alerts(user.id, active=True)
    lang, _tz = lang_tz(result, user)
    return Screen(alerts_message(result.data, lang), alerts_keyboard(result.data, lang))


async def calendar(api: BackendClient, user: User, _: SiteInfo) -> Screen:
    result = await api.calendar(user.id)
    lang, _tz = lang_tz(result, user)
    kb = grid(symbol_buttons([i.symbol for i in result.data.items][:9]), columns=3)
    return Screen(calendar_message(result.data, lang), nav(kb, lang, refresh(lang, "calendar")))


async def activity(api: BackendClient, user: User, _: SiteInfo) -> Screen:
    result = await api.activity(user.id)
    lang, tz = lang_tz(result, user)
    return Screen(activity_message(result.data, lang, tz), home_only(lang, refresh(lang, "activity")))


async def paper(api: BackendClient, user: User, _: SiteInfo) -> Screen:
    result = await api.paper_portfolio(user.id)
    lang, tz = lang_tz(result, user)
    return Screen(paper_portfolio_message(result.data, lang, tz),
                  portfolio_keyboard([p.symbol for p in result.data.positions], lang))


async def orders(api: BackendClient, user: User, _: SiteInfo) -> Screen:
    result = await api.paper_orders(user.id, limit=10)
    lang, tz = lang_tz(result, user)
    return Screen(paper_orders_message(result.data, lang, tz), orders_keyboard(result.data, lang))


async def settings(api: BackendClient, user: User, _: SiteInfo) -> Screen:
    result = await api.settings(user.id)
    lang, _tz = lang_tz(result, user)
    return Screen(settings_message(result.data, lang), settings_keyboard(result.data, lang))


async def language(api: BackendClient, user: User, _: SiteInfo) -> Screen:
    lang = lang_tz(await api.me(user.id), user)[0]
    return Screen(f"{header(t(lang, 'btn_language'))}\n\n{t(lang, 'language_pick')}", language_keyboard(lang))


async def timezone(api: BackendClient, user: User, _: SiteInfo) -> Screen:
    result = await api.settings(user.id)
    lang, _tz = lang_tz(result, user)
    text = f"{header(t(lang, 'btn_timezone'))}\n\n{t(lang, 'timezone_pick', timezone=result.data.timezone)}"
    return Screen(text, timezone_keyboard(result.data.timezone, lang))


async def unlink(api: BackendClient, user: User, _: SiteInfo) -> Screen:
    lang = await best_effort_lang(api, user)
    return Screen(t(lang, "unlink_confirm"), unlink_keyboard(lang))


async def help_(api: BackendClient, user: User, _: SiteInfo) -> Screen:
    lang = await best_effort_lang(api, user)
    return Screen(f"{header(t(lang, 'nav_help'))}\n\n{t(lang, 'help')}", home_only(lang))


async def about(api: BackendClient, user: User, _: SiteInfo) -> Screen:
    lang = await best_effort_lang(api, user)
    return Screen(f"{header(t(lang, 'nav_about'))}\n\n{t(lang, 'about')}", home_only(lang))


# "reset", "forgot" and "ask" do more than show a screen: app.handlers.paper and .assistant.
SCREENS: dict[str, Render] = {
    "home": home, "market": market, "movers": movers, "news": news, "watchlist": watchlist, "alerts": alerts,
    "calendar": calendar, "activity": activity, "paper": paper, "orders": orders, "settings": settings,
    "lang": language, "tz": timezone, "unlink": unlink, "help": help_, "about": about,
}
# command -> screen
COMMANDS = {
    "menu": "home", "home": "home", "market": "market", "movers": "movers", "news": "news", "watchlist": "watchlist",
    "alerts": "alerts", "calendar": "calendar", "activity": "activity", "paper": "paper", "orders": "orders",
    "settings": "settings", "unlink": "unlink", "help": "help", "about": "about",
}


# --- handlers ----------------------------------------------------------------------------------


async def send(message: Message, page: str, api: BackendClient, site: SiteInfo) -> None:
    assert message.from_user is not None
    screen = await SCREENS[page](api, message.from_user, site)
    await message.answer(screen.text, reply_markup=screen.keyboard)


async def update(callback: CallbackQuery, page: str, api: BackendClient, site: SiteInfo) -> None:
    """Show `page` in the pressed message."""
    screen = await SCREENS[page](api, callback.from_user, site)
    await show(callback, screen.text, screen.keyboard)


def command_handler(page: str) -> Callable[..., Awaitable[None]]:
    async def handle(message: Message, api: BackendClient, site: SiteInfo, state: FSMContext) -> None:
        if page == "home":
            await state.clear()  # leaves the assistant
        await send(message, page, api, site)

    return handle


async def on_nav(callback: CallbackQuery, callback_data: NavCb, api: BackendClient, site: SiteInfo, state: FSMContext) -> None:
    if callback_data.page not in SCREENS:  # a button from another version
        await callback.answer()
        return
    if callback_data.page == "home":
        await state.clear()
    await update(callback, callback_data.page, api, site)
    await callback.answer()


def build_router() -> Router:
    router = private_router("home")
    for command, page in COMMANDS.items():
        router.message.register(command_handler(page), Command(command))
    router.callback_query.register(on_nav, NavCb.filter())
    return router
