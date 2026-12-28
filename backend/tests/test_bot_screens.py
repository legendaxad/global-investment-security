"""The bot's button screens (/internal/telegram: home, stock card, search, calendar, ...) and the
buttons under Telegram messages."""

from datetime import timedelta
from decimal import Decimal
from typing import Any

import httpx
import pytest
import respx
from httpx import AsyncClient
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models import Stock, User
from app.models.base import utcnow
from app.models.features import Alert, AlertCondition, Notification, NotificationChannel
from app.services import assistant, telegram_sender
from tests.conftest import FINNHUB, MASSIVE, auth_for
from tests.test_assistant import FakeClaude, reply, text, use
from tests.test_telegram import ALICE_TG, BOB_TG, INTERNAL, bot, link, linked_alice, new_code  # noqa: F401 (fixture)

QUOTE = {"c": 190.5, "d": 1.5, "dp": 0.79, "h": 191.0, "l": 188.0, "o": 189.0, "pc": 189.0, "t": 1765000000}
PROFILE = {"ticker": "AAPL", "name": "Apple Inc", "exchange": "NASDAQ NMS - GLOBAL MARKET", "currency": "USD",
           "country": "US", "finnhubIndustry": "Technology", "marketCapitalization": 3000000}
METRICS = {"metric": {"peTTM": 30.5, "52WeekHigh": 200.0, "52WeekLow": 150.0}}


async def alice_user(db: AsyncSession) -> User:
    user = await db.scalar(select(User).where(User.telegram_id == ALICE_TG))
    assert user is not None
    return user


def mock_stock(respx_mock: respx.MockRouter) -> None:
    respx_mock.get(f"{FINNHUB}/quote").mock(return_value=httpx.Response(200, json=QUOTE))
    respx_mock.get(f"{FINNHUB}/stock/profile2").mock(return_value=httpx.Response(200, json=PROFILE))
    respx_mock.get(f"{FINNHUB}/stock/metric").mock(return_value=httpx.Response(200, json=METRICS))


PATHS = ["home", "stock/AAPL", "movers", "news", "news/AAPL", "calendar", "activity", "settings"]


@pytest.mark.parametrize("path", PATHS)
async def test_every_screen_needs_the_secret_and_a_linked_user(client: AsyncClient, path: str) -> None:
    url = f"{INTERNAL}/{path}"
    assert (await client.get(url, headers={"X-Telegram-Id": "1"})).status_code == 401
    assert (await client.get(url, headers={"X-Bot-Secret": "x" * 40, "X-Telegram-Id": "1"})).status_code == 403
    unlinked = await client.get(url, headers=bot(BOB_TG))
    assert unlinked.status_code == 401 and unlinked.json()["code"] == "not_linked"


async def test_search_and_assistant_need_the_secret_and_a_linked_user(client: AsyncClient) -> None:
    for path, body in (("search", {"query": "apple"}), ("assistant", {"message": "hi", "history": []})):
        url = f"{INTERNAL}/{path}"
        assert (await client.post(url, json=body, headers={"X-Telegram-Id": "1"})).status_code == 401
        assert (await client.post(url, json=body, headers={"X-Bot-Secret": "x" * 40, "X-Telegram-Id": "1"})).status_code == 403
        assert (await client.post(url, json=body, headers=bot(BOB_TG))).json()["code"] == "not_linked"


async def test_config_needs_only_the_secret(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "SITE_URL", "https://example.test/")
    assert (await client.get(f"{INTERNAL}/config")).status_code == 401
    assert (await client.get(f"{INTERNAL}/config", headers=bot())).json() == {"site_url": "https://example.test"}


async def test_home_counts_and_survives_a_provider_outage(
    client: AsyncClient, linked_alice: dict[str, str], stocks: dict[str, Stock], respx_mock: respx.MockRouter  # noqa: F811
) -> None:
    respx_mock.get(f"{FINNHUB}/quote").mock(return_value=httpx.Response(500))
    await client.post(f"{INTERNAL}/watchlist/items", headers=bot(ALICE_TG), json={"symbol": "AAPL"})
    await client.post(f"{INTERNAL}/alerts", headers=bot(ALICE_TG),
                      json={"symbol": "AAPL", "condition": "price_above", "threshold": "200"})
    resp = await client.get(f"{INTERNAL}/home", headers=bot(ALICE_TG))
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert (body["watchlist_count"], body["active_alerts"], body["overview"]) == (1, 1, [])
    assert body["features"] == {"assistant": False, "paper_trading": False}
    assert isinstance(body["market"]["is_open"], bool)


