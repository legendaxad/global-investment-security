"""Handlers end to end: a real Dispatcher fed with Updates, Telegram replaced by a recording
session, the backend mocked with respx."""

import logging
from collections.abc import AsyncGenerator, AsyncIterator
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
import respx
from aiogram import Bot
from aiogram.client.session.base import BaseSession
from aiogram.methods import (
    AnswerCallbackQuery,
    EditMessageText,
    GetMyDescription,
    GetMyShortDescription,
    SendMessage,
    TelegramMethod,
)
from aiogram.types import BotDescription, BotShortDescription, CallbackQuery, Chat, Message, Update, User

from app.api_client import BackendClient
from app.main import build_dispatcher
from tests.conftest import API, TOKEN

TG_ID = 4242
QUOTE = {"symbol": "AAPL", "price": 345.87, "change": -0.98, "change_pct": -0.2825, "high": 350.92, "low": 344.27,
         "prev_close": 346.85, "ts": "2026-12-04T21:00:00Z", "delayed": True, "stale": False}
ALERT = {"id": "6b0f3c1e-0000-4000-8000-000000000001", "symbol": "AAPL", "condition": "price_above",
         "threshold": 1.0, "is_active": True, "current_price": 345.87}
UZ = {"X-User-Language": "uz", "X-User-Timezone": "Asia/Tashkent"}


class RecordingSession(BaseSession):
    """Collects every Bot API call instead of sending it."""

    def __init__(self) -> None:
        super().__init__()
        self.calls: list[TelegramMethod[Any]] = []
        self.errors: dict[type[Any], Exception] = {}  # method -> what Telegram answers instead
        self.description = ""  # what BotFather has for this bot

    async def make_request(self, bot: Bot, method: TelegramMethod[Any], timeout: int | None = None) -> Any:
        self.calls.append(method)
        if type(method) in self.errors:
            raise self.errors[type(method)]
        if isinstance(method, GetMyDescription):
            return BotDescription(description=self.description)
        if isinstance(method, GetMyShortDescription):
            return BotShortDescription(short_description=self.description)
        return True

    async def stream_content(self, *args: Any, **kwargs: Any) -> AsyncGenerator[bytes, None]:
        yield b""

    async def close(self) -> None:
        pass

    def sent(self) -> list[str]:
        return [c.text for c in self.calls if isinstance(c, (SendMessage, EditMessageText))]


@pytest.fixture
async def env(api: BackendClient) -> AsyncIterator[tuple[Any, RecordingSession, Bot]]:
    session = RecordingSession()
    bot = Bot(TOKEN, session=session)
    dp = build_dispatcher(api)
    yield dp, session, bot


def _user(language_code: str = "en") -> User:
    return User(id=TG_ID, is_bot=False, first_name="A", username="a_tg", language_code=language_code)


def message(text: str, *, chat_type: str = "private", language_code: str = "en") -> Update:
    chat = Chat(id=TG_ID if chat_type == "private" else -100123, type=chat_type)
    return Update(
        update_id=1,
        message=Message(message_id=10, date=datetime.now(UTC), chat=chat, from_user=_user(language_code), text=text),
    )


def callback(data: str) -> Update:
    msg = Message(message_id=11, date=datetime.now(UTC), chat=Chat(id=TG_ID, type="private"), text="list")
    return Update(update_id=2, callback_query=CallbackQuery(id="cb1", from_user=_user(), chat_instance="ci", message=msg, data=data))


async def feed(env: tuple[Any, RecordingSession, Bot], update: Update) -> RecordingSession:
    dp, session, bot = env
    await dp.feed_update(bot, update)
    return session


async def test_price_in_users_language(env: Any, respx_mock: respx.MockRouter) -> None:
    route = respx_mock.get(f"{API}/quote/AAPL").mock(return_value=httpx.Response(200, json=QUOTE, headers=UZ))
    session = await feed(env, message("/price aapl"))
    assert route.calls.last.request.headers["X-Telegram-Id"] == str(TG_ID)
    [text] = session.sent()
    assert "<b>AAPL</b> · <b>$345.87</b>" in text and "Kunlik oraliq" in text and "2026-12-05 02:00 +05" in text


async def test_price_usage_without_backend_call(env: Any, respx_mock: respx.MockRouter) -> None:
    session = await feed(env, message("/price", language_code="ru"))
    assert session.sent() == ["Укажите тикер, например: <code>/price AAPL</code>"]
    assert not respx_mock.calls


async def test_unlinked_user_gets_link_instructions(env: Any, respx_mock: respx.MockRouter) -> None:
    respx_mock.get(f"{API}/watchlist").mock(return_value=httpx.Response(401, json={"detail": "x", "code": "not_linked"}))
    session = await feed(env, message("/watchlist", language_code="uz"))
    [text] = session.sent()
    assert "hali ulanmagan" in text and "/link" in text


