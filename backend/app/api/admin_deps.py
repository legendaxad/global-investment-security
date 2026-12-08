"""Dependencies for /api/v1/admin/*.

Anyone who is not THE superadmin (logged out, a normal user, a disabled account, a bad token)
gets exactly the response of an unknown URL: 404 {"detail": "Not Found"}. The middleware in
app.main also turns a 405 or 422 on these paths into that 404 unless this dependency accepted
the caller, so not even the allowed methods or the request schema give the routes away.
"""

from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials

from app.api.deps import AuthContext, Client, DbSession, RedisClient, _bearer, get_auth_context
from app.core import rate_limit
from app.core.config import settings
from app.models.user import AuditEvent, Session
from app.services import admin_auth
from app.services.audit import write_audit

ADMIN_OK = "admin_ok"


def not_found() -> HTTPException:
    """The same exception Starlette raises for an unknown route."""
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not Found")


async def superadmin_auth(
    request: Request,
    db: DbSession,
    redis: RedisClient,
    client: Client,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> AuthContext:
    """The superadmin's auth context, or a plain 404 for anyone else. Rate limited per minute."""
    try:
        auth = await get_auth_context(db, credentials)
    except HTTPException:
        raise not_found() from None
    if not admin_auth.is_superadmin(auth.user):
        # Audited, at most once per user per 10 minutes, so this can't flood the log.
        if await redis.set(f"admin:denied:{auth.user.id}", "1", nx=True, ex=600):
            await write_audit(db, AuditEvent.admin_access_denied, user_id=auth.user.id, ip=client.ip,
                              user_agent=client.user_agent, details={"path": request.url.path[:120]})
            await db.commit()
        raise not_found()
    setattr(request.state, ADMIN_OK, True)
    # GET /admin/session only says whether /admin is unlocked (the website asks it on every
    # admin page view); it doesn't count. Everything else, data and actions, does.
    if request.method == "GET" and request.url.path.endswith("/admin/session"):
        return auth
    key = f"admin:requests:{auth.user.id}"
    if await rate_limit.hit(redis, key, 60) > settings.ADMIN_REQUESTS_PER_MINUTE:
        _, retry = await rate_limit.get_count(redis, key)
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many requests. Slow down.",
                            headers={"Retry-After": str(max(retry, 1))})
    return auth


SuperAdmin = Annotated[AuthContext, Depends(superadmin_auth)]


async def admin_session(auth: SuperAdmin, db: DbSession) -> AuthContext:
    """The superadmin with 2FA on and /admin unlocked (admin password + code) on this session."""
    if not auth.user.is_2fa_enabled:
        raise admin_auth.TWO_FA_REQUIRED
    session = await db.get(Session, auth.session_id) if auth.session_id else None
    if not admin_auth.session_unlocked(session):
        raise admin_auth.ADMIN_PASSWORD_REQUIRED
    return auth


AdminSession = Annotated[AuthContext, Depends(admin_session)]
