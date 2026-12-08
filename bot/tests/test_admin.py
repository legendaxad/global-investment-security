"""Superadmin commands end to end: a real Dispatcher, Telegram recorded, the backend mocked.

The backend decides who is the superadmin (404 for anyone else) and whether admin is unlocked;
these tests check the bot relays that faithfully and never leaks or logs the unlock code."""

import json
import logging
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
import respx
from aiogram.methods import AnswerCallbackQuery, DeleteMessage, EditMessageReplyMarkup, SendMessage

from app.handlers.admin import parse_invite_args, status_text
from tests.conftest import API, TOKEN
from tests.test_handlers import TG_ID, callback, env, feed, message  # noqa: F401 - fixture

UNKNOWN = "I don't know that command. Send /help to see what I can do."
NOT_FOUND = httpx.Response(404, json={"detail": "Not Found"})
LOCKED_STATE = {"unlocked": False, "seconds_left": 0, "locked_seconds": 0, "method": "totp"}
OPEN_STATE = {"unlocked": True, "seconds_left": 900, "locked_seconds": 0, "method": "totp"}
REQUEST_ID = "6b0f3c1e-0000-4000-8000-0000000000aa"
REQUEST = {"id": REQUEST_ID, "name": "Dana <x>", "email": "dana@example.com", "reason": "Korean stocks",
           "telegram_username": "dana_tg", "has_account": False}
INVITE = {"id": "1f2e3d4c-0000-4000-8000-000000000001", "prefix": "K7QM", "note": "beta", "status": "unused",
          "expires_at": (datetime.now(UTC) + timedelta(days=7)).isoformat(), "code": "K7QM-3XTA-9HWR-PZ4C",
          "link": "https://legendaxad.org/register?invite=K7QM-3XTA-9HWR-PZ4C"}


def sent(session: Any) -> list[str]:
    return [c.text for c in session.calls if isinstance(c, SendMessage)]


# --- everyone but the superadmin: unknown commands ---------------------------------------------


@pytest.mark.parametrize("command", ["/admin", "/status", "/invites", "/requests", "/lock", "/invite 7 x", "/revoke abcdef12"])
async def test_admin_commands_look_unknown_to_others(env: Any, respx_mock: respx.MockRouter, command: str) -> None:
    respx_mock.route(url__startswith=f"{API}/admin/").mock(return_value=NOT_FOUND)
    session = await feed(env, message(command))
    assert sent(session) == [UNKNOWN]


async def test_bad_usage_is_also_unknown_to_others(env: Any, respx_mock: respx.MockRouter) -> None:
    respx_mock.get(f"{API}/admin/state").mock(return_value=NOT_FOUND)
    for command in ("/invite 500", "/revoke x"):
        session = await feed(env, message(command))
        assert sent(session) == [UNKNOWN]
        session.calls.clear()


async def test_buttons_from_others_do_nothing(env: Any, respx_mock: respx.MockRouter) -> None:
    respx_mock.post(f"{API}/admin/requests/{REQUEST_ID}/approve").mock(return_value=NOT_FOUND)
    session = await feed(env, callback(f"adm:ap:{REQUEST_ID}"))
    [answer] = [c for c in session.calls if isinstance(c, AnswerCallbackQuery)]
    assert answer.text is None and not sent(session)


# --- unlock -------------------------------------------------------------------------------------


