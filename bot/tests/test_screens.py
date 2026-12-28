"""The button-driven bot: menu, screens, stock cards, alerts and trades by button, settings,
the AI chat, flood protection and the bot's profile. Backend mocked with respx."""

import json
from typing import Any

import httpx
import pytest
import respx
from aiogram.exceptions import TelegramBadRequest
from aiogram.methods import (
    AnswerCallbackQuery,
    EditMessageReplyMarkup,
    EditMessageText,
    SendMessage,
    SetMyDescription,
    SetMyShortDescription,
)

from app.handlers import assistant as assistant_handlers
from app.handlers.admin import AdminPrompts, status_text
from app.keyboards import alert_keyboard, nice_level, sell_sizes, watchlist_keyboard
from app.main import MENU, build_dispatcher, set_profile
from app.middlewares import FloodMiddleware
from app.models import Watchlist, WatchlistItem
from app.site import SiteInfo
from app.ui import markdown_to_html, range_bar, spark, split_text
from tests.conftest import API
from tests.test_handlers import ALERT, QUOTE, TG_ID, callback, env, feed, message  # noqa: F401 - fixture

EN = {"X-User-Language": "en", "X-User-Timezone": "UTC"}
ALL = {"assistant": True, "paper_trading": True}
HOURS = {"is_open": True, "closes_at": "2026-12-08T21:00:00Z"}
HOME = {"display_name": "Al <b>", "market": HOURS, "overview": [{"symbol": "SPY", "label": "S&P 500", "quote": QUOTE | {"symbol": "SPY"}}],
        "as_of": "2026-12-08T15:00:00Z", "watchlist_count": 3, "active_alerts": 2, "features": ALL}
CARD = {"quote": QUOTE, "name": "Apple <Inc>", "exchange": "NASDAQ NMS - GLOBAL MARKET", "industry": "Technology",
        "market_cap": 5.03e12, "pe": 38.2, "dividend_yield": 0.31, "week52_high": 360.0, "week52_low": 240.0,
        "closes": [300.0, 310.0, 330.0], "in_watchlist": True, "active_alerts": 1, "held_qty": 12, "features": ALL}
SETTINGS = {"display_name": "Al", "language": "en", "timezone": "Asia/Seoul", "announcements": True,
            "earnings_reminders": False, "dividend_reminders": True}
ACTIVITY = {"items": [{"icon": "🔔", "title": "AAPL", "text": "a <b> & c", "status": "failed", "created_at": "2026-12-08T15:00:00Z"}],
            "alerts_active": 2, "alerts_paused": 1, "messages_total": 9, "orders_filled": 4, "orders_pending": 0, "features": ALL}
PORTFOLIO = {"starting_cash": 1000, "cash": 900, "reserved_cash": 0, "available_cash": 900, "positions_value": 100, "equity": 1000,
             "realized_pnl": 0, "unrealized_pnl": 0, "total_pnl": 0, "total_pnl_pct": 0, "pending_orders": [], "market": HOURS,
             "resets_left": 3, "positions": [{"symbol": "AAPL", "qty": 12, "reserved_qty": 2, "avg_cost": 10, "market_value": 100}]}
ORDER = {"id": 42, "symbol": "AAPL", "side": "buy", "qty": 10, "status": "pending", "est_price": 100.05,
         "submitted_at": "2026-12-08T15:00:00Z", "fill_after": "2026-12-08T15:15:00Z"}
ESTIMATE = {"symbol": "AAPL", "name": "Apple", "side": "buy", "qty": 5, "quote_price": 100.0, "price": 100.05, "amount": 500.25,
            "fee": 1.0, "total": 501.25, "reserve": 526, "fill_after": "2026-12-08T15:15:00Z", "market_open": True}


def ok(body: Any, status: int = 200) -> httpx.Response:
    return httpx.Response(status, json=body, headers=EN)


