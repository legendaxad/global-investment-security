"""What the superadmin can do: invites, access requests, users, the audit log.

Every change writes an audit row naming the superadmin (user_id) and what was done (details).
Shown data never includes password hashes, TOTP secrets, recovery codes or Telegram ids.
"""

import html
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

from redis.asyncio import Redis
from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.core import rate_limit
from app.core.config import settings
from app.core.errors import AppError, not_found
from app.models.base import utcnow
from app.models.user import (
    AccessRequest,
    AccessRequestStatus,
    AuditEvent,
    AuditLog,
    InviteCode,
    Language,
    Session,
    User,
    UserRole,
)
from app.services import admin_notify, invites
from app.services.admin_status import audit_row
from app.services.audit import write_audit
from app.services.auth_service import ClientInfo

InviteStatus = Literal["unused", "used", "expired", "revoked"]


def _audit(db: AsyncSession, event: AuditEvent, admin: User, client: ClientInfo, **details: Any) -> None:
    db.add(AuditLog(event=event, user_id=admin.id, ip=client.ip,
                    user_agent=client.user_agent[:255] if client.user_agent else None, details=details or None))


# --- invites -------------------------------------------------------------------------------


def invite_out(invite: InviteCode, used_by_email: str | None = None) -> dict[str, Any]:
    return {
        "id": invite.id, "prefix": invite.code_prefix, "note": invite.note, "status": invites.status(invite),
        "created_at": invite.created_at, "expires_at": invite.expires_at, "used_at": invite.used_at,
        "used_by_email": used_by_email, "revoked_at": invite.revoked_at,
    }


async def list_invites(db: AsyncSession, status: InviteStatus | None = None, limit: int = 100) -> list[dict[str, Any]]:
    now = utcnow()
    query = select(InviteCode, User.email).outerjoin(User, User.id == InviteCode.used_by_user_id)
    not_expired = or_(InviteCode.expires_at.is_(None), InviteCode.expires_at > now)
    if status == "unused":
        query = query.where(InviteCode.used_at.is_(None), InviteCode.revoked_at.is_(None), not_expired)
    elif status == "used":
        query = query.where(InviteCode.used_at.is_not(None))
    elif status == "revoked":
        query = query.where(InviteCode.used_at.is_(None), InviteCode.revoked_at.is_not(None))
    elif status == "expired":
        query = query.where(InviteCode.used_at.is_(None), InviteCode.revoked_at.is_(None),
                            InviteCode.expires_at.is_not(None), InviteCode.expires_at <= now)
    rows = await db.execute(query.order_by(InviteCode.created_at.desc()).limit(limit))
    return [invite_out(invite, email) for invite, email in rows]


@dataclass
class CreatedInvite:
    invite: InviteCode
    code: str

    def out(self) -> dict[str, Any]:
        return invite_out(self.invite) | {"code": self.code, "link": invites.signup_link(self.code, settings.SITE_URL)}


async def create_invites(
    db: AsyncSession, admin: User, client: ClientInfo, *, count: int, days: int | None, note: str | None,
    channel: str = "web",
) -> list[CreatedInvite]:
    created = await invites.create(db, count=count, days=days, note=note, created_by=admin.id, commit=False)
    _audit(db, AuditEvent.admin_invite_created, admin, client, count=count, days=days, channel=channel,
           invite_ids=[str(i.id) for i, _ in created])
    await db.commit()
    return [CreatedInvite(invite, code) for invite, code in created]


async def find_invite(db: AsyncSession, invite_ref: str) -> InviteCode:
    """By full id, or (for the bot's /revoke) a unique id prefix of at least 6 characters."""
    try:
        invite = await db.get(InviteCode, uuid.UUID(invite_ref))
    except ValueError:
        prefix = invite_ref.strip().lower()
        if len(prefix) < 6 or not all(c in "0123456789abcdef-" for c in prefix):
            raise not_found("Invite not found", code="invite_not_found") from None
        matches = [i for i in await db.scalars(select(InviteCode)) if str(i.id).startswith(prefix)]
        invite = matches[0] if len(matches) == 1 else None
    if invite is None:
        raise not_found("Invite not found", code="invite_not_found")
    return invite


