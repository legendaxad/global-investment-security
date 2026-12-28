"""Superadmin commands: /admin (unlock, then a button panel), /status, /stats, /users, /user, /audit, /broadcast,
/invite, /invites, /revoke, /requests, /lock, the [Approve] [Reject] buttons on access request
messages, and the user action buttons ([Disable] [Enable] [Revoke sessions] [Reset link]).

Actions that change something take two steps, both checked by the backend: the action button
asks the backend to *prepare* it and gets a one-time token; the [Confirm] button sends that
token back. The button's callback data holds only the token, so a forged or replayed callback
does nothing.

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
from datetime import UTC, datetime
from typing import Any

from aiogram import Bot, F, Router
from aiogram.filters import Command, CommandObject
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

from app.api_client import ApiError, ApiResult, BackendClient, ErrorKind
from app.formatting import fmt_time
from app.handlers.common import lang_tz, private_router, telegram_lang
from app.i18n import normalize_language, t
from app.keyboards import NavCb
from app.models import AccessRequestView, AdminInvite, AdminUser, AdminUserDetail, AuditItem, Confirmed, Prepared
from app.ui import header, show

logger = logging.getLogger(__name__)

PROMPT_SECONDS = 120
LATE_SECONDS = 15 * 60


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
        return until >= time.monotonic()

    def late(self, chat_id: int) -> bool:
        """The prompt ran out a short while ago: the next text may still be the secret."""
        until = self._until.get(chat_id)
        if until is None:
            return False
        if until + LATE_SECONDS < time.monotonic():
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
    elif err.code in ADMIN_ERROR_KEYS:
        await message.answer(t(lang, ADMIN_ERROR_KEYS[err.code]))
    else:
        raise err


# Backend error codes of the dashboard commands, and what to say.
ADMIN_ERROR_KEYS = {
    "user_not_found": "adm_user_not_found",
    "confirm_expired": "adm_confirm_expired",
    "cannot_target_self": "adm_not_self",
    "cannot_reset_superadmin": "adm_not_self",
    "cannot_disable_self": "adm_not_self",
    "broadcast_limit": "adm_broadcast_limit",
    "broadcast_too_long": "adm_broadcast_too_long",
}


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
                               commands=t(lang, "adm_commands")), reply_markup=panel_keyboard(lang))
        return
    admin_prompts.start(message.chat.id)
    await message.answer(t(lang, "adm_ask_password" if state.method == "password" else "adm_ask_totp"))


def _is_text(message: Message) -> bool:
    return message.text is not None and not message.text.startswith("/")


async def _code_expected(message: Message, admin_prompts: AdminPrompts) -> bool:
    return _is_text(message) and admin_prompts.pending(message.chat.id)


async def _code_late(message: Message, admin_prompts: AdminPrompts) -> bool:
    return _is_text(message) and admin_prompts.late(message.chat.id)


async def _delete(message: Message, bot: Bot) -> None:
    try:
        await bot.delete_message(message.chat.id, message.message_id)
    except Exception as exc:  # noqa: BLE001 - e.g. older than 48 h; carry on
        logger.warning("could not delete the unlock message: %s", type(exc).__name__)


async def late_code(message: Message, bot: Bot, admin_prompts: AdminPrompts) -> None:
    """Sent after the prompt ran out: it may be the password, so it never becomes a stock search
    or a question to the AI."""
    admin_prompts.clear(message.chat.id)
    await _delete(message, bot)
    await message.answer(t(telegram_lang(message.from_user), "adm_locked"))


async def code(message: Message, bot: Bot, api: BackendClient, admin_prompts: AdminPrompts) -> None:
    """The unlock code or password: delete it first, then check it. Never logged."""
    admin_prompts.clear(message.chat.id)
    secret = (message.text or "").strip()
    await _delete(message, bot)
    try:
        result = await api.admin_unlock(_tg_id(message), secret)
    except ApiError as err:
        await _handle_error(err, message, admin_prompts)
        return
    lang, _ = lang_tz(result, message.from_user)
    await message.answer(t(lang, "adm_unlocked", minutes=max(1, result.data.seconds_left // 60),
                           commands=t(lang, "adm_commands")), reply_markup=panel_keyboard(lang))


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


def _ago(value: object, now: datetime) -> str:
    """'3 min ago' for an ISO time; '?' if there is none."""
    try:
        seconds = (now - datetime.fromisoformat(str(value))).total_seconds()
    except (ValueError, TypeError):
        return "?"
    if seconds < 90:
        return f"{max(int(seconds), 0)} s ago"
    return f"{int(seconds // 60)} min ago" if seconds < 5400 else f"{int(seconds // 3600)} h ago"


def _job_lines(data: dict[str, Any]) -> list[str]:
    """The worker's last runs, provider budgets and their latest errors."""
    now = datetime.now(UTC)
    lines = []
    jobs = (("alert check", (data.get("alerts") or {}).get("last_check")), ("paper fills", (data.get("paper") or {}).get("last_run")))
    ran = [f"{name} {_ago(run.get('at'), now)}" for name, run in jobs if run]
    if ran:
        lines.append("last runs: " + " · ".join(ran))
    for item in (data.get("providers") or {}).get("items", []):
        if not item.get("configured"):
            continue
        line = (f"{ICON.get(item.get('level', 'unknown'), '❔')} {html.escape(str(item['name']))}: "
                f"{item.get('calls_last_minute', 0)}/{item.get('limit_per_minute', '?')} calls a minute")
        error = item.get("last_error")
        if isinstance(error, dict):
            line += f" · last error {_ago(error.get('at'), now)}"
        lines.append(line)
    return lines


