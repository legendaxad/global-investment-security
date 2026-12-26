"""Superadmin routes (/api/v1/admin/*). Not for anyone else: they all answer a plain 404.

Every route needs the superadmin (router dependency, rate limited 60/min). All but
/admin/session also need 2FA on and an unlocked admin session (admin password + TOTP code,
fixed 30 minutes). There is no route that changes a role or the admin password: those are CLI
only (scripts/admin.sh).
"""

import uuid
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Path, Query, Response, status

from app.api.admin_deps import AdminSession, SuperAdmin, superadmin_auth
from app.api.deps import Client, DbSession, RedisClient
from app.core.config import settings
from app.models.user import AccessRequestStatus, AuditEvent
from app.schemas.admin import (
    AccessRequestOut,
    AccessRequestsResponse,
    AdminSessionOut,
    AdminUnlockRequest,
    AdminUserOut,
    AdminUsersResponse,
    ApprovedRequestOut,
    AuditPage,
    CreatedInviteOut,
    CreatedInvitesResponse,
    InviteCreate,
    InviteOut,
    InvitesResponse,
    RejectRequest,
    SessionsRevoked,
    StatusResponse,
)
from app.schemas.community import ReportedPost, ReportsResponse
from app.services import admin_auth, admin_ops, admin_status, community

router = APIRouter(
    prefix="/admin", tags=["admin"], dependencies=[Depends(superadmin_auth)], include_in_schema=False
)


def _session_out(state: admin_auth.AdminState) -> AdminSessionOut:
    return AdminSessionOut(**state.__dict__, session_minutes=settings.ADMIN_SESSION_MINUTES,
                           registration_mode=settings.registration_mode)


# --- admin session ---------------------------------------------------------------------------


@router.get("/session", response_model=AdminSessionOut)
async def session_state(auth: SuperAdmin, db: DbSession, redis: RedisClient) -> AdminSessionOut:
    """Is /admin unlocked on this login session? (What the /admin page shows first.)"""
    return _session_out(await admin_auth.web_state(db, redis, auth.user, auth.session_id))


@router.post("/session", response_model=AdminSessionOut)
async def unlock(
    data: AdminUnlockRequest, auth: SuperAdmin, db: DbSession, redis: RedisClient, client: Client
) -> AdminSessionOut:
    """Admin password + current TOTP code: unlocked for ADMIN_SESSION_MINUTES (not extended)."""
    state = await admin_auth.unlock_web(db, redis, auth.user, auth.session_id, data.password, data.code, client)
    return _session_out(state)


@router.delete("/session", status_code=status.HTTP_204_NO_CONTENT)
async def lock(auth: SuperAdmin, db: DbSession, client: Client) -> Response:
    """Lock /admin again now."""
    await admin_auth.lock_web(db, auth.user, auth.session_id, client)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- status ----------------------------------------------------------------------------------


@router.get("/status", response_model=StatusResponse)
async def status_(_: AdminSession, db: DbSession, redis: RedisClient) -> StatusResponse:
    return StatusResponse.model_validate(await admin_status.collect(db, redis))


# --- invites ---------------------------------------------------------------------------------


@router.get("/invites", response_model=InvitesResponse)
async def list_invites(
    _: AdminSession, db: DbSession,
    status_: Annotated[Literal["unused", "used", "expired", "revoked"] | None, Query(alias="status")] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
) -> InvitesResponse:
    rows = await admin_ops.list_invites(db, status_, limit)
    return InvitesResponse(items=[InviteOut.model_validate(r) for r in rows])


@router.post("/invites", response_model=CreatedInvitesResponse, status_code=status.HTTP_201_CREATED)
async def create_invites(data: InviteCreate, auth: AdminSession, db: DbSession, client: Client) -> CreatedInvitesResponse:
    """The full codes and links are in this response only (just their hashes are stored)."""
    created = await admin_ops.create_invites(db, auth.user, client, count=data.count, days=data.days, note=data.note)
    return CreatedInvitesResponse(items=[CreatedInviteOut.model_validate(c.out()) for c in created])


@router.post("/invites/{invite_id}/revoke", response_model=InviteOut)
async def revoke_invite(invite_id: uuid.UUID, auth: AdminSession, db: DbSession, client: Client) -> InviteOut:
    invite = await admin_ops.revoke_invite(db, auth.user, client, str(invite_id))
    return InviteOut.model_validate(admin_ops.invite_out(invite))


# --- access requests -------------------------------------------------------------------------