async def test_stock_card(
    client: AsyncClient, linked_alice: dict[str, str], stocks: dict[str, Stock], respx_mock: respx.MockRouter  # noqa: F811
) -> None:
    mock_stock(respx_mock)
    respx_mock.route(host="api.massive.com").mock(return_value=httpx.Response(500))  # no chart: still a card
    await client.post(f"{INTERNAL}/watchlist/items", headers=bot(ALICE_TG), json={"symbol": "AAPL"})
    body = (await client.get(f"{INTERNAL}/stock/aapl", headers=bot(ALICE_TG))).json()
    assert body["quote"]["price"] == 190.5 and body["name"] == "Apple Inc"
    assert body["in_watchlist"] is True and body["active_alerts"] == 0 and body["held_qty"] == 0
    assert body["week52_high"] == 200.0 and body["closes"] == []
    # Another user's card doesn't show Alice's watchlist.
    bob = await auth_for(client, "bob@example.com")
    assert (await link(client, await new_code(client, bob), BOB_TG)).status_code == 200
    assert (await client.get(f"{INTERNAL}/stock/AAPL", headers=bot(BOB_TG))).json()["in_watchlist"] is False


async def test_search_finds_companies_by_name(
    client: AsyncClient, linked_alice: dict[str, str], stocks: dict[str, Stock], respx_mock: respx.MockRouter  # noqa: F811
) -> None:
    respx_mock.get(f"{FINNHUB}/search").mock(return_value=httpx.Response(200, json={"count": 0, "result": []}))
    body = (await client.post(f"{INTERNAL}/search", json={"query": "micro"}, headers=bot(ALICE_TG))).json()
    assert [r["symbol"] for r in body["results"]] == ["MSFT"]
    assert (await client.post(f"{INTERNAL}/search", json={"query": "x" * 51}, headers=bot(ALICE_TG))).status_code == 422


async def test_settings_change_only_what_was_sent(client: AsyncClient, linked_alice: dict[str, str]) -> None:  # noqa: F811
    url = f"{INTERNAL}/settings"
    before = (await client.get(url, headers=bot(ALICE_TG))).json()
    assert before == {"display_name": "Alice", "language": "en", "timezone": "Asia/Seoul", "announcements": True,
                      "earnings_reminders": True, "dividend_reminders": False}
    after = await client.patch(url, headers=bot(ALICE_TG), json={"dividend_reminders": True, "language": "ko"})
    assert after.json() == {**before, "dividend_reminders": True, "language": "ko"}
    assert after.headers["X-User-Language"] == "ko"
    me = (await client.get("/api/v1/users/me", headers=linked_alice)).json()  # the website sees the same
    assert me["dividend_reminders"] is True and me["language"] == "ko"
    for bad in ({"timezone": "Mars/Base"}, {"language": "xx"}, {"role": "superadmin"}):
        assert (await client.patch(url, headers=bot(ALICE_TG), json=bad)).status_code == 422


async def test_activity_shows_only_own_messages(
    client: AsyncClient, linked_alice: dict[str, str], stocks: dict[str, Stock], db: AsyncSession  # noqa: F811
) -> None:
    alice = await alice_user(db)
    bob_headers = await auth_for(client, "bob@example.com")
    await link(client, await new_code(client, bob_headers), BOB_TG)
    bob = await db.scalar(select(User).where(User.telegram_id == BOB_TG))
    assert bob is not None
    data = {"v": 1, "symbol": "AAPL", "condition": "price_above", "threshold": "200", "price": 201.0, "change_pct": 1.0}
    db.add_all([
        Notification(user_id=alice.id, channel=NotificationChannel.telegram, message="old text", data=data),
        Notification(user_id=bob.id, channel=NotificationChannel.telegram, message="bob's secret"),
    ])
    await db.commit()
    resp = await client.get(f"{INTERNAL}/activity", headers=bot(ALICE_TG))
    body = resp.json()
    assert body["messages_total"] == 1 and len(body["items"]) == 1 and "bob" not in resp.text
    assert body["items"][0]["text"].startswith("AAPL is $201.00") and body["items"][0]["title"] == "Price alert"