async def revoke_invite(db: AsyncSession, admin: User, client: ClientInfo, invite_ref: str, channel: str = "web") -> InviteCode:
    invite = await find_invite(db, invite_ref)
    if invites.status(invite) != "unused":
        raise AppError(409, f"This invite is already {invites.status(invite)}", code="invite_not_unused")
    invite.revoked_at = utcnow()
    _audit(db, AuditEvent.admin_invite_revoked, admin, client, invite_id=str(invite.id), channel=channel)
    await db.commit()
    return invite


# --- access requests -----------------------------------------------------------------------


@dataclass
class RequestInput:
    name: str
    email: str
    reason: str
    telegram_username: str | None
    language: Language


async def submit_request(db: AsyncSession, redis: Redis, data: RequestInput, client: ClientInfo) -> None:
    """Store an access request and tell the superadmin. The caller always answers the same.

    Per-IP limit: 429 (that is about the caller, not about the email). Per-email limit and an
    existing account are silent: the request is dropped or stored, and the answer is the same,
    so the form can't be used to find out who has an account.
    """
    ip_key = f"access_request:ip:{client.ip or 'unknown'}"
    count = await rate_limit.hit(redis, ip_key, 3600)
    if count > settings.ACCESS_REQUESTS_PER_IP_PER_HOUR:
        _, retry = await rate_limit.get_count(redis, ip_key)
        raise AppError(429, "Too many requests. Try again later.", {"Retry-After": str(max(retry, 1))},
                       code="rate_limited")
    email = data.email.strip().lower()
    email_key = f"access_request:email:{email}"
    if await rate_limit.hit(redis, email_key, 86400) > settings.ACCESS_REQUESTS_PER_EMAIL_PER_DAY:
        return  # silently: same answer as a stored request
    request = AccessRequest(name=data.name, email=email, reason=data.reason,
                            telegram_username=data.telegram_username, language=data.language)
    db.add(request)
    await db.flush()
    await write_audit(db, AuditEvent.access_requested, ip=client.ip, user_agent=client.user_agent,
                      details={"request_id": str(request.id)})
    await db.commit()
    tg = f" (Telegram @{html.escape(data.telegram_username)})" if data.telegram_username else ""
    await admin_notify.queue(
        redis,
        f"\U0001f4e9 <b>New access request</b> from {html.escape(data.name)} ({html.escape(email)}){tg}:\n"
        f"{html.escape(data.reason)}",
        buttons=[[{"text": "Approve", "callback_data": f"adm:ap:{request.id}"},
                  {"text": "Reject", "callback_data": f"adm:rj:{request.id}"}]],
    )


async def request_out(db: AsyncSession, request: AccessRequest) -> dict[str, Any]:
    has_account = await db.scalar(select(User.id).where(User.email == request.email)) is not None
    invite = await db.get(InviteCode, request.invite_id) if request.invite_id else None
    return {
        "id": request.id, "name": request.name, "email": request.email, "reason": request.reason,
        "telegram_username": request.telegram_username, "language": request.language.value,
        "status": request.status.value, "created_at": request.created_at, "decided_at": request.decided_at,
        "decision_note": request.decision_note, "has_account": has_account,
        "invite": invite_out(invite) if invite else None,
    }


async def list_requests(
    db: AsyncSession, status: AccessRequestStatus | None = AccessRequestStatus.pending, limit: int = 100
) -> list[dict[str, Any]]:
    query = select(AccessRequest).order_by(AccessRequest.created_at.desc()).limit(limit)
    if status is not None:
        query = query.where(AccessRequest.status == status)
    return [await request_out(db, r) for r in await db.scalars(query)]


async def _pending(db: AsyncSession, request_id: uuid.UUID) -> AccessRequest:
    request = await db.get(AccessRequest, request_id, with_for_update=True)
    if request is None:
        raise not_found("Request not found", code="request_not_found")
    if request.status != AccessRequestStatus.pending:
        raise AppError(409, f"This request was already {request.status.value}", code="request_decided")
    return request


async def approve_request(
    db: AsyncSession, admin: User, client: ClientInfo, request_id: uuid.UUID, channel: str = "web"
) -> tuple[AccessRequest, CreatedInvite]:
    request = await _pending(db, request_id)
    [(invite, code)] = await invites.create(
        db, count=1, days=settings.ACCESS_REQUEST_INVITE_DAYS, note="access request", created_by=admin.id, commit=False
    )
    request.status = AccessRequestStatus.approved
    request.decided_at = utcnow()
    request.decided_by = admin.id
    request.invite_id = invite.id
    _audit(db, AuditEvent.admin_request_approved, admin, client, request_id=str(request.id),
           invite_id=str(invite.id), channel=channel)
    await db.commit()
    return request, CreatedInvite(invite, code)