def status_text(data: dict[str, Any]) -> str:
    """A short summary for a phone screen (English: it's an operator view)."""
    lines = [f"{ICON.get(data.get('level', 'unknown'), '❔')} <b>Status</b>"]
    names = " · ".join(f"{ICON.get(s['level'], '❔')} {html.escape(s['name'])}" for s in data.get("services", []))
    lines.append(names)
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
    lines += _job_lines(data)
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
    await message.answer(invites_text(lang_tz(result, message.from_user)[0], result.data))


def invites_text(lang: str, items: list[AdminInvite]) -> str:
    if not items:
        return t(lang, "adm_invites_none")
    lines = [t(lang, "adm_invites_title")]
    for item in items:
        expires = item.expires_at.strftime("%Y-%m-%d") if item.expires_at else "∞"
        note = f" · {html.escape(item.note)}" if item.note else ""
        lines.append(f"<code>{item.id[:8]}</code> {html.escape(item.prefix or '????')}-… → {expires}{note}")
    return "\n".join(lines)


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
        if err.code in ("request_decided", "request_not_found") or err.kind == ErrorKind.conflict:
            await callback.answer(plain_text(t(_lang(err, callback), "adm_request_done")), show_alert=True)
            if isinstance(callback.message, Message):
                await callback.message.edit_reply_markup(reply_markup=None)
            return
        await _callback_error(err, callback)


async def _callback_error(err: ApiError, callback: CallbackQuery) -> None:
    """A button press the backend refused: a short popup, never the details."""
    lang = _lang(err, callback)
    if err.status == 404 and err.code is None:
        await callback.answer()  # not the superadmin: like a stale button
    elif err.code == "admin_bot_locked":
        await callback.answer(plain_text(t(lang, "adm_locked")), show_alert=True)
    elif err.code == "admin_locked":
        await callback.answer(plain_text(t(lang, "adm_lockout", minutes=60)), show_alert=True)
    elif err.code in ADMIN_ERROR_KEYS:
        await callback.answer(plain_text(t(lang, ADMIN_ERROR_KEYS[err.code])), show_alert=True)
        if err.code == "confirm_expired" and isinstance(callback.message, Message):
            await callback.message.edit_reply_markup(reply_markup=None)
    else:
        raise err


