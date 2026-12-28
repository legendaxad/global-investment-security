"""Typed httpx client for the backend's internal Telegram API (/api/v1/internal/telegram).

Every request carries X-Bot-Secret; user-scoped ones also X-Telegram-Id. The backend
answers with X-User-Language / X-User-Timezone, which the bot uses to format replies.

All failures become ApiError with a `kind`; handlers never see raw responses, and users
never see raw error text: the error handler turns `ApiError.message_key` into a
translated message.
"""

import logging
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Generic, TypeVar
from urllib.parse import quote as urlquote

import httpx
from pydantic import BaseModel, TypeAdapter, ValidationError

from app.models import (
    AccessRequestView,
    Activity,
    AddedStock,
    AdminInvite,
    AdminState,
    AdminUserDetail,
    Alert,
    ApprovedRequest,
    AssistantReply,
    AuditItem,
    BotSettings,
    CalendarView,
    Condition,
    Confirmed,
    ForgotLink,
    Home,
    LinkedUser,
    Movers,
    NewsItem,
    Overview,
    PaperConfirmed,
    PaperOrder,
    PaperPortfolio,
    PaperPrepared,
    Prepared,
    Quote,
    Stats,
    StockCard,
    SymbolMatch,
    UsersPage,
    Watchlist,
)

logger = logging.getLogger(__name__)

PREFIX = "/api/v1/internal/telegram"
T = TypeVar("T")

# Backend error codes that have their own translated message.
KNOWN_CODES = {
    "not_linked",
    "rate_limited",
    "invalid_code",
    "already_linked",
    "symbol_not_found",
    "already_in_watchlist",
    "watchlist_full",
    "not_in_watchlist",
    "alert_limit",
    "alert_not_found",
    "invalid_threshold",
    # paper trading (v1.2.0)
    "paper_disabled",
    "paper_us_only",
    "paper_bad_qty",
    "paper_no_quote",
    "paper_daily_limit",
    "paper_pending_limit",
    "paper_position_limit",
    "paper_insufficient_cash",
    "paper_insufficient_shares",
    "paper_order_not_found",
    "paper_order_not_pending",
    "paper_reset_limit",
    "paper_conflict",
    "confirm_expired",
    "cannot_reset_superadmin",
    # AI assistant
    "assistant_disabled",
    "assistant_rate_limited",
    "assistant_daily_limit",
    "assistant_timeout",
    "assistant_busy",
    "assistant_unavailable",
    "assistant_bad_message",
}

# The backend answers a question within 100 s (AI_CHAT_DEADLINE_SECONDS); wait a little longer.
ASSISTANT_TIMEOUT_SECONDS = 110.0


class ErrorKind(StrEnum):
    not_linked = "not_linked"
    rate_limited = "rate_limited"
    unavailable = "unavailable"
    not_found = "not_found"
    conflict = "conflict"
    invalid = "invalid"
    unknown = "unknown"


@dataclass(frozen=True)
class UserPrefs:
    language: str = "en"
    timezone: str = "UTC"


@dataclass(frozen=True)
class ApiResult(Generic[T]):
    data: T
    prefs: UserPrefs | None


class ApiError(Exception):
    """A backend call failed. `message_key` is the i18n key to show the user."""

    def __init__(
        self, kind: ErrorKind, *, status: int | None = None, code: str | None = None, prefs: UserPrefs | None = None
    ) -> None:
        super().__init__(f"{kind} (status={status}, code={code})")
        self.kind = kind
        self.status = status
        self.code = code
        self.prefs = prefs

    @property
    def message_key(self) -> str:
        if self.code in KNOWN_CODES:
            return f"err_{self.code}"
        return {
            ErrorKind.not_linked: "err_not_linked",
            ErrorKind.rate_limited: "err_rate_limited",
            ErrorKind.unavailable: "err_unavailable",
            ErrorKind.not_found: "err_not_found",
            ErrorKind.invalid: "err_invalid",
        }.get(self.kind, "err_generic")


def _prefs(response: httpx.Response) -> UserPrefs | None:
    language = response.headers.get("X-User-Language")
    if not language:
        return None
    return UserPrefs(language=language, timezone=response.headers.get("X-User-Timezone") or "UTC")


