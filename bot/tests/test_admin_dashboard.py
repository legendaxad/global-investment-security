"""v1.1.1 superadmin dashboard in the bot: /stats, /users, /user and its action buttons with a
server-side [Confirm], /audit, /broadcast, and everyone's /notify_off and /notify_on.

The backend is mocked: it decides who may do what. These tests check that the bot relays
faithfully, puts only one-time tokens in [Confirm] buttons, escapes what it shows and never
shows a Telegram id or a secret."""

import json
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
import respx
from aiogram.methods import AnswerCallbackQuery, EditMessageText, SendMessage

from tests.conftest import API
from tests.test_admin import NOT_FOUND, UNKNOWN, sent
from tests.test_handlers import TG_ID, callback, env, feed, message  # noqa: F401 - fixture

USER_ID = "0c9f8e7d-0000-4000-8000-0000000000bb"
TOKEN = "t" * 16  # a fake confirm token (16 url-safe characters, like the backend's)
NOW = datetime.now(UTC)
USER = {"id": USER_ID, "email": "eve@example.com", "display_name": "Eve <script>", "created_at": NOW.isoformat(),
        "last_login_at": NOW.isoformat(), "is_2fa_enabled": True, "telegram_linked": True, "role": "user",
        "is_active": True}
DETAIL = USER | {"language": "ru", "timezone": "Asia/Seoul", "announcements_enabled": True, "active_sessions": 2,
                 "alerts": 3, "watchlists": 1}
LOCKED = httpx.Response(403, json={"detail": "x", "code": "admin_bot_locked"})


def sent_markup(session: Any) -> list[Any]:
    return [c.reply_markup for c in session.calls if isinstance(c, SendMessage)]


def answers(session: Any) -> list[AnswerCallbackQuery]:
    return [c for c in session.calls if isinstance(c, AnswerCallbackQuery)]


def edits(session: Any) -> list[str]:
    return [c.text for c in session.calls if isinstance(c, EditMessageText)]


# --- hidden from everyone else -------------------------------------------------------------------


@pytest.mark.parametrize("command", ["/stats", "/users", "/user eve@example.com", "/audit", "/broadcast hello",
                                     "/user", "/broadcast"])
async def test_new_commands_look_unknown_to_others(env: Any, respx_mock: respx.MockRouter, command: str) -> None:
    respx_mock.route(url__startswith=f"{API}/admin/").mock(return_value=NOT_FOUND)
    session = await feed(env, message(command))
    assert sent(session) == [UNKNOWN]


@pytest.mark.parametrize("data", [f"adm:u:{USER_ID}", f"adm:ua:d:{USER_ID}", f"adm:cf:{TOKEN}", f"adm:cx:{TOKEN}",
                                  "adm:ul:2"])
async def test_new_buttons_from_others_do_nothing(env: Any, respx_mock: respx.MockRouter, data: str) -> None:
    respx_mock.route(url__startswith=f"{API}/admin/").mock(return_value=NOT_FOUND)
    session = await feed(env, callback(data))
    [answer] = answers(session)
    assert answer.text is None and not sent(session) and not edits(session)


@pytest.mark.parametrize("data", ["adm:cf:short", "adm:cf:../../users/x", f"adm:ua:x:{USER_ID}", "adm:u:not-a-uuid",
                                  "adm:ul:0", f"adm:cf:{TOKEN}A"])
async def test_malformed_callback_data_never_reaches_the_backend(env: Any, respx_mock: respx.MockRouter, data: str) -> None:
    await feed(env, callback(data))
    assert not respx_mock.calls


async def test_commands_while_locked(env: Any, respx_mock: respx.MockRouter) -> None:
    respx_mock.route(url__startswith=f"{API}/admin/").mock(return_value=LOCKED)
    for command in ("/stats", "/users", "/user eve@example.com", "/audit", "/broadcast hi"):
        session = await feed(env, message(command))
        assert sent(session) == ["🔒 Locked. Send /admin to unlock."], command
        session.calls.clear()


# --- /stats --------------------------------------------------------------------------------------


async def test_stats_sends_the_backends_text(env: Any, respx_mock: respx.MockRouter) -> None:
    respx_mock.get(f"{API}/admin/stats").mock(return_value=httpx.Response(200, json={"text": "📊 <b>Stats</b>", "data": {}}))
    session = await feed(env, message("/stats"))
    assert sent(session) == ["📊 <b>Stats</b>"]


# --- /users and /user ----------------------------------------------------------------------------


async def test_users_list_with_buttons_and_paging(env: Any, respx_mock: respx.MockRouter) -> None:
    route = respx_mock.get(f"{API}/admin/users").mock(
        return_value=httpx.Response(200, json={"items": [USER], "total": 9, "page": 1, "pages": 2}))
    session = await feed(env, message("/users"))
    [text] = sent(session)
    assert "<b>Users</b> (9) · page 1/2" in text and "Eve &lt;script&gt;" in text and "· TG" in text
    [markup] = sent_markup(session)
    data = [b.callback_data for row in markup.inline_keyboard for b in row]
    assert data == [f"adm:u:{USER_ID}", "adm:ul:2", "adm:p:menu"]

    session.calls.clear()
    await feed(env, callback("adm:ul:2"))
    assert route.calls.last.request.url.params["page"] == "2"
    assert edits(session) and "page 1/2" in edits(session)[0]