def buttons(session: Any) -> dict[str, str]:
    """data (or url) -> text of the last keyboard sent."""
    markup = [c.reply_markup for c in session.calls if isinstance(c, (SendMessage, EditMessageText)) and c.reply_markup][-1]
    return {b.callback_data or b.url: b.text for row in markup.inline_keyboard for b in row}


def of(session: Any, kind: type[Any]) -> list[Any]:
    return [c for c in session.calls if isinstance(c, kind)]


SCREENS: dict[str, tuple[str, Any, str]] = {  # page -> backend path, answer, expected text
    "home": ("/home", HOME, "Hello, <b>Al &lt;b&gt;</b>"),
    "market": ("/market", {"items": HOME["overview"], "as_of": "2026-12-08T15:00:00Z"}, "US market"),
    "movers": ("/movers", {"gainers": [{"symbol": "NVDA", "name": "N", "price": 10, "change_pct": 4.2}], "losers": [], "universe": 30},
               "among 30 large"),
    "news": ("/news", {"items": [{"headline": "A <i> & B", "source": "Reuters", "url": "https://x.test/?a=1&b=2",
                                  "published_at": "2026-12-08T15:00:00Z"}]}, '<a href="https://x.test/?a=1&amp;b=2">A &lt;i&gt; &amp; B</a>'),
    "watchlist": ("/watchlist", {"id": "w", "name": "Mine", "items": [{"symbol": "AAPL", "name": "Apple", "exchange": "NASDAQ", "quote": QUOTE}]},
                  "<b>Mine</b> (1)"),
    "alerts": ("/alerts", {"items": [ALERT]}, "Your active alerts"),
    "calendar": ("/calendar", {"items": [{"kind": "earnings", "date": "2026-12-10", "symbol": "AAPL", "name": "Apple", "hour": "amc"},
                                         {"kind": "ex_dividend", "date": "2026-12-11", "symbol": "KO", "name": "Coke", "amount": 0.51}],
                               "more": 2, "days": 30, "incomplete": True}, "Earnings, after the close"),
    "activity": ("/activity", ACTIVITY, "a &lt;b&gt; &amp; c"),
    "paper": ("/paper/portfolio", PORTFOLIO, "virtual money"),
    "orders": ("/paper/orders", {"items": [ORDER]}, "#42 BUY 10"),
    "settings": ("/settings", SETTINGS, "Time zone: Asia/Seoul"),
    "tz": ("/settings", SETTINGS, "Now: <b>Asia/Seoul</b>"),
    "lang": ("/me", {"display_name": "Al", "language": "en", "timezone": "UTC"}, "Choose the language"),
    "unlink": ("/me", {"display_name": "Al", "language": "en", "timezone": "UTC"}, "Unlink this Telegram account?"),
    "help": ("/me", {"display_name": "Al", "language": "en", "timezone": "UTC"}, "/movers"),
    "about": ("/me", {"display_name": "Al", "language": "en", "timezone": "UTC"}, "isn't a broker"),
}


@pytest.mark.parametrize("page", SCREENS)
async def test_every_screen_opens_by_button_with_one_request(env: Any, respx_mock: respx.MockRouter, page: str) -> None:
    path, body, expected = SCREENS[page]
    respx_mock.get(f"{API}{path}").mock(return_value=ok(body))
    session = await feed(env, callback(f"go:{page}"))
    [edit] = of(session, EditMessageText)
    assert expected in edit.text and "{" not in edit.text
    assert len(respx_mock.calls) == 1 and len(of(session, AnswerCallbackQuery)) == 1
    keys = buttons(session)
    assert "go:home" in keys or page in ("home", "unlink")
    assert all(len(k.encode()) <= 64 for k in keys)


@pytest.mark.parametrize("page", ["home", "market", "movers", "news", "calendar", "activity", "settings"])
async def test_screens_also_open_by_command(env: Any, respx_mock: respx.MockRouter, page: str) -> None:
    path, body, expected = SCREENS[page]
    respx_mock.get(f"{API}{path}").mock(return_value=ok(body))
    session = await feed(env, message("/menu" if page == "home" else f"/{page}"))
    [text] = session.sent()
    assert expected in text