# --- /stats ----------------------------------------------------------------------------------


async def stats(message: Message, api: BackendClient) -> None:
    try:
        result = await api.admin_stats(_tg_id(message))
    except ApiError as err:
        await _handle_error(err, message)
        return
    await message.answer(result.data.text)  # built (and escaped) by the backend


# --- /users and /user ------------------------------------------------------------------------

UUID_RE = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
ACTIONS = {"d": "disable", "e": "enable", "s": "revoke", "r": "reset"}


def _date(value: datetime | None, tz: str) -> str:
    return fmt_time(value, tz)[:10] if value else "—"


def users_text(lang: str, tz: str, items: list[AdminUser], page: int, pages: int, total: int) -> str:
    lines = [t(lang, "adm_users_title", total=total, page=page, pages=pages)]
    for user in items:
        icon = "✅" if user.is_active else "⛔"
        tg = " · TG" if user.telegram_linked else ""
        star = " ⭐" if user.role == "superadmin" else ""
        lines.append(f"{icon} {html.escape(user.email)}{star} · {html.escape(user.display_name)}{tg} · "
                     f"{t(lang, 'adm_last_login')} {_date(user.last_login_at, tz)}")
    return "\n".join(lines)


def users_keyboard(items: list[AdminUser], page: int, pages: int, lang: str) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    for user in items:
        kb.button(text=user.email[:40], callback_data=f"adm:u:{user.id}")
    nav = []
    if page > 1:
        nav.append(("◀", f"adm:ul:{page - 1}"))
    if page < pages:
        nav.append(("▶", f"adm:ul:{page + 1}"))
    for text, data in nav:
        kb.button(text=text, callback_data=data)
    _panel_button(kb, lang, "menu")
    kb.adjust(*([1] * len(items)), *([len(nav)] if nav else []), 1)
    return kb.as_markup()


async def users(message: Message, command: CommandObject, api: BackendClient) -> None:
    arg = (command.args or "").strip()
    page = int(arg) if arg.isdigit() and 0 < int(arg) <= 10_000 else 1
    try:
        result = await api.admin_users(_tg_id(message), page)
    except ApiError as err:
        await _handle_error(err, message)
        return
    lang, tz = lang_tz(result, message.from_user)
    data = result.data
    await message.answer(users_text(lang, tz, data.items, data.page, data.pages, data.total),
                         reply_markup=users_keyboard(data.items, data.page, data.pages, lang))


async def users_page(callback: CallbackQuery, api: BackendClient) -> None:
    page = int((callback.data or "").rsplit(":", 1)[1])
    try:
        result = await api.admin_users(_tg_id(callback), page)
    except ApiError as err:
        await _callback_error(err, callback)
        return
    lang, tz = lang_tz(result, callback.from_user)
    data = result.data
    if isinstance(callback.message, Message):
        await show(callback, users_text(lang, tz, data.items, data.page, data.pages, data.total),
                   users_keyboard(data.items, data.page, data.pages, lang))
    await callback.answer()


def user_text(lang: str, tz: str, user: AdminUserDetail) -> str:
    yes, no = t(lang, "adm_yes"), t(lang, "adm_no")
    return t(
        lang, "adm_user",
        email=html.escape(user.email), name=html.escape(user.display_name),
        status=t(lang, "adm_active") if user.is_active else t(lang, "adm_disabled"),
        role=html.escape(user.role), created=fmt_time(user.created_at, tz), last_login=fmt_time(user.last_login_at, tz),
        two_fa=yes if user.is_2fa_enabled else no, telegram=yes if user.telegram_linked else no,
        announcements=yes if user.announcements_enabled else no, language=html.escape(user.language),
        sessions=user.active_sessions, alerts=user.alerts, watchlists=user.watchlists,
    )


