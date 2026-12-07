"""Shared API dependencies: client info, the current user and market data."""

import hmac
import uuid
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Header, HTTPException, Path, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import rate_limit
from app.core.config import settings
from app.core.database import get_db
from app.core.redis import get_redis
from app.core.security import TokenError, decode_access_token
from app.models.user import User
from app.providers.registry import Providers, build_providers
from app.services.auth_service import ClientInfo
from app.services.market_data import MarketDataService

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


@dataclass(frozen=True)
class AuthContext:
    """The authenticated user and the session their access token was issued for."""

    user: User
    session_id: uuid.UUID | None


async def get_auth_context(
    db: DbSession,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> AuthContext:
    """Resolve the user from a Bearer access token; reject inactive or deleted users.

    Only tokens of type "access" are accepted, so an mfa_token cannot be used here.
    """
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise _unauthorized()
    try:
        payload = decode_access_token(credentials.credentials)
        user_id = uuid.UUID(payload["sub"])
        session_id = uuid.UUID(payload["sid"]) if payload.get("sid") else None
    except (TokenError, ValueError):
        raise _unauthorized("Invalid or expired token") from None

    user = await db.get(User, user_id)
    if user is None or not user.is_active or user.deleted_at is not None:
        raise _unauthorized("Invalid or expired token")
    return AuthContext(user=user, session_id=session_id)


async def get_current_user(auth: Annotated[AuthContext, Depends(get_auth_context)]) -> User:
    """The authenticated user."""
    return auth.user


CurrentAuth = Annotated[AuthContext, Depends(get_auth_context)]
CurrentUser = Annotated[User, Depends(get_current_user)]


# --- Market data -------------------------------------------------------------


def get_providers(redis: RedisClient) -> Providers:
    """Providers configured in settings (tests override this or the settings)."""
    return build_providers(redis)


def get_market_data(
    db: DbSession, redis: RedisClient, providers: Annotated[Providers, Depends(get_providers)]
) -> MarketDataService:
    """The market data service for this request."""
    return MarketDataService(redis, db, providers)


async def market_rate_limit(user: CurrentUser, redis: RedisClient) -> User:
    """Per-user limit on market data endpoints (fixed 60-second window)."""
    key = f"api:market:user:{user.id}"
    count = await rate_limit.hit(redis, key, 60)
    if count > settings.MARKET_REQUESTS_PER_MINUTE:
        _, retry_after = await rate_limit.get_count(redis, key)
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many requests. Slow down.",
            headers={"Retry-After": str(max(retry_after, 1))},
        )
    return user


MarketData = Annotated[MarketDataService, Depends(get_market_data)]


def symbol_path(
    symbol: Annotated[
        str,
        Path(min_length=1, max_length=16, pattern=r"^[A-Za-z0-9.\-]{1,16}$", examples=["AAPL"]),
    ],
) -> str:
    """Validate a symbol path parameter; lowercase is accepted and uppercased."""
    return symbol.upper()


Symbol = Annotated[str, Depends(symbol_path)]


# --- Telegram bot (internal API) -----------------------------------------------


async def verify_bot_secret(
    x_bot_secret: Annotated[str | None, Header(alias="X-Bot-Secret")] = None,
) -> None:
    """Accept only the bot's shared secret (constant-time compare). User tokens are ignored.

    503 if BOT_API_SECRET is not configured, 401 if the header is missing, 403 if wrong.
    """
    expected = settings.BOT_API_SECRET
    if expected is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Bot API is not configured")
    if not x_bot_secret:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Missing bot secret")
    if not hmac.compare_digest(x_bot_secret.encode(), expected.get_secret_value().encode()):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Invalid bot secret")