async def test_user_lookup_posts_the_email_and_shows_actions(env: Any, respx_mock: respx.MockRouter) -> None:
    route = respx_mock.post(f"{API}/admin/users/lookup").mock(return_value=httpx.Response(200, json=DETAIL))
    session = await feed(env, message("/user  Eve@Example.com "))
    assert json.loads(route.calls.last.request.content) == {"email": "Eve@Example.com"}
    assert "eve@example.com" not in str(route.calls.last.request.url)  # never in a URL
    [text] = sent(session)
    assert "<b>eve@example.com</b>" in text and "Eve &lt;script&gt;" in text and "sessions 2" in text
    assert str(TG_ID) not in text
    [markup] = sent_markup(session)
    data = [b.callback_data for row in markup.inline_keyboard for b in row]
    assert data == [f"adm:ua:d:{USER_ID}", f"adm:ua:s:{USER_ID}", f"adm:ua:r:{USER_ID}"]


async def test_disabled_user_offers_enable_and_superadmin_no_buttons(env: Any, respx_mock: respx.MockRouter) -> None:
    respx_mock.get(f"{API}/admin/users/{USER_ID}").mock(
        return_value=httpx.Response(200, json=DETAIL | {"is_active": False}))
    session = await feed(env, callback(f"adm:u:{USER_ID}"))
    [markup] = sent_markup(session)
    assert markup.inline_keyboard[0][0].callback_data == f"adm:ua:e:{USER_ID}"

    respx_mock.get(f"{API}/admin/users/{USER_ID}").mock(
        return_value=httpx.Response(200, json=DETAIL | {"role": "superadmin"}))
    session.calls.clear()
    await feed(env, callback(f"adm:u:{USER_ID}"))
    assert sent_markup(session) == [None]


async def test_user_usage_and_not_found(env: Any, respx_mock: respx.MockRouter) -> None:
    respx_mock.get(f"{API}/admin/state").mock(return_value=httpx.Response(200, json={
        "unlocked": True, "seconds_left": 900, "locked_seconds": 0, "method": "totp"}))
    session = await feed(env, message("/user nobody"))
    assert sent(session) == ["Usage: <code>/user email@example.com</code>"]
    respx_mock.post(f"{API}/admin/users/lookup").mock(
        return_value=httpx.Response(404, json={"detail": "x", "code": "user_not_found"}))
    session.calls.clear()
    await feed(env, message("/user no@example.com"))
    assert sent(session) == ["No account with that email."]


# --- actions: prepare, then confirm with the server's token -------------------------------------


@pytest.mark.parametrize(("code", "action", "question"), [
    ("d", "disable", "Disable <b>eve@example.com</b>?"),
    ("e", "enable", "Enable <b>eve@example.com</b> again?"),
    ("s", "revoke", "Log <b>eve@example.com</b> out of every session?"),
    ("r", "reset", "Make a one-time password reset link for <b>eve@example.com</b>?"),
])
async def test_action_button_asks_to_confirm(
    env: Any, respx_mock: respx.MockRouter, code: str, action: str, question: str
) -> None:
    route = respx_mock.post(f"{API}/admin/users/{USER_ID}/prepare").mock(return_value=httpx.Response(200, json={
        "token": TOKEN, "action": action, "expires_in": 300, "email": "eve@example.com", "display_name": "Eve",
        "is_active": True}))
    session = await feed(env, callback(f"adm:ua:{code}:{USER_ID}"))
    assert json.loads(route.calls.last.request.content) == {"action": action}
    [text] = sent(session)
    assert text.startswith(question) and "(Valid 5 min.)" in text
    [markup] = sent_markup(session)
    assert [b.callback_data for b in markup.inline_keyboard[0]] == [f"adm:cf:{TOKEN}", f"adm:cx:{TOKEN}"]


async def test_confirm_runs_it_and_shows_the_result(env: Any, respx_mock: respx.MockRouter) -> None:
    route = respx_mock.post(f"{API}/admin/confirm/{TOKEN}").mock(return_value=httpx.Response(200, json={
        "action": "disable", "user": DETAIL | {"is_active": False}}))
    session = await feed(env, callback(f"adm:cf:{TOKEN}"))
    assert route.called
    assert edits(session) == ["⛔ Disabled: eve@example.com"]


async def test_reset_link_result(env: Any, respx_mock: respx.MockRouter) -> None:
    link = "https://legendaxad.org/reset-password#token=abc_DEF-123"
    respx_mock.post(f"{API}/admin/confirm/{TOKEN}").mock(return_value=httpx.Response(200, json={
        "action": "reset", "user": DETAIL, "link": link, "expires_at": (NOW + timedelta(hours=24)).isoformat()}))
    session = await feed(env, callback(f"adm:cf:{TOKEN}"))
    [text] = edits(session)
    assert link in text and "single use" in text and "eve@example.com" in text