def user_keyboard(lang: str, user: AdminUserDetail) -> InlineKeyboardMarkup | None:
    if user.role == "superadmin":
        return None  # nothing to do to yourself from here
    kb = InlineKeyboardBuilder()
    if user.is_active:
        kb.button(text=t(lang, "btn_disable"), callback_data=f"adm:ua:d:{user.id}")
    else:
        kb.button(text=t(lang, "btn_enable"), callback_data=f"adm:ua:e:{user.id}")
    kb.button(text=t(lang, "btn_revoke_sessions"), callback_data=f"adm:ua:s:{user.id}")
    kb.button(text=t(lang, "btn_reset_link"), callback_data=f"adm:ua:r:{user.id}")
    kb.adjust(1, 2)
    return kb.as_markup()


async def user(message: Message, command: CommandObject, api: BackendClient) -> None:
    email = (command.args or "").strip()
    try:
        if "@" not in email or len(email) > 320:
            await api.admin_state(_tg_id(message))  # only the superadmin learns the usage
            await message.answer(t(telegram_lang(message.from_user), "adm_user_usage"))
            return
        result = await api.admin_user_lookup(_tg_id(message), email)
    except ApiError as err:
        await _handle_error(err, message)
        return
    lang, tz = lang_tz(result, message.from_user)
    await message.answer(user_text(lang, tz, result.data), reply_markup=user_keyboard(lang, result.data))


async def user_open(callback: CallbackQuery, api: BackendClient) -> None:
    user_id = (callback.data or "").rsplit(":", 1)[1]
    try:
        result = await api.admin_user(_tg_id(callback), user_id)
    except ApiError as err:
        await _callback_error(err, callback)
        return
    lang, tz = lang_tz(result, callback.from_user)
    if isinstance(callback.message, Message):
        await callback.message.answer(user_text(lang, tz, result.data), reply_markup=user_keyboard(lang, result.data))
    await callback.answer()


def confirm_keyboard(lang: str, token: str) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text=t(lang, "btn_confirm"), callback_data=f"adm:cf:{token}")
    kb.button(text=t(lang, "btn_cancel"), callback_data=f"adm:cx:{token}")
    return kb.as_markup()