async def test_backend_down_is_friendly(env: Any, respx_mock: respx.MockRouter) -> None:
    respx_mock.get(f"{API}/market").mock(return_value=httpx.Response(503, json={"detail": "Market data provider unavailable"}))
    session = await feed(env, message("/market"))
    assert session.sent() == ["Service temporarily unavailable. Please try again later."]
    respx_mock.get(f"{API}/market").mock(side_effect=httpx.ConnectError("refused"))
    session.calls.clear()
    await feed(env, message("/market"))
    assert session.sent() == ["Service temporarily unavailable. Please try again later."]


async def test_rate_limited(env: Any, respx_mock: respx.MockRouter) -> None:
    respx_mock.get(f"{API}/alerts").mock(return_value=httpx.Response(429, json={"code": "rate_limited"}, headers=UZ))
    session = await feed(env, message("/alerts"))
    assert session.sent() == ["So‘rovlar juda ko‘p, bir daqiqadan so‘ng qayta urinib ko‘ring."]


async def test_groups_and_channels_are_ignored(env: Any, respx_mock: respx.MockRouter) -> None:
    for chat_type in ("group", "supergroup"):
        session = await feed(env, message("/price AAPL", chat_type=chat_type))
        assert session.calls == []
    assert not respx_mock.calls


async def test_start_with_deep_link_code_links(env: Any, respx_mock: respx.MockRouter) -> None:
    route = respx_mock.post(f"{API}/link").mock(
        return_value=httpx.Response(200, json={"display_name": "Alice <3", "language": "en", "timezone": "UTC"},
                                    headers={"X-User-Language": "en"})
    )
    session = await feed(env, message("/start abcd2345"))
    assert route.calls.last.request.content == b'{"code":"ABCD2345","telegram_id":4242,"telegram_username":"a_tg"}'
    [text] = session.sent()
    assert text.startswith("✅ Linked! Hello, <b>Alice &lt;3</b>.")


async def test_plain_start_shows_welcome(env: Any, respx_mock: respx.MockRouter) -> None:
    respx_mock.get(f"{API}/home").mock(return_value=httpx.Response(401, json={"code": "not_linked"}))
    session = await feed(env, message("/start", language_code="ko"))
    [text] = session.sent()
    assert "두 단계로 시작하기" in text and "/link" in text


async def test_alert_parsing_and_creation(env: Any, respx_mock: respx.MockRouter) -> None:
    session = await feed(env, message("/alert AAPL is going up"))
    assert "Examples" in session.sent()[0] and not respx_mock.calls

    create = respx_mock.post(f"{API}/alerts").mock(
        return_value=httpx.Response(201, json=ALERT | {"current_price": None}, headers={"X-User-Language": "en"})
    )
    respx_mock.get(f"{API}/quote/AAPL").mock(return_value=httpx.Response(200, json=QUOTE))
    session.calls.clear()
    await feed(env, message("/alert aapl > 1"))
    assert create.calls.last.request.content == b'{"symbol":"AAPL","condition":"price_above","threshold":"1"}'
    [text] = session.sent()
    assert "Alert set: <b>AAPL at or above $1.00</b>" in text and "$345.87" in text


async def test_alerts_pause_button(env: Any, respx_mock: respx.MockRouter) -> None:
    patch = respx_mock.patch(f"{API}/alerts/{ALERT['id']}").mock(
        return_value=httpx.Response(200, json=ALERT | {"is_active": False})
    )
    respx_mock.get(f"{API}/alerts").mock(return_value=httpx.Response(200, json={"items": []}))
    session = await feed(env, callback(f"al:pause:{ALERT['id']}"))
    assert patch.calls.last.request.content == b'{"is_active":false}'
    edits = [c for c in session.calls if isinstance(c, EditMessageText)]
    answers = [c for c in session.calls if isinstance(c, AnswerCallbackQuery)]
    assert "no active alerts" in edits[0].text
    assert answers[0].text == "⏸ Alert paused."


async def test_unknown_command_gets_hint(env: Any, respx_mock: respx.MockRouter) -> None:
    session = await feed(env, message("/hello there"))
    assert session.sent() == ["I don't know that command. Send /help to see what I can do."]
    assert not respx_mock.calls


async def test_logs_command_only(env: Any, respx_mock: respx.MockRouter, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    respx_mock.post(f"{API}/link").mock(return_value=httpx.Response(400, json={"code": "invalid_code"}))
    await feed(env, message("/link ZZZZ2345"))
    assert "/link from telegram_id=4242" in caplog.text
    assert "ZZZZ2345" not in caplog.text and TOKEN not in caplog.text