async def test_menu_hides_what_is_switched_off(env: Any, respx_mock: respx.MockRouter) -> None:
    respx_mock.get(f"{API}/home").mock(return_value=ok(HOME | {"features": {}, "overview": []}))
    session = await feed(env, message("/start"))
    assert "go:paper" not in buttons(session) and "go:ask" not in buttons(session)
    assert "unavailable right now" in session.sent()[0]


async def test_onboarding_links_only_to_https(api: Any, respx_mock: respx.MockRouter) -> None:
    from aiogram import Bot

    from tests.conftest import TOKEN
    from tests.test_handlers import RecordingSession

    respx_mock.get(f"{API}/home").mock(return_value=httpx.Response(401, json={"code": "not_linked"}))
    for url, linked in (("https://gis.test", True), ("http://localhost:3000", False), (None, False)):
        session = RecordingSession()
        await feed((build_dispatcher(api, SiteInfo(url)), session, Bot(TOKEN, session=session)), message("/start"))
        assert ("https://gis.test/settings" in buttons(session)) is linked
        assert not any(k.startswith("http://") for k in buttons(session))


# --- stock cards and typed text ----------------------------------------------------------------


async def test_typed_symbol_opens_the_card(env: Any, respx_mock: respx.MockRouter) -> None:
    search = respx_mock.post(f"{API}/search").mock(return_value=ok({"results": [{"symbol": "AAPL", "name": "Apple"}, {"symbol": "AAPB", "name": "B"}]}))
    respx_mock.get(f"{API}/stock/AAPL").mock(return_value=ok(CARD))
    session = await feed(env, message(" $aapl "))
    assert json.loads(search.calls.last.request.content) == {"query": "aapl"}
    [text] = session.sent()
    assert "Apple &lt;Inc&gt;" in text and "$345.87" in text and "5.03T" in text and "NASDAQ · Technology" in text
    assert "▁" in text and "+10.00%" in text and "●" in text and "Practice shares: 12" in text
    assert {"st:unwatch:AAPL", "st:alert:AAPL", "st:buy:AAPL", "st:sell:AAPL", "st:open:AAPL"} <= set(buttons(session))


async def test_card_without_optional_data(env: Any, respx_mock: respx.MockRouter) -> None:
    respx_mock.get(f"{API}/stock/AAPL").mock(return_value=ok({"quote": QUOTE, "name": "Apple", "features": {}}))
    session = await feed(env, callback("st:new:AAPL"))
    [sent] = of(session, SendMessage)
    assert "None" not in sent.text and "P/E" not in sent.text and "52-week" not in sent.text
    assert "st:buy:AAPL" not in buttons(session)


async def test_company_name_offers_choices_or_says_nothing_found(env: Any, respx_mock: respx.MockRouter) -> None:
    route = respx_mock.post(f"{API}/search")
    route.return_value = ok({"results": [{"symbol": "F", "name": "Ford"}, {"symbol": "FORD", "name": "Forward"}]})
    session = await feed(env, message("ford motor"))
    assert {"st:open:F", "st:open:FORD"} <= set(buttons(session))
    route.return_value = ok({"results": []})
    session.calls.clear()
    await feed(env, message("<zzz>"))
    assert "Nothing found for “&lt;zzz&gt;”" in session.sent()[0]


async def test_text_that_never_reaches_the_backend(env: Any, respx_mock: respx.MockRouter) -> None:
    for text in ("x" * 51, "482913", "$"):
        session = await feed(env, message(text))
        assert len(session.sent()) == 1
        session.calls.clear()
    assert not respx_mock.calls


