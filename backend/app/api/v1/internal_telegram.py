"""Internal API for the Telegram bot (prefix /internal/telegram).

SECURITY: these routes trust the X-Bot-Secret header, not user tokens. They are meant for
the bot container on the Docker network only. In production (Week 5) Nginx MUST block
/api/v1/internal/ from the internet (e.g. `location /api/v1/internal/ { return 404; }`).

Every user-scoped route identifies the user by the X-Telegram-Id header and is rate limited
per telegram_id. Validation and limits are the same services the web app uses: nothing
the bot sends is trusted.
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Path, Query, Request, Response, status
from redis.asyncio import Redis
from sqlalchemy import select

from app.api.deps import DbSession, MarketData, RedisClient, Symbol, verify_bot_secret
from app.core.config import settings
from app.core.errors import AppError
from app.models.user import AccessRequestStatus, AuditEvent, User
from app.schemas.admin import (
    AccessRequestOut,
    AccessRequestsResponse,
    AdminUserDetail,
    AdminUserOut,
    ApprovedRequestOut,
    BotAdminState,
    BotAuditItem,
    BotAuditResponse,
    BotBroadcastPrepare,
    BotPrepareAction,
    BotStatsOut,
    BotUserLookup,
    BotUsersPage,
    ConfirmedOut,
    PreparedOut,
    BotHeartbeat,
    BotInviteCreate,
    BotUnlockRequest,
    CreatedInviteOut,
    InviteOut,
    InvitesResponse,
    StatusResponse,
)
from app.schemas.features import AlertCreate, AlertOut, AlertsResponse, AlertUpdate, WatchlistDetail, WatchlistItemCreate
from app.schemas.market import OverviewResponse, QuoteResponse
from app.schemas.telegram import (
    AnnouncementsUpdate,
    LanguageUpdate,
    LinkedUserOut,
    TelegramLinkRequest,
    TelegramUnlinkRequest,
)
from app.models.paper import PaperOrderStatus
from app.schemas.paper import (
    BotConfirmed,
    BotForgotOut,
    BotOrderPrepare,
    BotPrepared,
    EstimateOut,
    OrderOut,
    OrdersResponse,
    PortfolioOut,
)
from app.services import admin_auth, admin_bot, admin_ops, admin_report, admin_status, forgot_password, paper_bot
from app.services import paper as paper_service
from app.services import alerts as alerts_service
from app.services.audit import write_audit
from app.services.auth_service import ClientInfo
from app.services import telegram_link
from app.services import watchlists as watchlists_service
from app.services.users import set_language

router = APIRouter(
    prefix="/internal/telegram",
    tags=["internal"],
    dependencies=[Depends(verify_bot_secret)],  # runs before every other dependency
    include_in_schema=False,
)


def _remember_prefs(request: Request, user: User) -> None:
    """Lets the middleware send X-User-Language / X-User-Timezone, also on error responses."""
    request.state.bot_user_prefs = (user.language.value, user.timezone)


async def bot_user(
    request: Request,
    db: DbSession,
    redis: RedisClient,
    telegram_id: Annotated[int, Header(alias="X-Telegram-Id", gt=0, lt=2**63)],
) -> User:
    """Rate limit per telegram_id, then resolve the linked user (401 "not linked")."""
    await telegram_link.check_bot_rate_limit(redis, telegram_id)
    user = await telegram_link.get_linked_user(db, telegram_id)
    _remember_prefs(request, user)
    return user


BotUser = Annotated[User, Depends(bot_user)]
PaperToken = Annotated[str, Path(pattern=paper_bot.TOKEN_RE)]


def _linked(user: User) -> LinkedUserOut:
    return LinkedUserOut(display_name=user.display_name, language=user.language, timezone=user.timezone,
                         announcements_enabled=user.announcements_enabled)


# --- linking ---------------------------------------------------------------------------


@router.post("/link", response_model=LinkedUserOut)
async def link(data: TelegramLinkRequest, request: Request, db: DbSession, redis: RedisClient) -> LinkedUserOut:
    """Link with a code from /auth/telegram/link-code."""
    await telegram_link.check_bot_rate_limit(redis, data.telegram_id)
    user = await telegram_link.link(db, redis, data.code, data.telegram_id, data.telegram_username)
    _remember_prefs(request, user)
    return _linked(user)


@router.post("/unlink", status_code=status.HTTP_204_NO_CONTENT)
async def unlink(data: TelegramUnlinkRequest, db: DbSession, redis: RedisClient) -> Response:
    """Unlink from the bot (/unlink). 401 if this telegram_id is not linked."""
    await telegram_link.check_bot_rate_limit(redis, data.telegram_id)
    user = await telegram_link.get_linked_user(db, data.telegram_id)
    await telegram_link.unlink(db, user, reason="bot")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/me", response_model=LinkedUserOut)
async def me(user: BotUser) -> LinkedUserOut:
    return _linked(user)


@router.put("/language", response_model=LinkedUserOut)
async def update_language(data: LanguageUpdate, request: Request, user: BotUser, db: DbSession) -> LinkedUserOut:
    user = await set_language(db, user, data.language)
    _remember_prefs(request, user)
    return _linked(user)


@router.put("/announcements", response_model=LinkedUserOut)
async def update_announcements(data: AnnouncementsUpdate, user: BotUser, db: DbSession) -> LinkedUserOut:
    """/notify_off and /notify_on: announcements from the site on Telegram."""
    user = await admin_bot.set_announcements(db, user, data.enabled, channel="telegram")
    return _linked(user)


# --- market data -----------------------------------------------------------------------


@router.get("/quote/{symbol}", response_model=QuoteResponse)
async def quote(symbol: Symbol, _: BotUser, market: MarketData) -> QuoteResponse:
    return QuoteResponse.from_fetched(await market.get_quote(symbol))


@router.get("/market", response_model=OverviewResponse)
async def market_overview(_: BotUser, market: MarketData) -> OverviewResponse:
    return OverviewResponse.from_fetched(await market.get_overview())


# --- default watchlist -----------------------------------------------------------------


@router.get("/watchlist", response_model=WatchlistDetail)
async def watchlist(user: BotUser, db: DbSession, market: MarketData) -> WatchlistDetail:
    default = await watchlists_service.get_default(db, user)
    return WatchlistDetail.build(*await watchlists_service.get_entries(db, user, default.id, market))


@router.post("/watchlist/items", status_code=status.HTTP_201_CREATED)
async def add_to_watchlist(data: WatchlistItemCreate, user: BotUser, db: DbSession) -> dict[str, str]:
    default = await watchlists_service.get_default(db, user)
    stock = await watchlists_service.add_item(db, user, default.id, data.symbol)
    return {"symbol": stock.symbol, "name": stock.name}


@router.delete("/watchlist/items/{symbol}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_from_watchlist(symbol: Symbol, user: BotUser, db: DbSession) -> Response:
    default = await watchlists_service.get_default(db, user)
    await watchlists_service.remove_item(db, user, default.id, symbol)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- alerts ----------------------------------------------------------------------------


@router.get("/alerts", response_model=AlertsResponse)
async def list_alerts(
    user: BotUser, db: DbSession, market: MarketData, active: Annotated[bool | None, Query()] = None
) -> AlertsResponse:
    views = await alerts_service.list_alerts(db, user, market, active)
    return AlertsResponse(items=[AlertOut.from_view(v) for v in views])


@router.post("/alerts", response_model=AlertOut, status_code=status.HTTP_201_CREATED)
async def create_alert(data: AlertCreate, user: BotUser, db: DbSession) -> AlertOut:
    view = await alerts_service.create_alert(
        db,
        user,
        symbol=data.symbol,
        condition=data.condition,
        threshold=data.threshold,
        channel=data.channel,
        cooldown_minutes=data.cooldown_minutes,
    )
    return AlertOut.from_view(view)


@router.patch("/alerts/{alert_id}", response_model=AlertOut)
async def update_alert(alert_id: uuid.UUID, data: AlertUpdate, user: BotUser, db: DbSession) -> AlertOut:
    view = await alerts_service.update_alert(
        db, user, alert_id, threshold=data.threshold, cooldown_minutes=data.cooldown_minutes, is_active=data.is_active
    )
    return AlertOut.from_view(view)


@router.delete("/alerts/{alert_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_alert(alert_id: uuid.UUID, user: BotUser, db: DbSession) -> Response:
    await alerts_service.delete_alert(db, user, alert_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- heartbeat (for /admin) --------------------------------------------------------------------


# --- paper trading (virtual money only, v1.2.0) -----------------------------------------
# Same services and limits as the website; /buy, /sell and /reset are two-step (prepare, then
# confirm with a server-side token: app.services.paper_bot).


@router.get("/paper/portfolio", response_model=PortfolioOut)
async def paper_portfolio(user: BotUser, db: DbSession, market: MarketData) -> PortfolioOut:
    return PortfolioOut.from_view(await paper_service.portfolio_view(db, user, paper_service.cached_prices(market)))


@router.post("/paper/orders/prepare", response_model=BotPrepared)
async def paper_prepare_order(
    data: BotOrderPrepare, user: BotUser, db: DbSession, redis: RedisClient, market: MarketData
) -> BotPrepared:
    prepared = await paper_bot.prepare_order(db, redis, user, market.get_quote, symbol=data.symbol, side=data.side,
                                             qty=data.qty)
    return BotPrepared(token=prepared.token, expires_in=prepared.expires_in,
                       estimate=EstimateOut.from_estimate(prepared.estimate) if prepared.estimate else None)


@router.post("/paper/reset/prepare", response_model=BotPrepared)
async def paper_prepare_reset(user: BotUser, db: DbSession, redis: RedisClient) -> BotPrepared:
    prepared = await paper_bot.prepare_reset(db, redis, user)
    return BotPrepared(token=prepared.token, expires_in=prepared.expires_in, resets_left=prepared.resets_left)


@router.post("/paper/confirm/{token}", response_model=BotConfirmed)
async def paper_confirm(
    token: PaperToken, user: BotUser, db: DbSession, redis: RedisClient, market: MarketData
) -> BotConfirmed:
    action, order = await paper_bot.confirm(db, redis, user, market.get_quote, token)
    return BotConfirmed(action=action, order=OrderOut.from_view(order) if order else None)  # type: ignore[arg-type]


@router.post("/paper/confirm/{token}/cancel", status_code=status.HTTP_204_NO_CONTENT)
async def paper_cancel_confirm(token: PaperToken, user: BotUser, redis: RedisClient) -> Response:
    await paper_bot.cancel(redis, user, token)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/paper/orders", response_model=OrdersResponse)
async def paper_orders(
    user: BotUser, db: DbSession, status_: Annotated[PaperOrderStatus | None, Query(alias="status")] = None,
    limit: Annotated[int, Query(ge=1, le=30)] = 10,
) -> OrdersResponse:
    items, next_cursor = await paper_service.list_orders(db, user, status=status_, limit=limit)
    return OrdersResponse(items=[OrderOut.from_view(o) for o in items], next_cursor=next_cursor)


@router.delete("/paper/orders/{order_id}", response_model=OrderOut)
async def paper_cancel_order(order_id: Annotated[int, Path(ge=1, lt=2**63)], user: BotUser, db: DbSession) -> OrderOut:
    return OrderOut.from_view(await paper_service.cancel_order(db, user, order_id))


# --- forgot password (v1.2.0): the link is shown in the user's own chat -------------------


@router.post("/forgot", response_model=BotForgotOut)
async def forgot(user: BotUser, db: DbSession, redis: RedisClient) -> BotForgotOut:
    link, minutes = await forgot_password.issue_for_bot(db, redis, user)
    return BotForgotOut(link=link, minutes=minutes)


@router.post("/heartbeat", status_code=status.HTTP_204_NO_CONTENT)
async def heartbeat(data: BotHeartbeat, redis: RedisClient) -> Response:
    """The bot calls this every 60 s, so /admin can show it alive (it has no Redis access)."""
    await admin_status.beat_bot(redis, data.mode)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- superadmin commands -----------------------------------------------------------------------
# Only from the superadmin's linked telegram_id. Anyone else gets a plain 404 (the bot then
# answers as for an unknown command). Everything but /admin/state, /admin/unlock and
# /admin/lock also needs the bot unlocked (TOTP code or admin password, 15 minutes): checked
# here, server side, on every call, because callback data from buttons can be forged.

BOT_CLIENT = ClientInfo(ip=None, user_agent="telegram")


async def bot_superadmin(
    request: Request,
    db: DbSession,
    redis: RedisClient,
    telegram_id: Annotated[int, Header(alias="X-Telegram-Id", gt=0, lt=2**63)],
) -> User:
    await telegram_link.check_bot_rate_limit(redis, telegram_id)
    user = await db.scalar(select(User).where(User.telegram_id == telegram_id))
    if not admin_auth.is_superadmin(user):
        if user is not None and await redis.set(f"admin:denied:{user.id}", "1", nx=True, ex=600):
            await write_audit(db, AuditEvent.admin_access_denied, user_id=user.id, user_agent="telegram",
                              details={"path": request.url.path[-60:]})
            await db.commit()
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not Found")
    assert user is not None
    _remember_prefs(request, user)
    return user


BotSuperAdmin = Annotated[User, Depends(bot_superadmin)]


async def bot_unlocked_admin(user: BotSuperAdmin, redis: RedisClient) -> User:
    if await admin_auth.bot_unlocked_seconds(redis, user) <= 0:
        raise AppError(403, "Admin commands are locked: send /admin", code="admin_bot_locked")
    return user


BotAdmin = Annotated[User, Depends(bot_unlocked_admin)]


async def _bot_state(redis: Redis, user: User) -> BotAdminState:
    seconds = await admin_auth.bot_unlocked_seconds(redis, user)
    return BotAdminState(unlocked=seconds > 0, seconds_left=seconds,
                         locked_seconds=await admin_auth.locked_for(redis, user.id, "bot"),
                         method=settings.ADMIN_BOT_UNLOCK)


@router.get("/admin/state", response_model=BotAdminState)
async def admin_state(user: BotSuperAdmin, redis: RedisClient) -> BotAdminState:
    return await _bot_state(redis, user)


@router.post("/admin/unlock", response_model=BotAdminState)
async def admin_unlock(data: BotUnlockRequest, user: BotSuperAdmin, db: DbSession, redis: RedisClient) -> BotAdminState:
    await admin_auth.unlock_bot(db, redis, user, data.secret)
    return await _bot_state(redis, user)


@router.post("/admin/lock", response_model=BotAdminState)
async def admin_lock(user: BotSuperAdmin, db: DbSession, redis: RedisClient) -> BotAdminState:
    await admin_auth.lock_bot(db, redis, user)
    return await _bot_state(redis, user)


@router.get("/admin/status", response_model=StatusResponse)
async def admin_status_(_: BotAdmin, db: DbSession, redis: RedisClient) -> StatusResponse:
    return StatusResponse.model_validate(await admin_status.collect(db, redis))


@router.get("/admin/invites", response_model=InvitesResponse)
async def admin_invites(_: BotAdmin, db: DbSession) -> InvitesResponse:
    rows = await admin_ops.list_invites(db, "unused", 20)
    return InvitesResponse(items=[InviteOut.model_validate(r) for r in rows])


@router.post("/admin/invites", response_model=CreatedInviteOut, status_code=status.HTTP_201_CREATED)
async def admin_create_invite(data: BotInviteCreate, user: BotAdmin, db: DbSession) -> CreatedInviteOut:
    [created] = await admin_ops.create_invites(db, user, BOT_CLIENT, count=1, days=data.days, note=data.note,
                                               channel="telegram")
    return CreatedInviteOut.model_validate(created.out())


@router.post("/admin/invites/{invite_ref}/revoke", response_model=InviteOut)
async def admin_revoke_invite(
    invite_ref: Annotated[str, Path(min_length=6, max_length=36, pattern=r"^[0-9a-fA-F-]+$")], user: BotAdmin,
    db: DbSession,
) -> InviteOut:
    invite = await admin_ops.revoke_invite(db, user, BOT_CLIENT, invite_ref, channel="telegram")
    return InviteOut.model_validate(admin_ops.invite_out(invite))


@router.get("/admin/requests", response_model=AccessRequestsResponse)
async def admin_requests(_: BotAdmin, db: DbSession) -> AccessRequestsResponse:
    rows = await admin_ops.list_requests(db, AccessRequestStatus.pending, 10)
    return AccessRequestsResponse(items=[AccessRequestOut.model_validate(r) for r in rows])


@router.post("/admin/requests/{request_id}/approve", response_model=ApprovedRequestOut)
async def admin_approve(request_id: uuid.UUID, user: BotAdmin, db: DbSession) -> ApprovedRequestOut:
    request, created = await admin_ops.approve_request(db, user, BOT_CLIENT, request_id, channel="telegram")
    return ApprovedRequestOut(
        request=AccessRequestOut.model_validate(await admin_ops.request_out(db, request)),
        invite=CreatedInviteOut.model_validate(created.out()),
    )


@router.post("/admin/requests/{request_id}/reject", response_model=AccessRequestOut)
async def admin_reject(request_id: uuid.UUID, user: BotAdmin, db: DbSession) -> AccessRequestOut:
    request = await admin_ops.reject_request(db, user, BOT_CLIENT, request_id, None, channel="telegram")
    return AccessRequestOut.model_validate(await admin_ops.request_out(db, request))


# --- the superadmin's dashboard (v1.1.1): every route needs the bot unlocked -------------------

ConfirmToken = Annotated[str, Path(pattern=admin_bot.TOKEN_RE)]
USERS_PAGE_SIZE = 8


def _prepared(p: admin_bot.Prepared) -> PreparedOut:
    return PreparedOut(token=p.token, action=p.action, expires_in=p.expires_in, **p.summary)


@router.get("/admin/stats", response_model=BotStatsOut)
async def admin_stats(_: BotAdmin, db: DbSession, redis: RedisClient) -> BotStatsOut:
    data = await admin_report.collect(db, redis)
    return BotStatsOut(text=admin_report.render(data), data=data)


@router.get("/admin/users", response_model=BotUsersPage)
async def admin_users(_: BotAdmin, db: DbSession, page: Annotated[int, Query(ge=1, le=10_000)] = 1) -> BotUsersPage:
    rows, total = await admin_ops.list_users(db, None, page, USERS_PAGE_SIZE)
    pages = max(1, -(-total // USERS_PAGE_SIZE))
    return BotUsersPage(items=[AdminUserOut.model_validate(r) for r in rows], total=total, page=page, pages=pages)


@router.post("/admin/users/lookup", response_model=AdminUserDetail)
async def admin_user_lookup(data: BotUserLookup, _: BotAdmin, db: DbSession) -> AdminUserDetail:
    """/user <email>. POST, so the email never appears in a URL or an access log."""
    user = await admin_bot.find_by_email(db, data.email)
    return AdminUserDetail.model_validate(await admin_bot.user_detail(db, user))


@router.get("/admin/users/{user_id}", response_model=AdminUserDetail)
async def admin_user(user_id: uuid.UUID, _: BotAdmin, db: DbSession) -> AdminUserDetail:
    user = await admin_bot.get_user(db, user_id)
    return AdminUserDetail.model_validate(await admin_bot.user_detail(db, user))


@router.post("/admin/users/{user_id}/prepare", response_model=PreparedOut)
async def admin_prepare_user_action(
    user_id: uuid.UUID, data: BotPrepareAction, user: BotAdmin, db: DbSession, redis: RedisClient
) -> PreparedOut:
    return _prepared(await admin_bot.prepare_user_action(db, redis, user, data.action, user_id))


@router.post("/admin/broadcast/prepare", response_model=PreparedOut)
async def admin_prepare_broadcast(
    data: BotBroadcastPrepare, user: BotAdmin, db: DbSession, redis: RedisClient
) -> PreparedOut:
    if len(data.text) > settings.BROADCAST_MAX_LENGTH:
        raise AppError(422, f"At most {settings.BROADCAST_MAX_LENGTH} characters", code="broadcast_too_long")
    return _prepared(await admin_bot.prepare_broadcast(db, redis, user, data.text))


@router.post("/admin/confirm/{token}", response_model=ConfirmedOut)
async def admin_confirm(token: ConfirmToken, user: BotAdmin, db: DbSession, redis: RedisClient) -> ConfirmedOut:
    return ConfirmedOut.model_validate(await admin_bot.confirm(db, redis, user, BOT_CLIENT, token))


@router.post("/admin/confirm/{token}/cancel", status_code=status.HTTP_204_NO_CONTENT)
async def admin_cancel(token: ConfirmToken, _: BotAdmin, redis: RedisClient) -> Response:
    await admin_bot.cancel(redis, token)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/admin/audit", response_model=BotAuditResponse)
async def admin_audit(_: BotAdmin, db: DbSession, limit: Annotated[int, Query(ge=1, le=30)] = 15) -> BotAuditResponse:
    rows = await admin_status.recent_audit(db, limit)
    return BotAuditResponse(items=[BotAuditItem.model_validate(r) for r in rows])
