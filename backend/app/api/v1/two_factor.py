"""Two-factor authentication routes (prefix /auth/2fa). Logic lives in TwoFactorService."""

from typing import Annotated

from fastapi import APIRouter, Depends

from app.api.deps import Client, CurrentAuth, CurrentUser, DbSession, RedisClient
from app.schemas.auth import (
    RecoveryCodesResponse,
    TokenResponse,
    TwoFactorCodeRequest,
    TwoFactorConfirmRequest,
    TwoFactorLoginRequest,
    TwoFactorSetupResponse,
)
from app.services.two_factor import TwoFactorService

router = APIRouter(prefix="/auth/2fa", tags=["two-factor"])


def get_two_factor(db: DbSession, redis: RedisClient, client: Client) -> TwoFactorService:
    """The 2FA service for this request."""
    return TwoFactorService(db, redis, client)


TwoFactor = Annotated[TwoFactorService, Depends(get_two_factor)]


@router.post("/setup", response_model=TwoFactorSetupResponse)
async def setup(user: CurrentUser, service: TwoFactor) -> TwoFactorSetupResponse:
    """Create a secret (not enabled until /verify). Turn otpauth_uri into a QR code."""
    uri, secret = await service.setup(user)
    return TwoFactorSetupResponse(otpauth_uri=uri, secret=secret)


@router.post("/verify", response_model=RecoveryCodesResponse)
async def verify(data: TwoFactorCodeRequest, user: CurrentUser, service: TwoFactor) -> RecoveryCodesResponse:
    """Confirm with a code from the app; enables 2FA and returns 10 recovery codes once."""
    return RecoveryCodesResponse(recovery_codes=await service.verify(user, data.code))


@router.post("/disable", status_code=204)
async def disable(data: TwoFactorConfirmRequest, auth: CurrentAuth, service: TwoFactor) -> None:
    """Turn 2FA off (password + TOTP or recovery code). Other sessions are logged out."""
    await service.disable(auth.user, data.password, data.code, auth.session_id)


@router.post("/recovery-codes/regenerate", response_model=RecoveryCodesResponse)
async def regenerate(data: TwoFactorConfirmRequest, user: CurrentUser, service: TwoFactor) -> RecoveryCodesResponse:
    """Replace all recovery codes; the old ones stop working."""
    return RecoveryCodesResponse(
        recovery_codes=await service.regenerate_recovery_codes(user, data.password, data.code)
    )


@router.post("/login", response_model=TokenResponse)
async def login_second_step(data: TwoFactorLoginRequest, service: TwoFactor) -> TokenResponse:
    """Login step 2: mfa_token from /auth/login plus a TOTP or recovery code."""
    return await service.login(data.mfa_token, data.code)