async def test_typed_alert(env: Any, respx_mock: respx.MockRouter) -> None:
    route = respx_mock.post(f"{API}/alerts").mock(return_value=ok(ALERT, 201))
    session = await feed(env, message("aapl > 200"))
    assert json.loads(route.calls.last.request.content)["threshold"] == "200"
    assert "Alert set" in session.sent()[0]


async def test_watch_button_adds_and_redraws(env: Any, respx_mock: respx.MockRouter) -> None:
    respx_mock.post(f"{API}/watchlist/items").mock(return_value=httpx.Response(409, json={"code": "already_in_watchlist"}, headers=EN))
    respx_mock.get(f"{API}/stock/AAPL").mock(return_value=ok(CARD))
    session = await feed(env, callback("st:watch:AAPL"))
    assert "already in your watchlist" in of(session, AnswerCallbackQuery)[0].text
    assert "st:unwatch:AAPL" in buttons(session)


async def test_alert_level_by_button(env: Any, respx_mock: respx.MockRouter) -> None:
    respx_mock.get(f"{API}/quote/AAPL").mock(return_value=ok(QUOTE))
    route = respx_mock.post(f"{API}/alerts").mock(return_value=ok(ALERT, 201))
    session = await feed(env, callback("st:alert:AAPL"))
    levels = [k for k in buttons(session) if k.startswith("an:")]
    assert "an:AAPL:cu:5" in levels and "an:AAPL:pa:363" in levels
    session.calls.clear()
    await feed(env, callback("an:AAPL:pa:363"))
    assert json.loads(route.calls.last.request.content) == {"symbol": "AAPL", "condition": "price_above", "threshold": "363"}
    assert "Alert set" in session.sent()[0]


def test_alert_levels_make_sense_at_any_price() -> None:
    for price in (0.0123, 0.5, 1.01, 3.127, 24.31, 99.9, 345.87, 712000.0):
        rows = [b.callback_data.split(":") for row in alert_keyboard("AAPL", price, "en").inline_keyboard for b in row
                if b.callback_data and b.callback_data.startswith("an:")]
        assert all(float(v) > price for _, _, c, v in rows if c == "pa") and all(0 < float(v) < price for _, _, c, v in rows if c == "pb")
    assert str(nice_level(363.16)) == "363"


async def test_sizes_then_the_usual_confirmation(env: Any, respx_mock: respx.MockRouter) -> None:
    respx_mock.get(f"{API}/paper/portfolio").mock(return_value=ok(PORTFOLIO))
    prepare = respx_mock.post(f"{API}/paper/orders/prepare").mock(return_value=ok({"token": "t" * 16, "expires_in": 60, "estimate": ESTIMATE}))
    session = await feed(env, callback("st:sell:AAPL"))
    assert [k for k in buttons(session) if k.startswith("tr:")] == ["tr:sell:AAPL:1", "tr:sell:AAPL:2", "tr:sell:AAPL:5", "tr:sell:AAPL:10"]
    session.calls.clear()
    await feed(env, callback("tr:buy:AAPL:5"))
    assert json.loads(prepare.calls.last.request.content) == {"symbol": "AAPL", "side": "buy", "qty": 5}
    assert f"pp:ok:{'t' * 16}" in buttons(session)
    session.calls.clear()
    await feed(env, callback("st:sell:MSFT"))  # not held
    [answer] = of(session, AnswerCallbackQuery)
    assert answer.show_alert and not of(session, EditMessageText)
    assert sell_sizes(1) == [1] and sell_sizes(0) == []


async def test_cancel_an_order_by_button(env: Any, respx_mock: respx.MockRouter) -> None:
    route = respx_mock.delete(f"{API}/paper/orders/42").mock(return_value=ok(ORDER | {"status": "cancelled"}))
    respx_mock.get(f"{API}/paper/orders").mock(return_value=ok({"items": []}))
    session = await feed(env, callback("po:42"))
    assert route.called and "Cancelled" in of(session, AnswerCallbackQuery)[0].text


