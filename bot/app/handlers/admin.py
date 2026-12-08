"""Superadmin commands: /admin (unlock), /status, /invite, /invites, /revoke, /requests, /lock,
and the [Approve] [Reject] buttons on access request messages.

Who may use them is decided by the backend, on every call: only the superadmin's linked
telegram_id, and (except /admin and /lock) only while unlocked. For anyone else the backend
answers 404 and these commands look exactly like unknown commands. Button presses are checked
the same way, so forged callback data does nothing.

Unlocking: /admin -> "send your code" -> the next text message from that chat is the TOTP code
(or the admin password, ADMIN_BOT_UNLOCK=password). That message is deleted at once
(deleteMessage), before the backend is asked, and its content is never logged. The bot keeps
only "this chat is expected to send a code" in memory for 2 minutes; the unlock itself (15
minutes) and the lockout (3 wrong codes -> 1 hour) are kept by the backend.
"""

import html
import logging
import time
from datetime import datetime
from typing import Any

from aiogram import Bot, F, Router
from aiogram.filters import Command, CommandObject
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

from app.api_client import ApiError, ApiResult, BackendClient, ErrorKind
from app.handlers.common import lang_tz, private_router, telegram_lang
from app.i18n import normalize_language, t
from app.models import AccessRequestView, AdminInvite

logger = logging.getLogger(__name__)

PROMPT_SECONDS = 120


class AdminPrompts:
    """Chats that were just asked for the unlock code (in memory, 2 minutes)."""

    def __init__(self) -> None:
        self._until: dict[int, float] = {}

    def start(self, chat_id: int) -> None:
        self._until[chat_id] = time.monotonic() + PROMPT_SECONDS

    def pending(self, chat_id: int) -> bool:
        until = self._until.get(chat_id)
        if until is None:
            return False
        if until < time.monotonic():
            del self._until[chat_id]
            return False
        return True

    def clear(self, chat_id: int) -> None:
        self._until.pop(chat_id, None)


def _lang(err_or_result: ApiError | ApiResult[Any], message: Message | CallbackQuery) -> str:
    prefs = err_or_result.prefs
    return normalize_language(prefs.language) if prefs else telegram_lang(message.from_user)


async def _unknown(message: Message) -> None:
    """Exactly what the fallback handler says for an unknown command."""
    await message.answer(t(telegram_lang(message.from_user), "unknown"))


async def _handle_error(err: ApiError, message: Message, prompts: AdminPrompts | None = None) -> None:
    """Admin errors with their own reply; anything else goes to the normal error handler."""
    if err.status == 404 and err.code is None:
        await _unknown(message)  # not the superadmin
        return
    lang = _lang(err, message)
    if err.code == "admin_locked":
        await message.answer(t(lang, "adm_lockout", minutes=60))
    elif err.code == "admin_bot_locked":
        await message.answer(t(lang, "adm_locked"))
    elif err.code == "admin_invalid":
        if prompts is not None:
            prompts.start(message.chat.id)  # let them try again (the backend counts the failures)
        await message.answer(t(lang, "adm_wrong"))
    elif err.code == "2fa_required":
        await message.answer(t(lang, "adm_need_2fa"))
    elif err.code == "admin_password_not_set":
        await message.answer(t(lang, "adm_need_password"))
    elif err.code == "invite_not_found" or err.code == "invite_not_unused":
        await message.answer(t(lang, "adm_invite_gone"))
    else:
        raise err


def _tg_id(message: Message | CallbackQuery) -> int:
    assert message.from_user is not None
    return message.from_user.id


# --- /admin and the code ---------------------------------------------------------------------


