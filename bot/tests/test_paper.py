"""Paper trading commands (virtual money) and /forgot, end to end with a mocked backend."""

import json
from typing import Any

import httpx
import pytest
import respx
from aiogram.methods import AnswerCallbackQuery, EditMessageReplyMarkup, EditMessageText, SendMessage

from app.i18n import CATALOGS
from app.parsing import parse_order_id, parse_trade
from tests.conftest import API
from tests.test_handlers import TG_ID, callback, env, feed, message  # noqa: F401 (env is a fixture)

RU = {"X-User-Language": "ru", "X-User-Timezone": "Europe/Moscow"}
EN = {"X-User-Language": "en", "X-User-Timezone": "America/New_York"}
TOKEN16 = "AbCdEfGhIjKlMnOp"
ORDER = {"id": 42, "symbol": "AAPL", "side": "buy", "qty": 10, "status": "pending", "est_price": 100.05,
         "submitted_at": "2026-12-08T15:00:00Z", "fill_after": "2026-12-08T15:15:00Z"}
ESTIMATE = {"symbol": "AAPL", "name": "Apple <Inc>", "side": "buy", "qty": 10, "quote_price": 100.0, "price": 100.05,
            "amount": 1000.5, "fee": 1.0, "total": 1001.5, "reserve": 1051.58, "quote_stale": False,
            "fill_after": "2026-12-08T15:15:00Z", "market_open": True}
PORTFOLIO = {
    "starting_cash": 100000, "cash": 98988.48, "reserved_cash": 0, "available_cash": 98988.48,
    "positions_value": 1050.0, "equity": 100038.48, "realized_pnl": 0, "unrealized_pnl": 38.48,
    "total_pnl": 38.48, "total_pnl_pct": 0.04,
    "positions": [{"symbol": "AAPL", "qty": 10, "avg_cost": 101.152, "price": 105.0, "market_value": 1050.0,
                   "unrealized_pnl": 38.48, "unrealized_pnl_pct": 3.8}],
    "pending_orders": [ORDER], "market": {"is_open": False, "next_open": "2026-12-09T14:30:00Z"}, "resets_left": 3,
}


def test_parse_trade_and_order_id() -> None:
    assert parse_trade("aapl 10") is not None and parse_trade("aapl 10").qty == 10  # type: ignore[union-attr]
    assert parse_trade("$BRK.B 1,000").symbol == "BRK.B"  # type: ignore[union-attr]
    for bad in (None, "", "AAPL", "AAPL 0", "AAPL 1.5", "AAPL -3", "AAPL 10 20", "AAPL 2000000", "!!! 3"):
        assert parse_trade(bad) is None, bad
    assert parse_order_id("42") == 42 and parse_order_id("#7") == 7
    assert parse_order_id("abc") is None and parse_order_id("0") is None and parse_order_id(None) is None


def test_every_language_has_the_paper_keys() -> None:
    keys = {k for k in CATALOGS["en"] if k.startswith(("paper_", "err_paper_", "forgot_", "btn_paper"))}
    assert len(keys) > 40
    for lang, catalog in CATALOGS.items():
        assert keys <= set(catalog), (lang, keys - set(catalog))
    for lang in CATALOGS:  # the new principle, in every language
        assert "/paper" in CATALOGS[lang]["help"] and "/forgot" in CATALOGS[lang]["help"]


async def test_portfolio(env: Any, respx_mock: respx.MockRouter) -> None:
    respx_mock.get(f"{API}/paper/portfolio").mock(return_value=httpx.Response(200, json=PORTFOLIO, headers=EN))
    session = await feed(env, message("/paper"))
    [text] = session.sent()
    assert text.startswith("🧪 <b>Simulation · virtual money</b>")
    assert "Equity <b>$100,038.48</b>" in text and "<b>AAPL</b> 10 @ $101.15" in text and "+$38.48" in text
    assert "1 pending order" in text and "opens 2026-12-09 09:30 EST" in text


async def test_buy_shows_estimate_then_confirm_places_order(env: Any, respx_mock: respx.MockRouter) -> None:
    prepare = respx_mock.post(f"{API}/paper/orders/prepare").mock(return_value=httpx.Response(
        200, json={"token": TOKEN16, "expires_in": 300, "estimate": ESTIMATE}, headers=EN))
    session = await feed(env, message("/buy aapl 10"))
    assert json.loads(prepare.calls.last.request.content) == {"symbol": "AAPL", "side": "buy", "qty": 10}
    [call] = [c for c in session.calls if isinstance(c, SendMessage)]
    assert "Buy <b>10 AAPL</b> (Apple &lt;Inc&gt;)?" in call.text and "total $1,001.50" in call.text
    assert "Held while pending: $1,051.58" in call.text and "Simulation · virtual money" in call.text
    buttons = call.reply_markup.inline_keyboard[0]  # type: ignore[union-attr]
    assert [b.callback_data for b in buttons] == [f"pp:ok:{TOKEN16}", f"pp:no:{TOKEN16}"]
    assert "simulation" in buttons[0].text.lower()

    confirm = respx_mock.post(f"{API}/paper/confirm/{TOKEN16}").mock(return_value=httpx.Response(
        200, json={"action": "order", "order": ORDER}, headers=EN))
    session.calls.clear()
    await feed(env, callback(f"pp:ok:{TOKEN16}"))
    assert confirm.called
    [edit] = [c for c in session.calls if isinstance(c, EditMessageText)]
    assert "Order placed (simulation): #42 BUY 10 <b>AAPL</b> · pending" in edit.text


