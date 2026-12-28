"""Stocks: /price SYMBOL, plain text ("apple", "$NVDA", "AAPL > 200"), and the stock card's buttons."""

from aiogram import F, Router
from aiogram.filters import Command, CommandObject
from aiogram.types import CallbackQuery, Message

from app.api_client import ApiError, BackendClient
from app.formatting import (
    added_message,
    fmt_money,
    news_message,
    paper_estimate_message,
    plain,
    price_message,
    removed_message,
    search_message,
    stock_message,
)
from app.handlers.alerts import create_from
from app.handlers.common import lang_tz, private_router, telegram_lang
from app.i18n import t
from app.keyboards import (
    BUY_SIZES,
    StockCb,
    TradeCb,
    alert_keyboard,
    back_to_stock,
    grid,
    home_only,
    nav,
    paper_confirm_keyboard,
    sell_sizes,
    size_keyboard,
    stock_keyboard,
)
from app.parsing import SYMBOL_PATTERN, parse_alert, parse_symbol
from app.site import SiteInfo
from app.ui import header, show

MAX_QUERY = 50


async def price(message: Message, command: CommandObject, api: BackendClient) -> None:
    user = message.from_user
    assert user is not None
    symbol = parse_symbol(command.args)
    if symbol is None:
        await message.answer(t(telegram_lang(user), "symbol_usage", command="price"))
        return
    result = await api.quote(user.id, symbol)
    lang, tz = lang_tz(result, user)
    keyboard = home_only(lang, (f"📈 {symbol}", StockCb(action="open", symbol=symbol)))
    await message.answer(price_message(result.data, lang, tz), reply_markup=keyboard)


async def text(message: Message, api: BackendClient, site: SiteInfo) -> None:
    """Anything typed that isn't a command: an alert, a symbol or a company name."""
    user = message.from_user
    assert user is not None and message.text is not None
    if (alert := parse_alert(message.text)) is not None:
        await create_from(message, alert, api)
        return
    query = " ".join(message.text.split()).lstrip("$").strip()
    if query.isdecimal():
        # No US symbol is a number, and it may be a one-time code meant for something else.
        await message.answer(t(telegram_lang(user), "unknown"))
        return
    if not query or len(query) > MAX_QUERY:
        await message.answer(t(telegram_lang(user), "search_too_long"))
        return
    found = await api.search(user.id, query)
    lang, _ = lang_tz(found, user)
    exact = next((m for m in found.data if m.symbol == query.upper()), None)
    if exact is None and len(found.data) == 1:
        exact = found.data[0]
    if exact is not None:
        await _send_card(message, exact.symbol, api, site)
        return
    kb = grid(((f"{m.symbol} · {m.name}"[:40], StockCb(action="open", symbol=m.symbol)) for m in found.data), columns=1)
    await message.answer(search_message(query, found.data, lang), reply_markup=nav(kb, lang))


async def _send_card(message: Message, symbol: str, api: BackendClient, site: SiteInfo) -> None:
    assert message.from_user is not None
    result = await api.stock(message.from_user.id, symbol)
    lang, tz = lang_tz(result, message.from_user)
    await message.answer(stock_message(result.data, lang, tz), reply_markup=stock_keyboard(result.data, lang, site.url))


# --- the card's buttons ------------------------------------------------------------------------


async def on_card(callback: CallbackQuery, callback_data: StockCb, api: BackendClient, site: SiteInfo) -> None:
    """Open or refresh the card: in this message ("open") or below it ("new")."""
    result = await api.stock(callback.from_user.id, callback_data.symbol)
    lang, tz = lang_tz(result, callback.from_user)
    content, keyboard = stock_message(result.data, lang, tz), stock_keyboard(result.data, lang, site.url)
    if callback_data.action == "new" and isinstance(callback.message, Message):
        await callback.message.answer(content, reply_markup=keyboard)
    else:
        await show(callback, content, keyboard)
    await callback.answer()