async def test_mute_from_an_alert_message_keeps_the_message(env: Any, respx_mock: respx.MockRouter) -> None:
    route = respx_mock.patch(f"{API}/alerts/{ALERT['id']}").mock(return_value=ok(ALERT | {"is_active": False}))
    session = await feed(env, callback(f"al:mute:{ALERT['id']}"))
    assert json.loads(route.calls.last.request.content) == {"is_active": False}
    assert of(session, EditMessageReplyMarkup) and not of(session, EditMessageText)


@pytest.mark.parametrize("data", ["st:open:../me", "st:hack:AAPL", "an:AAPL:zz:5", "an:AAPL:pa:-5", "an:AAPL:pa:NaN", "tr:steal:AAPL:5",
                                  "tr:buy:AAPL:x", "go:nowhere", "go:../../admin", "se:tz:99", "se:tz:-1", "se:lang:xx", "se:role:1",
                                  "se:ann:2", "po:x", "adm:p:shell", "garbage", ""])
async def test_forged_buttons_never_reach_the_backend(env: Any, respx_mock: respx.MockRouter, data: str) -> None:
    session = await feed(env, callback(data))
    assert not respx_mock.calls and not session.sent()


# --- settings ----------------------------------------------------------------------------------


@pytest.mark.parametrize(("data", "body"), [
    ("se:earn:1", {"earnings_reminders": True}), ("se:div:0", {"dividend_reminders": False}),
    ("se:ann:0", {"announcements": False}), ("se:lang:uz", {"language": "uz"}), ("se:tz:1", {"timezone": "Asia/Tashkent"}),
])
async def test_settings_buttons(env: Any, respx_mock: respx.MockRouter, data: str, body: dict[str, Any]) -> None:
    route = respx_mock.patch(f"{API}/settings").mock(return_value=ok(SETTINGS))
    session = await feed(env, callback(data))
    assert json.loads(route.calls.last.request.content) == body
    assert of(session, AnswerCallbackQuery)[0].text == "Saved" and "se:earn:1" in buttons(session)


# --- the AI chat -------------------------------------------------------------------------------


async def test_assistant_follow_ups_then_home_ends_it(env: Any, respx_mock: respx.MockRouter) -> None:
    respx_mock.get(f"{API}/home").mock(return_value=ok(HOME))
    ask = respx_mock.post(f"{API}/assistant").mock(return_value=ok({"reply": "**P/E** is <price>", "remaining_today": 7}))
    search = respx_mock.post(f"{API}/search").mock(return_value=ok({"results": []}))
    session = await feed(env, callback("go:ask"))
    await feed(env, message("What is P/E?"))
    text = session.sent()[-1]
    assert "<b>P/E</b> is &lt;price&gt;" in text and "Questions left today: 7" in text
    await feed(env, message("And for Apple?"))
    assert json.loads(ask.calls.last.request.content) == {"message": "And for Apple?", "history": [
        {"role": "user", "content": "What is P/E?"}, {"role": "assistant", "content": "**P/E** is <price>"}]}
    await feed(env, callback("go:home"))
    await feed(env, message("tesla"))
    assert ask.call_count == 2 and search.call_count == 1


async def test_assistant_closes_after_quiet_minutes(env: Any, respx_mock: respx.MockRouter, monkeypatch: pytest.MonkeyPatch) -> None:
    ask = respx_mock.post(f"{API}/assistant").mock(return_value=ok({"reply": "ok", "remaining_today": 7}))
    search = respx_mock.post(f"{API}/search").mock(return_value=ok({"results": []}))
    await feed(env, message("/ask hello"))
    monkeypatch.setattr(assistant_handlers, "IDLE_SECONDS", -1)
    await feed(env, message("tesla"))
    assert ask.call_count == 1 and search.call_count == 1