@router.get("/requests", response_model=AccessRequestsResponse)
async def list_requests(
    _: AdminSession, db: DbSession,
    status_: Annotated[Literal["pending", "approved", "rejected", "all"], Query(alias="status")] = "pending",
) -> AccessRequestsResponse:
    wanted = None if status_ == "all" else AccessRequestStatus(status_)
    return AccessRequestsResponse(items=[AccessRequestOut.model_validate(r) for r in await admin_ops.list_requests(db, wanted)])


@router.post("/requests/{request_id}/approve", response_model=ApprovedRequestOut)
async def approve(request_id: uuid.UUID, auth: AdminSession, db: DbSession, client: Client) -> ApprovedRequestOut:
    """Creates a 14-day invite for the request; its link is in this response only."""
    request, created = await admin_ops.approve_request(db, auth.user, client, request_id)
    return ApprovedRequestOut(
        request=AccessRequestOut.model_validate(await admin_ops.request_out(db, request)),
        invite=CreatedInviteOut.model_validate(created.out()),
    )


@router.post("/requests/{request_id}/reject", response_model=AccessRequestOut)
async def reject(
    request_id: uuid.UUID, data: RejectRequest, auth: AdminSession, db: DbSession, client: Client
) -> AccessRequestOut:
    request = await admin_ops.reject_request(db, auth.user, client, request_id, data.note)
    return AccessRequestOut.model_validate(await admin_ops.request_out(db, request))


# --- users -----------------------------------------------------------------------------------


@router.get("/users", response_model=AdminUsersResponse)
async def list_users(
    _: AdminSession, db: DbSession,
    q: Annotated[str | None, Query(max_length=320)] = None,
    page: Annotated[int, Query(ge=1, le=10_000)] = 1,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
) -> AdminUsersResponse:
    items, total = await admin_ops.list_users(db, q, page, limit)
    return AdminUsersResponse(items=[AdminUserOut.model_validate(u) for u in items], total=total, page=page, limit=limit)


@router.post("/users/{user_id}/disable", response_model=AdminUserOut)
async def disable_user(user_id: uuid.UUID, auth: AdminSession, db: DbSession, client: Client) -> AdminUserOut:
    """Disabled accounts can't log in; all their sessions are revoked."""
    return AdminUserOut.model_validate(admin_ops.user_out(await admin_ops.set_user_active(db, auth.user, client, user_id, False)))


@router.post("/users/{user_id}/enable", response_model=AdminUserOut)
async def enable_user(user_id: uuid.UUID, auth: AdminSession, db: DbSession, client: Client) -> AdminUserOut:
    return AdminUserOut.model_validate(admin_ops.user_out(await admin_ops.set_user_active(db, auth.user, client, user_id, True)))


@router.post("/users/{user_id}/revoke-sessions", response_model=SessionsRevoked)
async def revoke_sessions(user_id: uuid.UUID, auth: AdminSession, db: DbSession, client: Client) -> SessionsRevoked:
    return SessionsRevoked(revoked=await admin_ops.revoke_user_sessions(db, auth.user, client, user_id))


# --- community reports -----------------------------------------------------------------------


@router.get("/reports", response_model=ReportsResponse)
async def list_reports(_: AdminSession, db: DbSession) -> ReportsResponse:
    """Community posts with open reports, the most reported first."""
    return ReportsResponse(items=[ReportedPost.model_validate(p) for p in await community.reported_posts(db)])


@router.post("/reports/{post_id}/{action}", status_code=status.HTTP_204_NO_CONTENT)
async def resolve_report(
    post_id: Annotated[int, Path(ge=1, le=2**63 - 1)], action: Literal["remove", "dismiss"],
    auth: AdminSession, db: DbSession, client: Client,
) -> Response:
    """remove: hide the post from everyone. dismiss: leave it up and close its reports."""
    await community.resolve_reports(db, auth.user, client, post_id, remove=action == "remove")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- audit log -------------------------------------------------------------------------------


@router.get("/audit", response_model=AuditPage)
async def audit(
    _: AdminSession, db: DbSession,
    event: AuditEvent | None = None,
    email: Annotated[str | None, Query(max_length=320)] = None,
    since: datetime | None = None,
    until: datetime | None = None,
    cursor: Annotated[int | None, Query(ge=1)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> AuditPage:
    items, next_cursor = await admin_ops.audit_page(
        db, event=event, email=email, since=since, until=until, cursor=cursor, limit=limit
    )
    return AuditPage(items=items, next_cursor=next_cursor)  # type: ignore[arg-type]