async def on_watch(callback: CallbackQuery, callback_data: StockCb, api: BackendClient, site: SiteInfo) -> None:
    """Add to or remove from the watchlist, then redraw the card."""
    user, symbol = callback.from_user, callback_data.symbol
    try:
        if callback_data.action == "watch":
            added = await api.add_to_watchlist(user.id, symbol)
            done = added_message(symbol, added.data.name, lang_tz(added, user)[0])
        else:
            removed = await api.remove_from_watchlist(user.id, symbol)
            done = removed_message(symbol, lang_tz(removed, user)[0])
    except ApiError as err:
        if err.code not in ("already_in_watchlist", "not_in_watchlist"):
            raise
        # Changed elsewhere since the card was drawn: say so and show the current state.
        done = t(err.prefs.language if err.prefs else telegram_lang(user), err.message_key)
    await callback.answer(plain(done))
    result = await api.stock(user.id, symbol)
    lang, tz = lang_tz(result, user)
    await show(callback, stock_message(result.data, lang, tz), stock_keyboard(result.data, lang, site.url))


async def on_news(callback: CallbackQuery, callback_data: StockCb, api: BackendClient) -> None:
    symbol = callback_data.symbol
    result = await api.news(callback.from_user.id, symbol)
    lang, tz = lang_tz(result, callback.from_user)
    await show(callback, news_message(result.data, symbol, lang, tz), home_only(lang, back_to_stock(symbol, lang)))
    await callback.answer()


async def on_alert_menu(callback: CallbackQuery, callback_data: StockCb, api: BackendClient) -> None:
    symbol = callback_data.symbol
    result = await api.quote(callback.from_user.id, symbol)
    lang, _ = lang_tz(result, callback.from_user)
    title = header(f"{t(lang, 'btn_set_alert')} · <b>{symbol}</b>")
    await show(callback, f"{title}\n\n{t(lang, 'alert_pick', symbol=symbol, price=fmt_money(result.data.price))}",
               alert_keyboard(symbol, result.data.price, lang))
    await callback.answer()


async def on_size_menu(callback: CallbackQuery, callback_data: StockCb, api: BackendClient) -> None:
    """How many shares (virtual money). Selling offers parts of what is held."""
    user, symbol, side = callback.from_user, callback_data.symbol, callback_data.action
    result = await api.paper_portfolio(user.id)
    lang, _ = lang_tz(result, user)
    sizes: list[int] = list(BUY_SIZES)
    if side == "sell":
        held = next((p.qty - p.reserved_qty for p in result.data.positions if p.symbol == symbol), 0)
        sizes = sell_sizes(held)
        if not sizes:
            await callback.answer(plain(t(lang, "err_paper_insufficient_shares")), show_alert=True)
            return
    body = t(lang, f"size_{side}", symbol=symbol, available=fmt_money(result.data.available_cash))
    await show(callback, f"{t(lang, 'paper_banner')}\n\n{body}", size_keyboard(side, symbol, sizes, lang))
    await callback.answer()


async def on_size(callback: CallbackQuery, callback_data: TradeCb, api: BackendClient) -> None:
    """Step one of the same two-step order as /buy and /sell: an estimate with Confirm."""
    user = callback.from_user
    result = await api.paper_prepare_order(user.id, callback_data.symbol, callback_data.side, callback_data.qty)
    lang, tz = lang_tz(result, user)
    assert result.data.estimate is not None
    await show(callback, paper_estimate_message(result.data.estimate, lang, tz),
               paper_confirm_keyboard(result.data.token, lang))
    await callback.answer()


def build_router() -> Router:
    router = private_router("stocks")
    router.message.register(price, Command("price"))
    # Buttons carry a symbol: anything that doesn't look like one is not ours.
    real = F.symbol.regexp(SYMBOL_PATTERN)
    router.callback_query.register(on_card, StockCb.filter(F.action.in_({"open", "new"}) & real))
    router.callback_query.register(on_watch, StockCb.filter(F.action.in_({"watch", "unwatch"}) & real))
    router.callback_query.register(on_news, StockCb.filter((F.action == "news") & real))
    router.callback_query.register(on_alert_menu, StockCb.filter((F.action == "alert") & real))
    router.callback_query.register(on_size_menu, StockCb.filter(F.action.in_({"buy", "sell"}) & real))
    router.callback_query.register(on_size, TradeCb.filter(F.side.in_({"buy", "sell"}) & real))
    return router


def build_text_router() -> Router:
    """Plain text, after every command and prompt had its turn."""
    router = private_router("text")
    router.message.register(text, F.text, ~F.text.startswith("/"))
    return router