def prepared_text(lang: str, prepared: Prepared) -> str:
    minutes = max(1, prepared.expires_in // 60)
    if prepared.action == "broadcast":
        return t(lang, "adm_broadcast_preview", count=prepared.recipients or 0, minutes=minutes,
                 text=html.escape(prepared.text or ""))
    return t(lang, f"adm_confirm_{prepared.action}", email=html.escape(prepared.email or ""), minutes=minutes)


async def user_action(callback: CallbackQuery, api: BackendClient) -> None:
    """[Disable] [Enable] [Revoke sessions] [Reset link]: step 1, ask the backend to prepare it."""
    _, _, code, user_id = (callback.data or "").split(":", 3)
    try:
        result = await api.admin_prepare(_tg_id(callback), user_id, ACTIONS[code])
    except ApiError as err:
        await _callback_error(err, callback)
        return
    lang, _ = lang_tz(result, callback.from_user)
    if isinstance(callback.message, Message):
        await callback.message.answer(prepared_text(lang, result.data),
                                      reply_markup=confirm_keyboard(lang, result.data.token))
    await callback.answer()


def confirmed_text(lang: str, tz: str, done: Confirmed) -> str:
    email = html.escape(done.user.email) if done.user else ""
    if done.action == "broadcast":
        return t(lang, "adm_broadcast_queued", count=done.recipients or 0)
    if done.action == "revoke":
        return t(lang, "adm_done_revoke", email=email, count=done.sessions_revoked or 0)
    if done.action == "reset":
        return t(lang, "adm_done_reset", email=email, link=html.escape(done.link or ""),
                 expires=fmt_time(done.expires_at, tz))
    return t(lang, f"adm_done_{done.action}", email=email)


async def confirm(callback: CallbackQuery, api: BackendClient) -> None:
    """[Confirm]: step 2. The backend runs whatever the token was prepared for (once)."""
    token = (callback.data or "").rsplit(":", 1)[1]
    try:
        result = await api.admin_confirm(_tg_id(callback), token)
    except ApiError as err:
        await _callback_error(err, callback)
        return
    lang, tz = lang_tz(result, callback.from_user)
    if isinstance(callback.message, Message):
        await callback.message.edit_text(confirmed_text(lang, tz, result.data))
    await callback.answer()


async def cancel(callback: CallbackQuery, api: BackendClient) -> None:
    token = (callback.data or "").rsplit(":", 1)[1]
    try:
        result = await api.admin_cancel(_tg_id(callback), token)
    except ApiError as err:
        await _callback_error(err, callback)
        return
    if isinstance(callback.message, Message):
        await callback.message.edit_text(t(lang_tz(result, callback.from_user)[0], "cancelled"))
    await callback.answer()


# --- /audit ----------------------------------------------------------------------------------


async def audit(message: Message, api: BackendClient) -> None:
    try:
        result = await api.admin_audit(_tg_id(message), 15)
    except ApiError as err:
        await _handle_error(err, message)
        return
    lang, tz = lang_tz(result, message.from_user)
    await message.answer(audit_text(lang, tz, result.data))


def audit_text(lang: str, tz: str, items: list[AuditItem]) -> str:
    if not items:
        return t(lang, "adm_audit_none")
    lines = [t(lang, "adm_audit_title")]
    for item in items:
        who = f" · {html.escape(item.email)}" if item.email else ""
        ip = f" · {html.escape(item.ip)}" if item.ip else ""
        lines.append(f"<code>{fmt_time(item.created_at, tz)[5:16]}</code> {html.escape(item.event)}{who}{ip}")
    return "\n".join(lines)


# --- the button panel ------------------------------------------------------------------------

PANEL = ("status", "stats", "users", "requests", "invites", "audit")


def _panel_button(kb: InlineKeyboardBuilder, lang: str, view: str) -> None:
    kb.button(text=t(lang, f"adm_btn_{view}"), callback_data=f"adm:p:{view}")


def panel_keyboard(lang: str) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    for view in PANEL:
        _panel_button(kb, lang, view)
    _panel_button(kb, lang, "lock")
    kb.button(text=t(lang, "btn_home"), callback_data=NavCb(page="home"))
    kb.adjust(2)
    return kb.as_markup()


def back_keyboard(lang: str, view: str) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text=t(lang, "btn_refresh"), callback_data=f"adm:p:{view}")
    _panel_button(kb, lang, "menu")
    return kb.as_markup()


