"""Shared API dependencies: client info and the current user."""

import uuid
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.redis import get_redis
from app.core.security import TokenError, decode_access_token
from app.models.user import User
from app.services.auth_service import ClientInfo

DbSession = Annotated[AsyncSession, Depends(get_db)]
RedisClient = Annotated[Redis, Depends(get_redis)]

_bearer = HTTPBearer(auto_error=False)


def get_client_info(request: Request) -> ClientInfo:
    """Return the caller's ip and user agent.

    We use request.client.host, the address of the direct TCP peer. Once the API runs
    behind Nginx, that peer is the proxy, so the real ip must come from X-Forwarded-For.
    Do NOT read that header here: clients can forge it. Instead run uvicorn with
    --proxy-headers --forwarded-allow-ips=<nginx ip>, so only the trusted proxy's
    header is applied and request.client.host becomes the real client ip.
    """
    ip = request.client.host if request.client else None
    return ClientInfo(ip=ip, user_agent=request.headers.get("user-agent"))


Client = Annotated[ClientInfo, Depends(get_client_info)]


def _unauthorized(detail: str = "Not authenticated") -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


async def get_current_user(
    db: DbSession,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> User:
    """Resolve the user from a Bearer access token; reject inactive or deleted users."""
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise _unauthorized()
    try:
        payload = decode_access_token(credentials.credentials)
        user_id = uuid.UUID(payload["sub"])
    except (TokenError, ValueError):
        raise _unauthorized("Invalid or expired token") from None

    user = await db.get(User, user_id)
    if user is None or not user.is_active or user.deleted_at is not None:
        raise _unauthorized("Invalid or expired token")
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]
