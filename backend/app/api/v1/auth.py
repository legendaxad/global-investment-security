"""Auth routes. Kept thin: all logic lives in app.services.auth_service."""

from fastapi import APIRouter, Response, status

from app.api.deps import Client, DbSession, RedisClient
from app.schemas.auth import (
    LoginRequest,
    MfaRequiredResponse,
    RefreshRequest,
    RegisterRequest,
    RegistrationInfo,
    TokenResponse,
    UserOut,
)
from app.core.config import settings
from app.services import auth_service

router = APIRouter(prefix="/auth", tags=["auth"])


@router.get("/registration", response_model=RegistrationInfo)
async def registration() -> RegistrationInfo:
    """Who may register right now (open, invite or closed)."""
    return RegistrationInfo(mode=settings.registration_mode)


@router.post("/register", response_model=UserOut, status_code=status.HTTP_201_CREATED)
async def register(data: RegisterRequest, db: DbSession, client: Client) -> UserOut:
    """Create an account."""
    user = await auth_service.register(db, data, client)
    return UserOut.model_validate(user)


@router.post("/login", response_model=TokenResponse | MfaRequiredResponse)
async def login(
    data: LoginRequest, db: DbSession, redis: RedisClient, client: Client
) -> TokenResponse | MfaRequiredResponse:
    """Log in with email and password.

    Returns tokens, or, when 2FA is on, {"mfa_required": true, "mfa_token": ...}:
    then send that token and a code to /auth/2fa/login.
    """
    return await auth_service.login(db, redis, data, client)


@router.post("/refresh", response_model=TokenResponse)
async def refresh(data: RefreshRequest, db: DbSession, client: Client) -> TokenResponse:
    """Swap a refresh token for a new access + refresh token pair."""
    return await auth_service.refresh(db, data.refresh_token, client)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(data: RefreshRequest, db: DbSession, client: Client) -> Response:
    """Revoke the session behind this refresh token."""
    await auth_service.logout(db, data.refresh_token, client)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