async def panel(callback: CallbackQuery, api: BackendClient, admin_prompts: AdminPrompts) -> None:
    """One panel button. The backend checks the person and the unlock on every call, as for commands."""
    view = (callback.data or "").rsplit(":", 1)[1]
    telegram_id = _tg_id(callback)
    result: ApiResult[Any]
    try:
        if view == "menu":
            result = await api.admin_state(telegram_id)
        elif view == "status":
            result = await api.admin_status(telegram_id)
        elif view == "stats":
            result = await api.admin_stats(telegram_id)
        elif view == "users":
            result = await api.admin_users(telegram_id, 1)
        elif view == "requests":
            result = await api.admin_requests(telegram_id)
        elif view == "invites":
            result = await api.admin_invites(telegram_id)
        elif view == "audit":
            result = await api.admin_audit(telegram_id, 15)
        else:
            admin_prompts.clear(telegram_id)
            result = await api.admin_lock(telegram_id)
    except ApiError as err:
        await _callback_error(err, callback)
        return
    lang, tz = lang_tz(result, callback.from_user)
    keyboard = back_keyboard(lang, view)
    if view == "menu":
        if not result.data.unlocked:
            await callback.answer(plain_text(t(lang, "adm_locked")), show_alert=True)
            return
        text = t(lang, "adm_already", minutes=max(1, result.data.seconds_left // 60), commands=t(lang, "adm_commands"))
        keyboard = panel_keyboard(lang)
    elif view == "status":
        text = status_text(result.data)
    elif view == "stats":
        text = result.data.text  # built (and escaped) by the backend
    elif view == "users":
        text = users_text(lang, tz, result.data.items, result.data.page, result.data.pages, result.data.total)
        keyboard = users_keyboard(result.data.items, result.data.page, result.data.pages, lang)
    elif view == "requests":
        count = len(result.data)
        text = header(t(lang, "adm_btn_requests")) + "\n\n" + (
            t(lang, "adm_requests_count", count=count) if count else t(lang, "adm_requests_none"))
    elif view == "invites":
        text = invites_text(lang, result.data)
    elif view == "audit":
        text = audit_text(lang, tz, result.data)
    else:
        await show(callback, t(lang, "adm_lock_done"))
        await callback.answer()
        return
    await show(callback, text, keyboard)
    if view == "requests" and isinstance(callback.message, Message):
        for request in result.data:  # each with its own Approve / Reject
            await callback.message.answer(request_text(lang, request), reply_markup=request_keyboard(request.id, lang))
    await callback.answer()


# --- /broadcast ------------------------------------------------------------------------------


async def broadcast(message: Message, command: CommandObject, api: BackendClient) -> None:
    text = (command.args or "").strip()
    try:
        if not text:
            await api.admin_state(_tg_id(message))
            await message.answer(t(telegram_lang(message.from_user), "adm_broadcast_usage"))
            return
        result = await api.admin_prepare_broadcast(_tg_id(message), text)
    except ApiError as err:
        await _handle_error(err, message)
        return
    lang, _ = lang_tz(result, message.from_user)
    await message.answer(prepared_text(lang, result.data), reply_markup=confirm_keyboard(lang, result.data.token))


def plain_text(text: str) -> str:
    """Callback answers are plain text (no HTML), at most 200 characters."""
    import re

    return html.unescape(re.sub(r"<[^>]+>", "", text))[:200]


def build_router() -> Router:
    router = private_router("admin")
    router.message.register(admin, Command("admin"))
    router.message.register(code, _code_expected)
    router.message.register(late_code, _code_late)
    router.message.register(status, Command("status"))
    router.message.register(invite, Command("invite"))
    router.message.register(invites, Command("invites"))
    router.message.register(revoke, Command("revoke"))
    router.message.register(requests, Command("requests"))
    router.message.register(lock, Command("lock"))
    router.message.register(stats, Command("stats"))
    router.message.register(users, Command("users"))
    router.message.register(user, Command("user"))
    router.message.register(audit, Command("audit"))
    router.message.register(broadcast, Command("broadcast"))
    router.callback_query.register(panel, F.data.regexp(r"^adm:p:(menu|status|stats|users|requests|invites|audit|lock)$"))
    router.callback_query.register(decide, F.data.regexp(r"^adm:(ap|rj):[0-9a-f-]{36}$"))
    router.callback_query.register(users_page, F.data.regexp(r"^adm:ul:[1-9][0-9]{0,4}$"))
    router.callback_query.register(user_open, F.data.regexp(rf"^adm:u:{UUID_RE}$"))
    router.callback_query.register(user_action, F.data.regexp(rf"^adm:ua:[desr]:{UUID_RE}$"))
    router.callback_query.register(confirm, F.data.regexp(r"^adm:cf:[A-Za-z0-9_-]{16}$"))
    router.callback_query.register(cancel, F.data.regexp(r"^adm:cx:[A-Za-z0-9_-]{16}$"))
    return router