async def test_cancel_button_and_expired_button(env: Any, respx_mock: respx.MockRouter) -> None:
    cancel = respx_mock.post(f"{API}/paper/confirm/{TOKEN16}/cancel").mock(return_value=httpx.Response(204, headers=RU))
    session = await feed(env, callback(f"pp:no:{TOKEN16}"))
    assert cancel.called
    assert [c.text for c in session.calls if isinstance(c, EditMessageText)] == ["Отменено. Ничего не изменилось."]

    respx_mock.post(f"{API}/paper/confirm/{TOKEN16}").mock(return_value=httpx.Response(
        410, json={"code": "confirm_expired"}, headers=RU))
    session.calls.clear()
    await feed(env, callback(f"pp:ok:{TOKEN16}"))
    assert any(isinstance(c, EditMessageReplyMarkup) for c in session.calls)  # buttons removed
    [answer] = [c for c in session.calls if isinstance(c, AnswerCallbackQuery)]
    assert answer.text == "Срок действия кнопки истёк. Начните заново." and answer.show_alert


@pytest.mark.parametrize(("code", "text"), [
    ("paper_disabled", "Paper trading isn't available yet."),
    ("paper_insufficient_cash", "Not enough virtual cash for this order."),
    ("paper_us_only", "Paper trading supports US-listed stocks (NYSE, NASDAQ) only."),
])
async def test_backend_refusals_are_translated(env: Any, respx_mock: respx.MockRouter, code: str, text: str) -> None:
    respx_mock.post(f"{API}/paper/orders/prepare").mock(return_value=httpx.Response(409, json={"code": code}, headers=EN))
    session = await feed(env, message("/buy AAPL 10"))
    assert session.sent() == [text]


async def test_usage_without_backend_call(env: Any, respx_mock: respx.MockRouter) -> None:
    session = await feed(env, message("/sell AAPL", language_code="ko"))
    assert session.sent() == [CATALOGS["ko"]["paper_sell_usage"]]
    session.calls.clear()
    await feed(env, message("/cancel abc"))
    assert session.sent() == [CATALOGS["en"]["paper_cancel_usage"]]
    assert not respx_mock.calls


async def test_orders_and_cancel(env: Any, respx_mock: respx.MockRouter) -> None:
    filled = {**ORDER, "id": 41, "side": "sell", "status": "filled", "fill_price": 110.0, "realized_pnl": -2.5}
    respx_mock.get(f"{API}/paper/orders").mock(return_value=httpx.Response(200, json={"items": [ORDER, filled],
                                                                                       "next_cursor": None}, headers=EN))
    session = await feed(env, message("/orders"))
    [text] = session.sent()
    assert "#42 BUY 10 <b>AAPL</b> · pending · after 2026-12-08 10:15 EST" in text
    assert "#41 SELL 10 <b>AAPL</b> · filled · $110.00 (-$2.50)" in text and "/cancel ID" in text

    route = respx_mock.delete(f"{API}/paper/orders/42").mock(return_value=httpx.Response(
        200, json={**ORDER, "status": "cancelled"}, headers=EN))
    session.calls.clear()
    await feed(env, message("/cancel #42"))
    assert route.called and session.sent() == ["🗑 Cancelled: #42 BUY 10 <b>AAPL</b> · cancelled"]


async def test_reset_is_two_step(env: Any, respx_mock: respx.MockRouter) -> None:
    respx_mock.post(f"{API}/paper/reset/prepare").mock(return_value=httpx.Response(
        200, json={"token": TOKEN16, "expires_in": 300, "resets_left": 2}, headers=EN))
    session = await feed(env, message("/reset"))
    [call] = [c for c in session.calls if isinstance(c, SendMessage)]
    assert "Resets left in 30 days: 2" in call.text and call.reply_markup is not None
    respx_mock.post(f"{API}/paper/confirm/{TOKEN16}").mock(return_value=httpx.Response(
        200, json={"action": "reset", "order": None}, headers=EN))
    session.calls.clear()
    await feed(env, callback(f"pp:ok:{TOKEN16}"))
    assert [c.text for c in session.calls if isinstance(c, EditMessageText)] == [CATALOGS["en"]["paper_reset_done"]]

    respx_mock.post(f"{API}/paper/reset/prepare").mock(return_value=httpx.Response(
        200, json={"token": TOKEN16, "expires_in": 300, "resets_left": 0}, headers=EN))
    session.calls.clear()
    await feed(env, message("/reset"))
    assert session.sent() == [CATALOGS["en"]["err_paper_reset_limit"]]


async def test_forgot_sends_the_link_without_preview(env: Any, respx_mock: respx.MockRouter) -> None:
    link = "https://example.test/reset-password#token=abc_DEF-123"
    respx_mock.post(f"{API}/forgot").mock(return_value=httpx.Response(200, json={"link": link, "minutes": 15}, headers=RU))
    session = await feed(env, message("/forgot"))
    [call] = [c for c in session.calls if isinstance(c, SendMessage)]
    assert "Сброс пароля" in call.text and link in call.text and "15" in call.text
    assert call.disable_web_page_preview is True
    assert call.chat_id == TG_ID


async def test_forgot_for_the_superadmin_is_refused(env: Any, respx_mock: respx.MockRouter) -> None:
    respx_mock.post(f"{API}/forgot").mock(return_value=httpx.Response(400, json={"code": "cannot_reset_superadmin"}))
    session = await feed(env, message("/forgot"))
    assert session.sent() == [CATALOGS["en"]["err_cannot_reset_superadmin"]]
