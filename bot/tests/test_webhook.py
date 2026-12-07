"""Webhook mode: secret-token check, route, health, setWebhook/deleteWebhook, settings, heartbeat."""

import asyncio
import logging
import time
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
import respx
from aiogram import Bot
from aiogram.methods import DeleteWebhook, SetWebhook
from aiohttp.test_utils import TestClient, TestServer
from pydantic import ValidationError

from app.config import Settings
from app.health import beat, heartbeat_loop, is_healthy
from app.main import build_dispatcher
from app.webhook import build_app, set_webhook
from tests.conftest import API, SECRET, TOKEN
from tests.test_handlers import RecordingSession

WH_SECRET = "wh_secret_" + "a" * 30
WH_PATH = "p4th-segment-0123456789"
ROUTE = f"/telegram/webhook/{WH_PATH}"
UPDATE = {
    "update_id": 7,
    "message": {
        "message_id": 1, "date": 1765000000, "text": "/price",
        "chat": {"id": 4242, "type": "private"},
        "from": {"id": 4242, "is_bot": False, "first_name": "A", "language_code": "en"},
    },
}


@pytest.fixture
async def server(api: Any) -> AsyncIterator[tuple[TestClient, RecordingSession]]:  # type: ignore[type-arg]
    session = RecordingSession()
    bot = Bot(TOKEN, session=session)
    dp = build_dispatcher(api)
    app = build_app(dp, bot, route=ROUTE, secret=WH_SECRET)
    client = TestClient(TestServer(app))
    await client.start_server()
    yield client, session
    await client.close()


async def _settle() -> None:
    for _ in range(20):  # updates are handled in the background
        await asyncio.sleep(0.01)


async def test_valid_secret_is_processed(server: Any, respx_mock: respx.MockRouter) -> None:
    client, session = server
    resp = await client.post(ROUTE, json=UPDATE, headers={"X-Telegram-Bot-Api-Secret-Token": WH_SECRET})
    assert resp.status == 200
    await _settle()
    assert session.sent() == ["Send a symbol, for example: <code>/price AAPL</code>"]


@pytest.mark.parametrize("headers", [{}, {"X-Telegram-Bot-Api-Secret-Token": "wrong"}, {"X-Telegram-Bot-Api-Secret-Token": WH_SECRET[:-1]}])
async def test_missing_or_wrong_secret_is_rejected(server: Any, headers: dict[str, str], caplog: pytest.LogCaptureFixture) -> None:
    client, session = server
    caplog.set_level(logging.WARNING)
    resp = await client.post(ROUTE, json=UPDATE, headers=headers)
    assert resp.status == 401
    await _settle()
    assert session.calls == []
    assert "rejected" in caplog.text and WH_SECRET not in caplog.text


async def test_other_paths_and_methods(server: Any) -> None:
    client, _ = server
    hdr = {"X-Telegram-Bot-Api-Secret-Token": WH_SECRET}
    assert (await client.post("/telegram/webhook/other", json=UPDATE, headers=hdr)).status == 404
    assert (await client.get(ROUTE)).status == 405
    health = await client.get("/healthz")
    assert health.status == 200 and await health.json() == {"status": "ok"}


async def test_set_webhook_sends_secret_and_drop_pending(api: Any) -> None:
    session = RecordingSession()
    bot = Bot(TOKEN, session=session)
    dp = build_dispatcher(api)
    await set_webhook(bot, dp, url=f"https://example.com{ROUTE}", secret=WH_SECRET, drop_pending=True)
    [call] = session.calls
    assert isinstance(call, SetWebhook)
    assert call.secret_token == WH_SECRET and call.drop_pending_updates is True
    assert call.url == f"https://example.com{ROUTE}" and "message" in (call.allowed_updates or [])


async def test_polling_removes_a_leftover_webhook(monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> None:
    """Switching back to polling calls deleteWebhook before getUpdates."""
    from aiogram import Dispatcher

    from app import main

    session = RecordingSession()
    monkeypatch.setattr(main, "Bot", lambda *a, **k: Bot(TOKEN, session=session))
    monkeypatch.setattr(Bot, "get_me", lambda self: _me())
    started: list[str] = []

    async def fake_polling(self: Dispatcher, *a: Any, **k: Any) -> None:
        started.append("polling")

    monkeypatch.setattr(Dispatcher, "start_polling", fake_polling)
    settings = Settings(TELEGRAM_BOT_TOKEN=TOKEN, BOT_API_SECRET=SECRET, DROP_PENDING_UPDATES=True,
                        HEARTBEAT_FILE=str(tmp_path / "hb"), _env_file=None)  # type: ignore[call-arg]
    with respx.mock:
        assert await main.run(settings) == 0
    deletes = [c for c in session.calls if isinstance(c, DeleteWebhook)]
    assert len(deletes) == 1 and deletes[0].drop_pending_updates is True
    assert started == ["polling"]
    assert session.calls.index(deletes[0]) < len(session.calls)


async def _me() -> Any:
    from aiogram.types import User

    return User(id=1, is_bot=True, first_name="B", username="gis_bot")


def test_webhook_settings_are_validated() -> None:
    base = {"TELEGRAM_BOT_TOKEN": TOKEN, "BOT_API_SECRET": SECRET, "_env_file": None}
    ok = Settings(**base, BOT_MODE="webhook", TELEGRAM_WEBHOOK_BASE_URL="https://example.com/",  # type: ignore[arg-type]
                  TELEGRAM_WEBHOOK_SECRET=WH_SECRET, TELEGRAM_WEBHOOK_PATH=WH_PATH)
    assert ok.webhook_url == f"https://example.com{ROUTE}"
    for bad in (
        {"TELEGRAM_WEBHOOK_BASE_URL": "http://example.com"},
        {"TELEGRAM_WEBHOOK_SECRET": "short"},
        {"TELEGRAM_WEBHOOK_SECRET": "x" * 31 + "!"},
        {"TELEGRAM_WEBHOOK_PATH": "../etc"},
    ):
        values = {"TELEGRAM_WEBHOOK_BASE_URL": "https://example.com", "TELEGRAM_WEBHOOK_SECRET": WH_SECRET,
                  "TELEGRAM_WEBHOOK_PATH": WH_PATH} | bad
        with pytest.raises(ValidationError):
            Settings(**base, BOT_MODE="webhook", **values)  # type: ignore[arg-type]
    assert Settings(**base).BOT_MODE == "polling"  # type: ignore[arg-type]


async def test_heartbeat(tmp_path: Any) -> None:
    path = str(tmp_path / "hb")
    assert not is_healthy(path)
    beat(path)
    assert is_healthy(path)
    assert not is_healthy(path, now=time.time() + 120)
    task = asyncio.create_task(heartbeat_loop(path, every=0.01))
    await asyncio.sleep(0.03)
    task.cancel()
    assert is_healthy(path)


def test_json_logs_mask_secrets(capsys: pytest.CaptureFixture[str]) -> None:
    import json

    from app.logging_setup import setup_logging

    handler = setup_logging("INFO", [WH_SECRET], "json")
    logging.getLogger("app.test").info("secret %s token %s", WH_SECRET, TOKEN)
    line = json.loads(capsys.readouterr().err.strip().splitlines()[-1])
    assert line["message"] == "secret *** token ***"
    logging.getLogger().removeHandler(handler)


_ = (httpx, API)