@pytest.mark.parametrize(("status", "code", "expected"), [
    (429, "assistant_daily_limit", "today's questions"), (503, "assistant_disabled", "isn't available"),
    (504, "assistant_timeout", "too long"), (500, None, "temporarily unavailable"),
])
async def test_assistant_errors_are_friendly_and_free_the_user(
    env: Any, respx_mock: respx.MockRouter, status: int, code: str | None, expected: str
) -> None:
    respx_mock.post(f"{API}/assistant").mock(return_value=httpx.Response(status, json={"code": code}, headers=EN))
    session = await feed(env, message("/ask hello"))
    assert expected in session.sent()[-1]
    assert not env[0]["assistant_jobs"].busy


async def test_one_question_at_a_time(env: Any, respx_mock: respx.MockRouter) -> None:
    env[0]["assistant_jobs"].busy.add(TG_ID)
    session = await feed(env, message("/ask hello"))
    assert "still working" in session.sent()[0] and not respx_mock.calls


async def test_formatting_telegram_refuses_is_sent_plain(env: Any, respx_mock: respx.MockRouter) -> None:
    respx_mock.post(f"{API}/assistant").mock(return_value=ok({"reply": "**x**", "remaining_today": 1}))
    env[1].errors[SendMessage] = TelegramBadRequest(method=SendMessage(chat_id=1, text="x"), message="can't parse entities")
    session = await feed(env, message("/ask hello"))
    assert any(c.text == "**x**" and c.parse_mode is None for c in of(session, SendMessage))


# --- secrets typed at the wrong moment ------------------------------------------------------------


async def test_a_late_admin_password_is_deleted_and_goes_nowhere(env: Any, respx_mock: respx.MockRouter) -> None:
    from aiogram.methods import DeleteMessage

    prompts: AdminPrompts = env[0]["admin_prompts"]
    prompts.start(TG_ID)
    prompts._until[TG_ID] -= 180  # the two minutes are over
    session = await feed(env, message("my admin password"))
    assert of(session, DeleteMessage) and "Locked" in session.sent()[0] and not respx_mock.calls
    prompts.start(TG_ID)
    prompts._until[TG_ID] -= 3600
    assert not prompts.late(TG_ID)


# --- admin panel -----------------------------------------------------------------------------------


async def test_panel_opens_views_and_locks(env: Any, respx_mock: respx.MockRouter) -> None:
    state = {"unlocked": True, "seconds_left": 600, "locked_seconds": 0, "method": "totp"}
    respx_mock.get(f"{API}/admin/state").mock(return_value=ok(state))
    session = await feed(env, message("/admin"))
    assert {"adm:p:status", "adm:p:users", "adm:p:requests", "adm:p:audit", "adm:p:lock"} <= set(buttons(session))
    respx_mock.get(f"{API}/admin/stats").mock(return_value=ok({"text": "<b>Stats</b>"}))
    session.calls.clear()
    await feed(env, callback("adm:p:stats"))
    assert session.sent() == ["<b>Stats</b>"] and "adm:p:menu" in buttons(session)


async def test_panel_is_dead_for_everyone_else(env: Any, respx_mock: respx.MockRouter) -> None:
    respx_mock.route(url__startswith=f"{API}/admin/").mock(return_value=httpx.Response(404, json={"detail": "Not Found"}))
    for view in ("menu", "status", "stats", "users", "requests", "invites", "audit", "lock"):
        session = await feed(env, callback(f"adm:p:{view}"))
        assert not session.sent() and all(a.text is None for a in of(session, AnswerCallbackQuery)), view


def test_status_shows_jobs_and_providers_without_error_text() -> None:
    text = status_text({"level": "ok", "services": [], "alerts": {"last_check": {"at": "2026-12-01T00:00:00+00:00"}},
                        "providers": {"items": [{"name": "finnhub", "configured": True, "level": "ok", "calls_last_minute": 5,
                                                 "limit_per_minute": 55, "last_error": {"at": "bad", "error": "secret detail"}}]}})
    assert "alert check" in text and "5/55 calls a minute" in text and "secret detail" not in text


# --- floods, double taps and messages that can't be edited ------------------------------------------