def _error_for(response: httpx.Response) -> ApiError:
    status = response.status_code
    try:
        body = response.json()
        code = body.get("code") if isinstance(body, dict) else None
    except ValueError:
        code = None
    prefs = _prefs(response)
    if status == 401 and code == "not_linked":
        kind = ErrorKind.not_linked
    elif status in (401, 403) and code is not None and (code.startswith("admin_") or code == "2fa_required"):
        kind = ErrorKind.invalid  # the superadmin's own state (locked, wrong code), not our secret
    elif status in (401, 403):
        # Our secret was rejected: a deployment problem, not the user's. Don't leak details.
        logger.error("backend rejected the bot secret (HTTP %s); check BOT_API_SECRET", status)
        kind = ErrorKind.unavailable
    elif status == 429:
        kind = ErrorKind.rate_limited
    elif status == 404:
        kind = ErrorKind.not_found
    elif status == 409:
        kind = ErrorKind.conflict
    elif status in (400, 422):
        kind = ErrorKind.invalid
    elif status >= 500:
        kind = ErrorKind.unavailable
    else:
        kind = ErrorKind.unknown
    return ApiError(kind, status=status, code=code, prefs=prefs)


class BackendClient:
    def __init__(
        self,
        base_url: str,
        secret: str,
        *,
        timeout: float = 20.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._client = httpx.AsyncClient(
            base_url=base_url.rstrip("/") + PREFIX,
            headers={"X-Bot-Secret": secret},
            timeout=timeout,
            transport=transport,
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def _request(
        self,
        method: str,
        path: str,
        *,
        endpoint: str,
        telegram_id: int | None = None,
        json: Any = None,
        params: dict[str, Any] | None = None,
        timeout: float | None = None,
    ) -> tuple[httpx.Response, UserPrefs | None]:
        headers = {"X-Telegram-Id": str(telegram_id)} if telegram_id is not None else None
        try:
            response = await self._client.request(
                method, path, headers=headers, json=json, params=params,
                timeout=httpx.USE_CLIENT_DEFAULT if timeout is None else timeout,
            )
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            logger.warning("backend %s failed: %s", endpoint, type(exc).__name__)
            raise ApiError(ErrorKind.unavailable) from exc
        # Log the endpoint name, never the path (it can hold a symbol the user typed).
        logger.debug("backend %s -> %s", endpoint, response.status_code)
        if response.status_code >= 400:
            raise _error_for(response)
        return response, _prefs(response)

    async def _get(self, model: type[T] | TypeAdapter[T], method: str, path: str, **kwargs: Any) -> ApiResult[T]:
        response, prefs = await self._request(method, path, **kwargs)
        try:
            if isinstance(model, TypeAdapter):
                data = model.validate_json(response.content)
            else:
                data = model.model_validate_json(response.content)  # type: ignore[attr-defined]
        except (ValidationError, ValueError) as exc:
            logger.error("backend %s returned an unexpected body", kwargs.get("endpoint"))
            raise ApiError(ErrorKind.unavailable, status=response.status_code) from exc
        return ApiResult(data, prefs)

    async def _send(self, method: str, path: str, **kwargs: Any) -> ApiResult[None]:
        _, prefs = await self._request(method, path, **kwargs)
        return ApiResult(None, prefs)

    # --- linking ---------------------------------------------------------------------------

    async def link(self, code: str, telegram_id: int, username: str | None) -> ApiResult[LinkedUser]:
        body = {"code": code, "telegram_id": telegram_id, "telegram_username": username}
        return await self._get(LinkedUser, "POST", "/link", endpoint="link", json=body)

    async def unlink(self, telegram_id: int) -> ApiResult[None]:
        return await self._send("POST", "/unlink", endpoint="unlink", json={"telegram_id": telegram_id})

    async def me(self, telegram_id: int) -> ApiResult[LinkedUser]:
        return await self._get(LinkedUser, "GET", "/me", endpoint="me", telegram_id=telegram_id)

    async def set_language(self, telegram_id: int, language: str) -> ApiResult[LinkedUser]:
        return await self._get(
            LinkedUser, "PUT", "/language", endpoint="language", telegram_id=telegram_id, json={"language": language}
        )

    async def set_announcements(self, telegram_id: int, enabled: bool) -> ApiResult[LinkedUser]:
        return await self._get(LinkedUser, "PUT", "/announcements", endpoint="announcements",
                               telegram_id=telegram_id, json={"enabled": enabled})

    async def site_url(self) -> str:
        """The website's address (no user needed)."""
        response, _ = await self._request("GET", "/config", endpoint="config")
        try:
            return str(response.json()["site_url"])
        except (ValueError, KeyError, TypeError) as exc:
            raise ApiError(ErrorKind.unavailable, status=response.status_code) from exc

    # --- screens: one call each --------------------------------------------------------------

    async def home(self, telegram_id: int) -> ApiResult[Home]:
        return await self._get(Home, "GET", "/home", endpoint="home", telegram_id=telegram_id)

    async def search(self, telegram_id: int, query: str) -> ApiResult[list[SymbolMatch]]:
        result = await self._get(_SearchBody, "POST", "/search", endpoint="search", telegram_id=telegram_id,
                                 json={"query": query})
        return ApiResult(result.data.results, result.prefs)

    async def stock(self, telegram_id: int, symbol: str) -> ApiResult[StockCard]:
        return await self._get(StockCard, "GET", f"/stock/{urlquote(symbol, safe='')}", endpoint="stock",
                               telegram_id=telegram_id)

    async def movers(self, telegram_id: int) -> ApiResult[Movers]:
        return await self._get(Movers, "GET", "/movers", endpoint="movers", telegram_id=telegram_id)

    async def news(self, telegram_id: int, symbol: str | None = None) -> ApiResult[list[NewsItem]]:
        path = f"/news/{urlquote(symbol, safe='')}" if symbol else "/news"
        result = await self._get(_NewsBody, "GET", path, endpoint="news", telegram_id=telegram_id)
        return ApiResult(result.data.items, result.prefs)

    async def calendar(self, telegram_id: int) -> ApiResult[CalendarView]:
        return await self._get(CalendarView, "GET", "/calendar", endpoint="calendar", telegram_id=telegram_id)

    async def activity(self, telegram_id: int) -> ApiResult[Activity]:
        return await self._get(Activity, "GET", "/activity", endpoint="activity", telegram_id=telegram_id)

    async def settings(self, telegram_id: int) -> ApiResult[BotSettings]:
        return await self._get(BotSettings, "GET", "/settings", endpoint="settings", telegram_id=telegram_id)

    async def update_settings(self, telegram_id: int, **changes: Any) -> ApiResult[BotSettings]:
        return await self._get(BotSettings, "PATCH", "/settings", endpoint="settings_update",
                               telegram_id=telegram_id, json=changes)

    async def ask(self, telegram_id: int, question: str, history: list[dict[str, str]]) -> ApiResult[AssistantReply]:
        """One question to the AI assistant. The question is only in the body and never logged."""
        return await self._get(AssistantReply, "POST", "/assistant", endpoint="assistant", telegram_id=telegram_id,
                               json={"message": question, "history": history}, timeout=ASSISTANT_TIMEOUT_SECONDS)

    # --- market data -----------------------------------------------------------------------

    async def quote(self, telegram_id: int, symbol: str) -> ApiResult[Quote]:
        return await self._get(
            Quote, "GET", f"/quote/{urlquote(symbol, safe='')}", endpoint="quote", telegram_id=telegram_id
        )

    async def market(self, telegram_id: int) -> ApiResult[Overview]:
        return await self._get(Overview, "GET", "/market", endpoint="market", telegram_id=telegram_id)

    # --- watchlist -------------------------------------------------------------------------

    async def watchlist(self, telegram_id: int) -> ApiResult[Watchlist]:
        return await self._get(Watchlist, "GET", "/watchlist", endpoint="watchlist", telegram_id=telegram_id)

    async def add_to_watchlist(self, telegram_id: int, symbol: str) -> ApiResult[AddedStock]:
        return await self._get(
            AddedStock, "POST", "/watchlist/items", endpoint="watchlist_add", telegram_id=telegram_id,
            json={"symbol": symbol},
        )

    async def remove_from_watchlist(self, telegram_id: int, symbol: str) -> ApiResult[None]:
        return await self._send(
            "DELETE", f"/watchlist/items/{urlquote(symbol, safe='')}", endpoint="watchlist_remove",
            telegram_id=telegram_id,
        )

    # --- alerts ----------------------------------------------------------------------------

    async def alerts(self, telegram_id: int, *, active: bool | None = True) -> ApiResult[list[Alert]]:
        params = {"active": str(active).lower()} if active is not None else None
        result = await self._get(_AlertsBody, "GET", "/alerts", endpoint="alerts", telegram_id=telegram_id, params=params)
        return ApiResult(result.data.items, result.prefs)

    async def create_alert(
        self, telegram_id: int, symbol: str, condition: Condition, threshold: str
    ) -> ApiResult[Alert]:
        body = {"symbol": symbol, "condition": condition, "threshold": threshold}
        return await self._get(Alert, "POST", "/alerts", endpoint="alert_create", telegram_id=telegram_id, json=body)

    async def set_alert_active(self, telegram_id: int, alert_id: str, active: bool) -> ApiResult[Alert]:
        return await self._get(
            Alert, "PATCH", f"/alerts/{urlquote(alert_id, safe='')}", endpoint="alert_update",
            telegram_id=telegram_id, json={"is_active": active},
        )

    async def delete_alert(self, telegram_id: int, alert_id: str) -> ApiResult[None]:
        return await self._send(
            "DELETE", f"/alerts/{urlquote(alert_id, safe='')}", endpoint="alert_delete", telegram_id=telegram_id
        )

    # --- paper trading (virtual money only) --------------------------------------------------

    async def paper_portfolio(self, telegram_id: int) -> ApiResult[PaperPortfolio]:
        return await self._get(PaperPortfolio, "GET", "/paper/portfolio", endpoint="paper_portfolio",
                               telegram_id=telegram_id)

    async def paper_prepare_order(self, telegram_id: int, symbol: str, side: str, qty: int) -> ApiResult[PaperPrepared]:
        return await self._get(PaperPrepared, "POST", "/paper/orders/prepare", endpoint="paper_prepare_order",
                               telegram_id=telegram_id, json={"symbol": symbol, "side": side, "qty": qty})

    async def paper_prepare_reset(self, telegram_id: int) -> ApiResult[PaperPrepared]:
        return await self._get(PaperPrepared, "POST", "/paper/reset/prepare", endpoint="paper_prepare_reset",
                               telegram_id=telegram_id)

    async def paper_confirm(self, telegram_id: int, token: str) -> ApiResult[PaperConfirmed]:
        return await self._get(PaperConfirmed, "POST", f"/paper/confirm/{urlquote(token, safe='')}",
                               endpoint="paper_confirm", telegram_id=telegram_id)

    async def paper_cancel_confirm(self, telegram_id: int, token: str) -> ApiResult[None]:
        return await self._send("POST", f"/paper/confirm/{urlquote(token, safe='')}/cancel",
                                endpoint="paper_cancel_confirm", telegram_id=telegram_id)

    async def paper_orders(self, telegram_id: int, status: str | None = None, limit: int = 10) -> ApiResult[list[PaperOrder]]:
        params: dict[str, Any] = {"limit": limit}
        if status:
            params["status"] = status
        result = await self._get(_OrdersBody, "GET", "/paper/orders", endpoint="paper_orders", telegram_id=telegram_id,
                                 params=params)
        return ApiResult(result.data.items, result.prefs)

    async def paper_cancel_order(self, telegram_id: int, order_id: int) -> ApiResult[PaperOrder]:
        return await self._get(PaperOrder, "DELETE", f"/paper/orders/{int(order_id)}", endpoint="paper_cancel_order",
                               telegram_id=telegram_id)

    # --- forgot password: the link for the linked account itself ------------------------------

    async def forgot(self, telegram_id: int) -> ApiResult[ForgotLink]:
        return await self._get(ForgotLink, "POST", "/forgot", endpoint="forgot", telegram_id=telegram_id)

    # --- heartbeat (the /admin status page shows the bot alive) ------------------------------

    async def heartbeat(self, mode: str) -> None:
        await self._send("POST", "/heartbeat", endpoint="heartbeat", json={"mode": mode})

    # --- superadmin: anyone else gets 404 from the backend -----------------------------------
    # The unlock secret (TOTP code or admin password) is only in the JSON body, never in a
    # path, header or log line.

    async def admin_state(self, telegram_id: int) -> ApiResult[AdminState]:
        return await self._get(AdminState, "GET", "/admin/state", endpoint="admin_state", telegram_id=telegram_id)

    async def admin_unlock(self, telegram_id: int, secret: str) -> ApiResult[AdminState]:
        return await self._get(AdminState, "POST", "/admin/unlock", endpoint="admin_unlock", telegram_id=telegram_id,
                               json={"secret": secret})

    async def admin_lock(self, telegram_id: int) -> ApiResult[AdminState]:
        return await self._get(AdminState, "POST", "/admin/lock", endpoint="admin_lock", telegram_id=telegram_id)

    async def admin_status(self, telegram_id: int) -> ApiResult[dict[str, Any]]:
        return await self._get(_STATUS, "GET", "/admin/status", endpoint="admin_status", telegram_id=telegram_id)

    async def admin_create_invite(self, telegram_id: int, days: int | None, note: str | None) -> ApiResult[AdminInvite]:
        return await self._get(AdminInvite, "POST", "/admin/invites", endpoint="admin_invite_create",
                               telegram_id=telegram_id, json={"days": days, "note": note})

    async def admin_invites(self, telegram_id: int) -> ApiResult[list[AdminInvite]]:
        result = await self._get(_InvitesBody, "GET", "/admin/invites", endpoint="admin_invites", telegram_id=telegram_id)
        return ApiResult(result.data.items, result.prefs)

    async def admin_revoke_invite(self, telegram_id: int, ref: str) -> ApiResult[AdminInvite]:
        return await self._get(AdminInvite, "POST", f"/admin/invites/{urlquote(ref, safe='')}/revoke",
                               endpoint="admin_invite_revoke", telegram_id=telegram_id)

    async def admin_requests(self, telegram_id: int) -> ApiResult[list[AccessRequestView]]:
        result = await self._get(_RequestsBody, "GET", "/admin/requests", endpoint="admin_requests", telegram_id=telegram_id)
        return ApiResult(result.data.items, result.prefs)

    async def admin_approve(self, telegram_id: int, request_id: str) -> ApiResult[ApprovedRequest]:
        return await self._get(ApprovedRequest, "POST", f"/admin/requests/{urlquote(request_id, safe='')}/approve",
                               endpoint="admin_approve", telegram_id=telegram_id)

    async def admin_reject(self, telegram_id: int, request_id: str) -> ApiResult[AccessRequestView]:
        return await self._get(AccessRequestView, "POST", f"/admin/requests/{urlquote(request_id, safe='')}/reject",
                               endpoint="admin_reject", telegram_id=telegram_id)


    # --- superadmin dashboard (v1.1.1). Emails go in JSON bodies, never in a path. -------------

    async def admin_stats(self, telegram_id: int) -> ApiResult[Stats]:
        return await self._get(Stats, "GET", "/admin/stats", endpoint="admin_stats", telegram_id=telegram_id)

    async def admin_users(self, telegram_id: int, page: int = 1) -> ApiResult[UsersPage]:
        return await self._get(UsersPage, "GET", "/admin/users", endpoint="admin_users", telegram_id=telegram_id,
                               params={"page": page})

    async def admin_user_lookup(self, telegram_id: int, email: str) -> ApiResult[AdminUserDetail]:
        return await self._get(AdminUserDetail, "POST", "/admin/users/lookup", endpoint="admin_user_lookup",
                               telegram_id=telegram_id, json={"email": email})

    async def admin_user(self, telegram_id: int, user_id: str) -> ApiResult[AdminUserDetail]:
        return await self._get(AdminUserDetail, "GET", f"/admin/users/{urlquote(user_id, safe='')}",
                               endpoint="admin_user", telegram_id=telegram_id)

    async def admin_prepare(self, telegram_id: int, user_id: str, action: str) -> ApiResult[Prepared]:
        return await self._get(Prepared, "POST", f"/admin/users/{urlquote(user_id, safe='')}/prepare",
                               endpoint="admin_prepare", telegram_id=telegram_id, json={"action": action})

    async def admin_prepare_broadcast(self, telegram_id: int, text: str) -> ApiResult[Prepared]:
        return await self._get(Prepared, "POST", "/admin/broadcast/prepare", endpoint="admin_broadcast_prepare",
                               telegram_id=telegram_id, json={"text": text})

    async def admin_confirm(self, telegram_id: int, token: str) -> ApiResult[Confirmed]:
        return await self._get(Confirmed, "POST", f"/admin/confirm/{urlquote(token, safe='')}",
                               endpoint="admin_confirm", telegram_id=telegram_id)

    async def admin_cancel(self, telegram_id: int, token: str) -> ApiResult[None]:
        return await self._send("POST", f"/admin/confirm/{urlquote(token, safe='')}/cancel",
                                endpoint="admin_cancel", telegram_id=telegram_id)

    async def admin_audit(self, telegram_id: int, limit: int = 15) -> ApiResult[list[AuditItem]]:
        result = await self._get(_AuditBody, "GET", "/admin/audit", endpoint="admin_audit", telegram_id=telegram_id,
                                 params={"limit": limit})
        return ApiResult(result.data.items, result.prefs)


class _SearchBody(BaseModel):
    results: list[SymbolMatch]


class _NewsBody(BaseModel):
    items: list[NewsItem]


class _OrdersBody(BaseModel):
    items: list[PaperOrder]


class _AuditBody(BaseModel):
    items: list[AuditItem]


class _AlertsBody(BaseModel):
    items: list[Alert]


class _InvitesBody(BaseModel):
    items: list[AdminInvite]


class _RequestsBody(BaseModel):
    items: list[AccessRequestView]


_STATUS: TypeAdapter[dict[str, Any]] = TypeAdapter(dict[str, Any])