async def test_unlock_flow_deletes_the_code_and_never_logs_it(
    env: Any, respx_mock: respx.MockRouter, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    respx_mock.get(f"{API}/admin/state").mock(return_value=httpx.Response(200, json=LOCKED_STATE))
    unlock = respx_mock.post(f"{API}/admin/unlock").mock(return_value=httpx.Response(200, json=OPEN_STATE))
    session = await feed(env, message("/admin"))
    assert sent(session) == ["🔐 Send your current 6-digit 2FA code. I delete your message right away."]
    session.calls.clear()

    await feed(env, message("482913"))
    deleted = [c for c in session.calls if isinstance(c, DeleteMessage)]
    assert deleted and deleted[0].message_id == 10
    assert session.calls.index(deleted[0]) == 0  # deleted before anything else happens
    assert json.loads(unlock.calls.last.request.content) == {"secret": "482913"}
    assert sent(session)[0].startswith("🔓 Admin unlocked for 15 min.")
    assert "482913" not in caplog.text and TOKEN not in caplog.text


async def test_without_a_prompt_a_number_is_just_text(env: Any, respx_mock: respx.MockRouter) -> None:
    session = await feed(env, message("482913"))
    assert sent(session) == [UNKNOWN] and not respx_mock.calls


async def test_wrong_code_asks_again_and_lockout_is_reported(env: Any, respx_mock: respx.MockRouter) -> None:
    respx_mock.get(f"{API}/admin/state").mock(return_value=httpx.Response(200, json=LOCKED_STATE))
    unlock = respx_mock.post(f"{API}/admin/unlock")
    unlock.side_effect = [
        httpx.Response(401, json={"detail": "x", "code": "admin_invalid"}),
        httpx.Response(429, json={"detail": "x", "code": "admin_locked"}, headers={"Retry-After": "3600"}),
    ]
    session = await feed(env, message("/admin"))
    session.calls.clear()
    await feed(env, message("000000"))
    assert sent(session) == ["❌ Wrong code. Send it again, or /admin to start over."]
    session.calls.clear()
    await feed(env, message("111111"))  # still expected: the prompt was re-armed
    assert sent(session) == ["⛔ Admin is locked for 60 min after too many wrong codes."]
    assert all(isinstance(c, (SendMessage, DeleteMessage)) for c in session.calls)


async def test_password_mode_asks_for_the_password(env: Any, respx_mock: respx.MockRouter) -> None:
    respx_mock.get(f"{API}/admin/state").mock(return_value=httpx.Response(200, json=LOCKED_STATE | {"method": "password"}))
    session = await feed(env, message("/admin"))
    assert sent(session) == ["🔐 Send the admin password. I delete your message right away."]


async def test_commands_while_locked_say_so(env: Any, respx_mock: respx.MockRouter) -> None:
    respx_mock.get(f"{API}/admin/status").mock(
        return_value=httpx.Response(403, json={"detail": "x", "code": "admin_bot_locked"}))
    session = await feed(env, message("/status"))
    assert sent(session) == ["🔒 Locked. Send /admin to unlock."]


# --- commands -----------------------------------------------------------------------------------


async def test_invite_command(env: Any, respx_mock: respx.MockRouter) -> None:
    create = respx_mock.post(f"{API}/admin/invites").mock(return_value=httpx.Response(201, json=INVITE))
    session = await feed(env, message("/invite 7 for Dana"))
    assert json.loads(create.calls.last.request.content) == {"days": 7, "note": "for Dana"}
    [text] = sent(session)
    assert INVITE["link"] in text and "valid 7 days" in text


def test_parse_invite_args() -> None:
    assert parse_invite_args(None) == (14, None)
    assert parse_invite_args("30") == (30, None)
    assert parse_invite_args("for the team") == (14, "for the team")
    assert parse_invite_args("91") is None and parse_invite_args("0") is None
    assert parse_invite_args("x" * 101) is None


async def test_invites_and_revoke(env: Any, respx_mock: respx.MockRouter) -> None:
    respx_mock.get(f"{API}/admin/invites").mock(return_value=httpx.Response(200, json={"items": [INVITE | {"code": None, "link": None}]}))
    session = await feed(env, message("/invites"))
    [text] = sent(session)
    assert "<code>1f2e3d4c</code> K7QM-…" in text and "3XTA" not in text
    revoke = respx_mock.post(f"{API}/admin/invites/1f2e3d4c/revoke").mock(
        return_value=httpx.Response(200, json=INVITE | {"status": "revoked"}))
    session.calls.clear()
    await feed(env, message("/revoke 1F2E3D4C"))
    assert revoke.called and sent(session) == ["Invite 1f2e3d4c revoked."]


async def test_requests_and_approve_button(env: Any, respx_mock: respx.MockRouter) -> None:
    respx_mock.get(f"{API}/admin/requests").mock(return_value=httpx.Response(200, json={"items": [REQUEST]}))
    session = await feed(env, message("/requests"))
    [msg] = [c for c in session.calls if isinstance(c, SendMessage)]
    assert "<b>Dana &lt;x&gt;</b>" in msg.text and "@dana_tg" in msg.text
    buttons = msg.reply_markup.inline_keyboard[0]
    assert [b.callback_data for b in buttons] == [f"adm:ap:{REQUEST_ID}", f"adm:rj:{REQUEST_ID}"]

    approve = respx_mock.post(f"{API}/admin/requests/{REQUEST_ID}/approve").mock(
        return_value=httpx.Response(200, json={"request": REQUEST | {"status": "approved"}, "invite": INVITE}))
    session.calls.clear()
    await feed(env, callback(f"adm:ap:{REQUEST_ID}"))
    assert approve.called
    texts = sent(session)
    assert any(INVITE["link"] in t and "Forward this message" in t for t in texts)
    assert any(isinstance(c, EditMessageReplyMarkup) for c in session.calls)  # buttons removed


async def test_approve_while_locked_and_twice(env: Any, respx_mock: respx.MockRouter) -> None:
    route = respx_mock.post(f"{API}/admin/requests/{REQUEST_ID}/approve")
    route.side_effect = [
        httpx.Response(403, json={"detail": "x", "code": "admin_bot_locked"}),
        httpx.Response(409, json={"detail": "x", "code": "request_decided"}),
    ]
    session = await feed(env, callback(f"adm:ap:{REQUEST_ID}"))
    [answer] = [c for c in session.calls if isinstance(c, AnswerCallbackQuery)]
    assert answer.text == "🔒 Locked. Send /admin to unlock." and answer.show_alert
    session.calls.clear()
    await feed(env, callback(f"adm:ap:{REQUEST_ID}"))
    [answer] = [c for c in session.calls if isinstance(c, AnswerCallbackQuery)]
    assert answer.text == "Already decided."


async def test_reject_button(env: Any, respx_mock: respx.MockRouter) -> None:
    respx_mock.post(f"{API}/admin/requests/{REQUEST_ID}/reject").mock(
        return_value=httpx.Response(200, json=REQUEST | {"status": "rejected"}))
    session = await feed(env, callback(f"adm:rj:{REQUEST_ID}"))
    assert "❌ Rejected: Dana &lt;x&gt;" in sent(session)


async def test_forged_callback_data_is_ignored(env: Any, respx_mock: respx.MockRouter) -> None:
    session = await feed(env, callback("adm:ap:../../users"))
    assert not respx_mock.calls
    assert [c for c in session.calls if isinstance(c, AnswerCallbackQuery)]


def test_status_text() -> None:
    text = status_text({
        "level": "warn",
        "services": [{"name": "backend", "level": "ok"}, {"name": "bot", "level": "error"}],
        "host": {"level": "ok", "mem_total": 903 * 1048576, "mem_available": 300 * 1048576,
                 "swap_total": 4096 * 1048576, "swap_free": 4000 * 1048576},
        "redis": {"level": "ok", "percent": 12.5},
        "alerts": {"notifications_24h": {"queued": 1, "sent": 9, "failed": 0}},
        "security": {"level": "ok", "failed_logins_24h": 3, "rate_limited_ips": 0},
        "app": {"version": "v1.1.0", "certificate": {"days_left": 80, "level": "ok"},
                "backup": {"age_hours": 5.0, "level": "ok"}},
    })
    assert "✅ backend · ❌ bot" in text and "300 MB free of 903 MB, swap used 96 MB" in text
    assert "failed logins (24 h): 3" in text and "certificate: 80 days left" in text and "v1.1.0" in text


async def test_heartbeat_call(api: Any, respx_mock: respx.MockRouter) -> None:
    route = respx_mock.post(f"{API}/heartbeat").mock(return_value=httpx.Response(204))
    await api.heartbeat("polling")
    assert json.loads(route.calls.last.request.content) == {"mode": "polling"}
    assert "X-Telegram-Id" not in route.calls.last.request.headers