async def admin(message: Message, api: BackendClient, admin_prompts: AdminPrompts) -> None:
    try:
        result = await api.admin_state(_tg_id(message))
    except ApiError as err:
        await _handle_error(err, message)
        return
    lang, _ = lang_tz(result, message.from_user)
    state = result.data
    if state.locked_seconds > 0:
        await message.answer(t(lang, "adm_lockout", minutes=max(1, state.locked_seconds // 60)))
        return
    if state.unlocked:
        await message.answer(t(lang, "adm_already", minutes=max(1, state.seconds_left // 60),
                               commands=t(lang, "adm_commands")))
        return
    admin_prompts.start(message.chat.id)
    await message.answer(t(lang, "adm_ask_password" if state.method == "password" else "adm_ask_totp"))


async def _code_expected(message: Message, admin_prompts: AdminPrompts) -> bool:
    return message.text is not None and not message.text.startswith("/") and admin_prompts.pending(message.chat.id)


async def code(message: Message, bot: Bot, api: BackendClient, admin_prompts: AdminPrompts) -> None:
    """The unlock code or password: delete it first, then check it. Never logged."""
    admin_prompts.clear(message.chat.id)
    secret = (message.text or "").strip()
    try:
        await bot.delete_message(message.chat.id, message.message_id)
    except Exception as exc:  # noqa: BLE001 - e.g. older than 48 h; carry on, it's still checked
        logger.warning("could not delete the unlock message: %s", type(exc).__name__)
    try:
        result = await api.admin_unlock(_tg_id(message), secret)
    except ApiError as err:
        await _handle_error(err, message, admin_prompts)
        return
    lang, _ = lang_tz(result, message.from_user)
    await message.answer(t(lang, "adm_unlocked", minutes=max(1, result.data.seconds_left // 60),
                           commands=t(lang, "adm_commands")))


async def lock(message: Message, api: BackendClient, admin_prompts: AdminPrompts) -> None:
    admin_prompts.clear(message.chat.id)
    try:
        result = await api.admin_lock(_tg_id(message))
    except ApiError as err:
        await _handle_error(err, message)
        return
    await message.answer(t(lang_tz(result, message.from_user)[0], "adm_lock_done"))


# --- /status ---------------------------------------------------------------------------------

ICON = {"ok": "✅", "warn": "⚠️", "error": "❌", "unknown": "❔"}


def _mb(value: object) -> str:
    return f"{int(value) // 1048576} MB" if isinstance(value, (int, float)) else "?"


def status_text(data: dict[str, Any]) -> str:
    """A short summary for a phone screen (English: it's an operator view)."""
    lines = [f"{ICON.get(data.get('level', 'unknown'), '❔')} <b>Status</b>"]
    services = " · ".join(f"{ICON.get(s['level'], '❔')} {html.escape(s['name'])}" for s in data.get("services", []))
    lines.append(services)
    host = data.get("host") or {}
    if host.get("mem_total"):
        swap_used = (host.get("swap_total") or 0) - (host.get("swap_free") or 0)
        lines.append(f"{ICON.get(host.get('level', 'unknown'))} memory: {_mb(host.get('mem_available'))} free of "
                     f"{_mb(host.get('mem_total'))}, swap used {_mb(swap_used)}")
    redis = data.get("redis") or {}
    if redis.get("percent") is not None:
        lines.append(f"{ICON.get(redis.get('level', 'unknown'))} redis: {redis['percent']}% of maxmemory")
    notes = (data.get("alerts") or {}).get("notifications_24h") or {}
    lines.append(f"queue: {notes.get('queued', 0)} queued · {notes.get('sent', 0)} sent · "
                 f"{notes.get('failed', 0)} failed (24 h)")
    security = data.get("security") or {}
    lines.append(f"{ICON.get(security.get('level', 'unknown'))} failed logins (24 h): {security.get('failed_logins_24h', 0)}"
                 f" · rate-limited IPs: {security.get('rate_limited_ips', 0)}")
    app = data.get("app") or {}
    cert = app.get("certificate")
    if cert and cert.get("days_left") is not None:
        lines.append(f"{ICON.get(cert.get('level', 'unknown'))} certificate: {cert['days_left']} days left")
    backup = app.get("backup")
    if backup:
        age = backup.get("age_hours")
        lines.append(f"{ICON.get(backup.get('level', 'unknown'))} backup: "
                     + (f"{age} h ago" if age is not None else "none recorded"))
    lines.append(f"version {html.escape(str(app.get('version', '?')))}")
    return "\n".join(lines)


async def status(message: Message, api: BackendClient) -> None:
    try:
        result = await api.admin_status(_tg_id(message))
    except ApiError as err:
        await _handle_error(err, message)
        return
    await message.answer(status_text(result.data))


# --- invites ---------------------------------------------------------------------------------


def parse_invite_args(args: str | None) -> tuple[int | None, str | None] | None:
    """'' -> (14, None); '7 for Dana' -> (7, 'for Dana'); 'for Dana' -> (14, 'for Dana'). None = bad."""
    days: int | None = 14
    note = (args or "").strip()
    first, _, rest = note.partition(" ")
    if first.isdigit():
        days = int(first)
        note = rest.strip()
        if not 1 <= days <= 90:
            return None
    if len(note) > 100:
        return None
    return days, note or None


def _expiry(lang: str, invite: AdminInvite) -> str:
    if invite.expires_at is None:
        return t(lang, "adm_no_expiry")
    days = max(1, round((invite.expires_at - datetime.now(invite.expires_at.tzinfo)).total_seconds() / 86400))
    return t(lang, "adm_expires_days", days=days)


async def invite(message: Message, command: CommandObject, api: BackendClient) -> None:
    parsed = parse_invite_args(command.args)
    try:
        if parsed is None:
            await api.admin_state(_tg_id(message))  # only the superadmin learns the usage
            await message.answer(t(telegram_lang(message.from_user), "adm_invite_usage"))
            return
        result = await api.admin_create_invite(_tg_id(message), parsed[0], parsed[1])
    except ApiError as err:
        await _handle_error(err, message)
        return
    lang, _ = lang_tz(result, message.from_user)
    await message.answer(t(lang, "adm_invite_created", expiry=_expiry(lang, result.data),
                           link=html.escape(result.data.link or "")))


async def invites(message: Message, api: BackendClient) -> None:
    try:
        result = await api.admin_invites(_tg_id(message))
    except ApiError as err:
        await _handle_error(err, message)
        return
    lang, _ = lang_tz(result, message.from_user)
    if not result.data:
        await message.answer(t(lang, "adm_invites_none"))
        return
    lines = [t(lang, "adm_invites_title")]
    for item in result.data:
        expires = item.expires_at.strftime("%Y-%m-%d") if item.expires_at else "∞"
        note = f" · {html.escape(item.note)}" if item.note else ""
        lines.append(f"<code>{item.id[:8]}</code> {html.escape(item.prefix or '????')}-… → {expires}{note}")
    await message.answer("\n".join(lines))


async def revoke(message: Message, command: CommandObject, api: BackendClient) -> None:
    ref = (command.args or "").strip().lower()
    try:
        if len(ref) < 6 or not all(c in "0123456789abcdef-" for c in ref):
            await api.admin_state(_tg_id(message))
            await message.answer(t(telegram_lang(message.from_user), "adm_revoke_usage"))
            return
        result = await api.admin_revoke_invite(_tg_id(message), ref)
    except ApiError as err:
        if err.status == 404 and err.code == "invite_not_found":
            await message.answer(t(_lang(err, message), "adm_invite_gone"))
            return
        await _handle_error(err, message)
        return
    await message.answer(t(lang_tz(result, message.from_user)[0], "adm_revoked", id=html.escape(result.data.id[:8])))


# --- access requests -------------------------------------------------------------------------


def request_keyboard(request_id: str, lang: str) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text=t(lang, "btn_approve"), callback_data=f"adm:ap:{request_id}")
    kb.button(text=t(lang, "btn_reject"), callback_data=f"adm:rj:{request_id}")
    return kb.as_markup()


def request_text(lang: str, request: AccessRequestView) -> str:
    tg = f" · @{html.escape(request.telegram_username)}" if request.telegram_username else ""
    return t(lang, "adm_request", name=html.escape(request.name), email=html.escape(request.email), tg=tg,
             account=t(lang, "adm_has_account") if request.has_account else "", reason=html.escape(request.reason))


async def requests(message: Message, api: BackendClient) -> None:
    try:
        result = await api.admin_requests(_tg_id(message))
    except ApiError as err:
        await _handle_error(err, message)
        return
    lang, _ = lang_tz(result, message.from_user)
    if not result.data:
        await message.answer(t(lang, "adm_requests_none"))
        return
    for request in result.data:
        await message.answer(request_text(lang, request), reply_markup=request_keyboard(request.id, lang))


async def decide(callback: CallbackQuery, bot: Bot, api: BackendClient) -> None:
    """[Approve] / [Reject]. The backend re-checks who pressed it and whether admin is unlocked."""
    _, action, request_id = (callback.data or "").split(":", 2)
    telegram_id = _tg_id(callback)
    try:
        if action == "ap":
            approved = await api.admin_approve(telegram_id, request_id)
            lang, _ = lang_tz(approved, callback.from_user)
            name = html.escape(approved.data.request.name)
            await callback.answer(plain_text(t(lang, "adm_approved", name=name)))
            if isinstance(callback.message, Message):
                await callback.message.edit_reply_markup(reply_markup=None)
                await callback.message.answer(t(lang, "adm_approved", name=name))
            await bot.send_message(telegram_id, t(lang, "adm_approved_link", name=name,
                                                  link=html.escape(approved.data.invite.link or "")))
        elif action == "rj":
            rejected = await api.admin_reject(telegram_id, request_id)
            lang, _ = lang_tz(rejected, callback.from_user)
            name = html.escape(rejected.data.name)
            await callback.answer(plain_text(t(lang, "adm_rejected", name=name)))
            if isinstance(callback.message, Message):
                await callback.message.edit_reply_markup(reply_markup=None)
                await callback.message.answer(t(lang, "adm_rejected", name=name))
        else:
            await callback.answer()
    except ApiError as err:
        lang = _lang(err, callback)
        if err.status == 404 and err.code is None:
            await callback.answer()  # not the superadmin: like a stale button
        elif err.code == "admin_bot_locked":
            await callback.answer(plain_text(t(lang, "adm_locked")), show_alert=True)
        elif err.code == "admin_locked":
            await callback.answer(plain_text(t(lang, "adm_lockout", minutes=60)), show_alert=True)
        elif err.code in ("request_decided", "request_not_found") or err.kind == ErrorKind.conflict:
            await callback.answer(plain_text(t(lang, "adm_request_done")), show_alert=True)
            if isinstance(callback.message, Message):
                await callback.message.edit_reply_markup(reply_markup=None)
        else:
            raise


def plain_text(text: str) -> str:
    """Callback answers are plain text (no HTML), at most 200 characters."""
    import re

    return html.unescape(re.sub(r"<[^>]+>", "", text))[:200]


def build_router() -> Router:
    router = private_router("admin")
    router.message.register(admin, Command("admin"))
    router.message.register(code, _code_expected)
    router.message.register(status, Command("status"))
    router.message.register(invite, Command("invite"))
    router.message.register(invites, Command("invites"))
    router.message.register(revoke, Command("revoke"))
    router.message.register(requests, Command("requests"))
    router.message.register(lock, Command("lock"))
    router.callback_query.register(decide, F.data.regexp(r"^adm:(ap|rj):[0-9a-f-]{36}$"))
    return router