async def test_expired_confirm_and_cancel(env: Any, respx_mock: respx.MockRouter) -> None:
    respx_mock.post(f"{API}/admin/confirm/{TOKEN}").mock(
        return_value=httpx.Response(410, json={"detail": "x", "code": "confirm_expired"}))
    session = await feed(env, callback(f"adm:cf:{TOKEN}"))
    [answer] = answers(session)
    assert answer.text == "This button has expired. Start again." and answer.show_alert

    cancel = respx_mock.post(f"{API}/admin/confirm/{TOKEN}/cancel").mock(return_value=httpx.Response(204))
    session.calls.clear()
    await feed(env, callback(f"adm:cx:{TOKEN}"))
    assert cancel.called and edits(session) == ["Cancelled."]


async def test_not_on_yourself(env: Any, respx_mock: respx.MockRouter) -> None:
    respx_mock.post(f"{API}/admin/users/{USER_ID}/prepare").mock(
        return_value=httpx.Response(400, json={"detail": "x", "code": "cannot_target_self"}))
    session = await feed(env, callback(f"adm:ua:d:{USER_ID}"))
    [answer] = answers(session)
    assert "superadmin's own account" in (answer.text or "")


# --- /audit ----------------------------------------------------------------------------------------


async def test_audit_lists_events_without_details(env: Any, respx_mock: respx.MockRouter) -> None:
    item = {"id": 9, "event": "login_failed", "created_at": "2026-12-11T00:31:00+00:00", "email": "a<b>@example.com",
            "ip": "203.0.113.9"}
    respx_mock.get(f"{API}/admin/audit").mock(return_value=httpx.Response(200, json={"items": [item]}))
    session = await feed(env, message("/audit"))
    [text] = sent(session)
    assert "login_failed · a&lt;b&gt;@example.com · 203.0.113.9" in text
    assert "<code>12-11 00:31</code>" in text  # UTC: no timezone header from the mock


# --- /broadcast ------------------------------------------------------------------------------------


async def test_broadcast_preview_then_confirm(env: Any, respx_mock: respx.MockRouter) -> None:
    prepare = respx_mock.post(f"{API}/admin/broadcast/prepare").mock(return_value=httpx.Response(200, json={
        "token": TOKEN, "action": "broadcast", "expires_in": 300, "recipients": 42, "text": "Line 1\n<b>x</b>"}))
    session = await feed(env, message("/broadcast Line 1\n<b>x</b>"))
    assert json.loads(prepare.calls.last.request.content) == {"text": "Line 1\n<b>x</b>"}
    [text] = sent(session)
    assert "to 42 people" in text and "Line 1\n&lt;b&gt;x&lt;/b&gt;" in text
    [markup] = sent_markup(session)
    assert markup.inline_keyboard[0][0].callback_data == f"adm:cf:{TOKEN}"

    respx_mock.post(f"{API}/admin/confirm/{TOKEN}").mock(
        return_value=httpx.Response(200, json={"action": "broadcast", "recipients": 42}))
    session.calls.clear()
    await feed(env, callback(f"adm:cf:{TOKEN}"))
    assert edits(session) == ["📢 Queued for 42 people. They're sent over the next minutes."]


async def test_broadcast_limits(env: Any, respx_mock: respx.MockRouter) -> None:
    respx_mock.post(f"{API}/admin/broadcast/prepare").mock(
        return_value=httpx.Response(422, json={"detail": "x", "code": "broadcast_too_long"}))
    session = await feed(env, message("/broadcast " + "x" * 1200))
    assert sent(session) == ["That's too long (at most 1000 characters)."]


# --- everyone: announcements on/off ---------------------------------------------------------------


@pytest.mark.parametrize(("command", "enabled", "reply"), [
    ("/notify_off", False, "🔕 Объявления отключены."),
    ("/notify_on", True, "🔔 Объявления включены."),
])
async def test_notify_off_and_on(env: Any, respx_mock: respx.MockRouter, command: str, enabled: bool, reply: str) -> None:
    route = respx_mock.put(f"{API}/announcements").mock(return_value=httpx.Response(
        200, json={"display_name": "Eve", "language": "ru", "timezone": "Europe/Moscow", "announcements_enabled": enabled},
        headers={"X-User-Language": "ru", "X-User-Timezone": "Europe/Moscow"}))
    session = await feed(env, message(command))
    assert json.loads(route.calls.last.request.content) == {"enabled": enabled}
    assert route.calls.last.request.headers["X-Telegram-Id"] == str(TG_ID)
    [text] = sent(session)
    assert text.startswith(reply)


async def test_notify_off_when_not_linked(env: Any, respx_mock: respx.MockRouter) -> None:
    respx_mock.put(f"{API}/announcements").mock(
        return_value=httpx.Response(401, json={"detail": "x", "code": "not_linked"}))
    session = await feed(env, message("/notify_off"))
    [text] = sent(session)
    assert "isn't linked yet" in text