async def reject_request(
    db: AsyncSession, admin: User, client: ClientInfo, request_id: uuid.UUID, note: str | None, channel: str = "web"
) -> AccessRequest:
    request = await _pending(db, request_id)
    request.status = AccessRequestStatus.rejected
    request.decided_at = utcnow()
    request.decided_by = admin.id
    request.decision_note = note
    _audit(db, AuditEvent.admin_request_rejected, admin, client, request_id=str(request.id), channel=channel)
    await db.commit()
    return request


# --- users ---------------------------------------------------------------------------------


def user_out(user: User) -> dict[str, Any]:
    """Admin view of an account. Never the password hash, TOTP secret, recovery codes or telegram id."""
    return {
        "id": user.id, "email": user.email, "display_name": user.display_name, "created_at": user.created_at,
        "last_login_at": user.last_login_at, "is_2fa_enabled": user.is_2fa_enabled,
        "telegram_linked": user.telegram_id is not None, "role": user.role.value, "is_active": user.is_active,
    }


async def list_users(db: AsyncSession, q: str | None, page: int, limit: int) -> tuple[list[dict[str, Any]], int]:
    query = select(User).where(User.deleted_at.is_(None))
    if q:
        escaped = q.strip().lower().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        query = query.where(User.email.like(f"%{escaped}%", escape="\\"))
    total = await db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = await db.scalars(query.order_by(User.created_at.desc(), User.id).offset((page - 1) * limit).limit(limit))
    return [user_out(u) for u in rows], total


async def _target(db: AsyncSession, user_id: uuid.UUID) -> User:
    user = await db.get(User, user_id)
    if user is None or user.deleted_at is not None:
        raise not_found("User not found", code="user_not_found")
    return user


async def _revoke_sessions(db: AsyncSession, user_id: uuid.UUID) -> int:
    result = await db.execute(
        update(Session).where(Session.user_id == user_id, Session.revoked_at.is_(None))
        .values(revoked_at=utcnow(), admin_until=None)
    )
    return result.rowcount or 0  # type: ignore[attr-defined]


async def set_user_active(db: AsyncSession, admin: User, client: ClientInfo, user_id: uuid.UUID, active: bool) -> User:
    user = await _target(db, user_id)
    if user.id == admin.id or user.role == UserRole.superadmin:
        raise AppError(400, "You can't disable your own account", code="cannot_disable_self")
    if user.is_active == active:
        return user
    user.is_active = active
    revoked = 0 if active else await _revoke_sessions(db, user.id)
    event = AuditEvent.admin_user_enabled if active else AuditEvent.admin_user_disabled
    _audit(db, event, admin, client, target_user_id=str(user.id), sessions_revoked=revoked)
    await db.commit()
    return user


async def revoke_user_sessions(db: AsyncSession, admin: User, client: ClientInfo, user_id: uuid.UUID) -> int:
    user = await _target(db, user_id)
    revoked = await _revoke_sessions(db, user.id)
    _audit(db, AuditEvent.admin_sessions_revoked, admin, client, target_user_id=str(user.id), sessions_revoked=revoked)
    await db.commit()
    return revoked


# --- audit log -----------------------------------------------------------------------------


async def audit_page(
    db: AsyncSession, *, event: AuditEvent | None, email: str | None, since: datetime | None,
    until: datetime | None, cursor: int | None, limit: int,
) -> tuple[list[dict[str, Any]], int | None]:
    """Newest first. `cursor` = the last id of the previous page; returns (items, next cursor)."""
    actor = aliased(User)
    query = select(AuditLog, actor.email).outerjoin(actor, actor.id == AuditLog.user_id)
    conditions = []
    if event is not None:
        conditions.append(AuditLog.event == event)
    if email:
        conditions.append(actor.email == email.strip().lower())
    if since is not None:
        conditions.append(AuditLog.created_at >= since)
    if until is not None:
        conditions.append(AuditLog.created_at < until)
    if cursor is not None:
        conditions.append(AuditLog.id < cursor)
    if conditions:
        query = query.where(and_(*conditions))
    rows = list(await db.execute(query.order_by(AuditLog.id.desc()).limit(limit + 1)))
    items = [audit_row(log, mail) for log, mail in rows[:limit]]
    next_cursor = items[-1]["id"] if len(rows) > limit and items else None
    return items, next_cursor