async def test_flood_is_told_once_and_then_ignored(env: Any, respx_mock: respx.MockRouter) -> None:
    for _ in range(FloodMiddleware.MAX_UPDATES + 10):
        session = await feed(env, message("/price"))
    sent = session.sent()
    assert len(sent) == FloodMiddleware.MAX_UPDATES + 1 and "Too fast" in sent[-1]


async def test_flood_window_passes_and_memory_is_bounded() -> None:
    now = [0.0]
    flood = FloodMiddleware(clock=lambda: now[0])
    assert [flood._over_limit(1) for _ in range(26)].count(True) == 1
    now[0] = 11
    assert not flood._over_limit(1)
    flood.MAX_TRACKED = 3
    for user in range(2, 5):
        flood._over_limit(user)
    now[0] = 30
    flood._over_limit(99)
    assert set(flood._seen) == {99}


async def test_second_tap_while_the_first_is_running(env: Any, respx_mock: respx.MockRouter) -> None:
    import asyncio

    started, release = asyncio.Event(), asyncio.Event()

    async def slow(_: httpx.Request) -> httpx.Response:
        started.set()
        await release.wait()
        return ok(HOME)

    route = respx_mock.get(f"{API}/home").mock(side_effect=slow)
    first = asyncio.create_task(feed(env, callback("go:home")))
    await started.wait()
    await feed(env, callback("go:home"))
    release.set()
    await first
    assert route.call_count == 1


async def test_unchanged_is_fine_and_uneditable_sends_a_new_message(env: Any, respx_mock: respx.MockRouter) -> None:
    respx_mock.get(f"{API}/home").mock(return_value=ok(HOME))
    session, method = env[1], EditMessageText(text="x")
    session.errors[EditMessageText] = TelegramBadRequest(method=method, message="Bad Request: message is not modified")
    await feed(env, callback("go:home"))
    assert not of(session, SendMessage) and of(session, AnswerCallbackQuery)[0].text is None
    session.errors[EditMessageText] = TelegramBadRequest(method=method, message="Bad Request: message can't be edited")
    await feed(env, callback("go:home"))
    assert len(of(session, SendMessage)) == 1


# --- profile, long lists and text helpers ------------------------------------------------------------


async def test_profile_is_filled_only_where_empty(env: Any) -> None:
    _, session, bot = env
    await set_profile(bot)
    assert len(of(session, SetMyDescription)) == 4 and len(of(session, SetMyShortDescription)) == 4
    session.calls.clear()
    session.description = "written by the owner"
    await set_profile(bot)
    assert not of(session, SetMyDescription) and not of(session, SetMyShortDescription)


def test_a_full_watchlist_stays_under_telegrams_button_limit() -> None:
    items = [WatchlistItem(symbol=f"S{i}", name="x", exchange="NYSE") for i in range(50)]
    keyboard = watchlist_keyboard(Watchlist(id="w", name="x", items=items), "en")
    assert sum(len(row) for row in keyboard.inline_keyboard) <= 100
    assert len(MENU) == len(set(MENU))


def test_small_charts() -> None:
    assert spark([1]) == "" and spark([1, 1]) == "▄▄" and spark([1, 2, 3]) == "▁▄█" or spark([1, 2, 3]) == "▁▅█"
    assert len(spark(list(range(100)))) == 20
    assert range_bar(None, 2, 1) == "" and range_bar(1, 1, 1) == "" and range_bar(0, 10, 99, 4) == "━━━●"


def test_markdown_is_escaped_and_split() -> None:
    assert markdown_to_html("## Hi **you**\n- a <b>\n`x<y` **z**") == "<b>Hi you</b>\n• a &lt;b&gt;\n<code>x&lt;y</code> <b>z</b>"
    parts = split_text("word " * 2000)
    assert len(parts) == 3 and all(len(p) <= 3500 for p in parts) and "".join(parts).count("word") == 2000
    assert split_text("") == [""]