async def test_calendar_merges_and_marks_missing_data(
    client: AsyncClient, linked_alice: dict[str, str], stocks: dict[str, Stock], respx_mock: respx.MockRouter  # noqa: F811
) -> None:
    empty = (await client.get(f"{INTERNAL}/calendar", headers=bot(ALICE_TG))).json()
    assert empty["items"] == [] and empty["incomplete"] is False  # nothing watched: no provider call
    await client.post(f"{INTERNAL}/watchlist/items", headers=bot(ALICE_TG), json={"symbol": "AAPL"})
    day = (utcnow() + timedelta(days=3)).date().isoformat()
    respx_mock.get(f"{FINNHUB}/calendar/earnings").mock(return_value=httpx.Response(200, json={"earningsCalendar": [
        {"symbol": "AAPL", "date": day, "hour": "amc", "epsEstimate": 2.1, "quarter": 1, "year": 2027}]}))
    respx_mock.route(url__startswith=MASSIVE).mock(return_value=httpx.Response(500))
    body = (await client.get(f"{INTERNAL}/calendar", headers=bot(ALICE_TG))).json()
    assert [(i["kind"], i["symbol"], i["date"]) for i in body["items"]] == [("earnings", "AAPL", day)]
    assert body["incomplete"] is True


async def test_assistant_uses_the_websites_limits(
    client: AsyncClient, linked_alice: dict[str, str], monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    url = f"{INTERNAL}/assistant"
    off = await client.post(url, headers=bot(ALICE_TG), json={"message": "hi"})
    assert off.status_code == 503 and off.json()["code"] == "assistant_disabled"
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", SecretStr("test-anthropic-key-not-real"))
    monkeypatch.setattr(settings, "AI_MESSAGES_PER_DAY", 2)
    monkeypatch.setattr(settings, "AI_MESSAGES_PER_MINUTE", 10)
    fake = use(monkeypatch, FakeClaude(reply(text("P/E compares price with earnings."))))
    history = [{"role": "user", "content": "Hi"}, {"role": "assistant", "content": "Hello"}]
    ok = await client.post(url, headers=bot(ALICE_TG), json={"message": " What is P/E? ", "history": history})
    assert ok.status_code == 200 and ok.json()["remaining_today"] == 1
    assert [m["content"] for m in fake.calls[0]["messages"]] == ["Hi", "Hello", "What is P/E?"]
    # A question asked on the website counts too: one shared allowance.
    web = await client.post("/api/v1/assistant/chat", headers=linked_alice, json={"message": "again"})
    assert web.status_code == 200
    over = await client.post(url, headers=bot(ALICE_TG), json={"message": "third"})
    assert over.status_code == 429 and over.json()["code"] == "assistant_daily_limit"
    assert (await client.post(url, headers=bot(ALICE_TG), json={"message": "   "})).status_code == 422
    assert assistant.DISCLAIMER


# --- buttons under messages ------------------------------------------------------------------


def _note(data: dict[str, Any] | None, alert_id: Any = None) -> Notification:
    return Notification(message="m", data=data, alert_id=alert_id, channel=NotificationChannel.telegram)


async def test_message_buttons(client: AsyncClient, linked_alice: dict[str, str], stocks: dict[str, Stock],  # noqa: F811
                               db: AsyncSession) -> None:
    alice = await alice_user(db)
    alert = Alert(user_id=alice.id, stock_id=stocks["AAPL"].id, condition=AlertCondition.price_above,
                  threshold=Decimal("1"), channel=NotificationChannel.telegram, cooldown_minutes=60)
    db.add(alert)
    await db.commit()
    markup = telegram_sender.buttons(_note({"symbol": "AAPL"}, alert.id), "ko")
    assert markup is not None
    rows = [[b["callback_data"] for b in row] for row in markup["inline_keyboard"]]
    assert rows == [["st:new:AAPL"], [f"al:mute:{alert.id}"]]
    assert all(len(d.encode()) <= 64 for row in rows for d in row)
    assert markup["inline_keyboard"][1][0]["text"] == "⏸ 이 알림 일시정지"

    many = telegram_sender.buttons(_note({"type": "earnings", "items": [{"symbol": s} for s in "ABCDE"]}), "en")
    assert many is not None and [b["text"] for b in many["inline_keyboard"][0]] == ["📈 A", "📈 B", "📈 C"]
    assert telegram_sender.buttons(_note({"type": "announcement", "text": "hi"}), "en") is None
    assert telegram_sender.buttons(_note(None), "en") is None
    assert telegram_sender.buttons(_note({"symbol": "bad:<b>"}), "en") is None
