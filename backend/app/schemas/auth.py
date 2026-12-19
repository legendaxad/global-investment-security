"""Request and response schemas for auth and user endpoints."""

import uuid
from functools import lru_cache
from zoneinfo import available_timezones
from datetime import datetime
from typing import Annotated, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    SerializerFunctionWrapHandler,
    StringConstraints,
    model_serializer,
    model_validator,
)

from app.core.config import settings
from app.models.user import Language

Password = Annotated[str, Field(min_length=10, max_length=128)]
DisplayName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]
RefreshTokenStr = Annotated[str, StringConstraints(min_length=20, max_length=256)]


CaptchaToken = Annotated[str, StringConstraints(strip_whitespace=True, max_length=2048)]


class RegisterRequest(BaseModel):
    """New account details."""

    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    password: Password
    display_name: DisplayName
    language: Language = Language.en
    # Required when REGISTRATION_MODE=invite, ignored otherwise.
    invite_code: Annotated[str, StringConstraints(strip_whitespace=True, max_length=40)] | None = None
    # Cloudflare Turnstile token; required when TURNSTILE_SECRET_KEY is set.
    captcha_token: CaptchaToken | None = None

    @model_validator(mode="after")
    def _password_not_email(self) -> "RegisterRequest":
        """Reject a password that is the same as the email address."""
        if self.password.strip().lower() == str(self.email).lower():
            raise ValueError("Password must not be the same as the email address")
        return self


class ForgotPasswordRequest(BaseModel):
    """POST /auth/forgot-password: the account's email (and the Turnstile token when enabled)."""

    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    captcha_token: CaptchaToken | None = None


class PasswordResetRequest(BaseModel):
    """POST /auth/password-reset: the token from a reset link and the new password."""

    model_config = ConfigDict(extra="forbid")

    token: Annotated[str, StringConstraints(strip_whitespace=True, min_length=20, max_length=100,
                                            pattern=r"^[A-Za-z0-9_-]+$")]
    password: Password


class RegistrationInfo(BaseModel):
    """Whether the sign-up page shows the form, an invite code field, or a 'closed' notice."""

    mode: Literal["open", "invite", "closed"]


class LoginRequest(BaseModel):
    """Email + password login."""

    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    # Only a length cap here: old accounts must still be able to log in if rules change.
    password: Annotated[str, Field(min_length=1, max_length=128)]


class RefreshRequest(BaseModel):
    """A refresh token, for /refresh and /logout."""

    model_config = ConfigDict(extra="forbid")

    refresh_token: RefreshTokenStr


class TokenResponse(BaseModel):
    """Tokens returned after login or refresh."""

    access_token: str
    refresh_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int = Field(description="Access token lifetime in seconds")


class MfaRequiredResponse(BaseModel):
    """Login step 1 succeeded for a 2FA user: send the code to /auth/2fa/login."""

    mfa_required: Literal[True] = True
    mfa_token: str
    expires_in: int = Field(default=300, description="mfa_token lifetime in seconds")


# --- Two-factor authentication ------------------------------------------------

TwoFactorCode = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=6, max_length=12, pattern=r"^[A-Za-z0-9\- ]+$")
]


class TwoFactorSetupResponse(BaseModel):
    """Show the secret as a QR code (otpauth_uri) or for manual entry."""

    otpauth_uri: str
    secret: str


class TwoFactorCodeRequest(BaseModel):
    """A 6-digit authenticator code."""

    model_config = ConfigDict(extra="forbid")

    code: TwoFactorCode


class TwoFactorConfirmRequest(BaseModel):
    """Password plus a TOTP or recovery code, for sensitive 2FA changes."""

    model_config = ConfigDict(extra="forbid")

    password: Annotated[str, Field(min_length=1, max_length=128)]
    code: TwoFactorCode


class TwoFactorLoginRequest(BaseModel):
    """Login step 2: the mfa_token from /auth/login plus a TOTP or recovery code."""

    model_config = ConfigDict(extra="forbid")

    mfa_token: Annotated[str, StringConstraints(min_length=20, max_length=2048)]
    code: TwoFactorCode


class RecoveryCodesResponse(BaseModel):
    """Shown once. Store them somewhere safe; each works one time."""

    recovery_codes: list[str]


class UserOut(BaseModel):
    """Public view of a user. Never includes password hashes, 2FA secrets or the telegram id."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: EmailStr
    display_name: str
    language: Language
    timezone: str
    is_2fa_enabled: bool
    telegram_linked: bool = False
    announcements_enabled: bool = True
    earnings_reminders: bool = True
    dividend_reminders: bool = False
    email_verified_at: datetime | None
    created_at: datetime
    # Only present (true) for the superadmin, so the site can show the Admin link; a normal
    # account's profile doesn't mention roles at all.
    is_superadmin: bool = False
    # Whether the paper trading simulator is open to this account (PAPER_TRADING_ENABLED).
    paper_trading: bool = False

    @model_validator(mode="before")
    @classmethod
    def _telegram_linked(cls, value: object) -> object:
        """Expose only whether Telegram is linked, never the id itself."""
        if hasattr(value, "telegram_id") and not isinstance(value, dict):
            return {
                field: getattr(value, field)
                for field in ("id", "email", "display_name", "language", "timezone", "is_2fa_enabled",
                              "announcements_enabled", "earnings_reminders", "dividend_reminders", "email_verified_at",
                              "created_at")
            } | {
                "telegram_linked": value.telegram_id is not None,
                "is_superadmin": getattr(value, "role", None) == "superadmin",
                "paper_trading": settings.paper_enabled_for(str(getattr(value, "role", "") or "")),
            }
        return value

    @model_serializer(mode="wrap")
    def _hide_role(self, handler: SerializerFunctionWrapHandler) -> dict[str, object]:
        data = handler(self)
        if not data.get("is_superadmin"):
            data.pop("is_superadmin", None)
        return data


@lru_cache(maxsize=1)
def _iana_zones() -> frozenset[str]:
    return frozenset(available_timezones())


def _check_timezone(value: str) -> str:
    if value not in _iana_zones():
        raise ValueError("timezone must be an IANA time zone such as Asia/Seoul")
    return value


Timezone = Annotated[str, StringConstraints(strip_whitespace=True, max_length=64), AfterValidator(_check_timezone)]


class UserUpdate(BaseModel):
    """PATCH /users/me: any subset of these fields."""

    model_config = ConfigDict(extra="forbid")

    display_name: DisplayName | None = None
    language: Language | None = None
    timezone: Timezone | None = None
    # Announcements from the site on Telegram (the bot's /notify_off and /notify_on).
    announcements_enabled: bool | None = None
    # Telegram reminders the evening before a watchlist stock reports earnings.
    earnings_reminders: bool | None = None
    # Telegram reminders the evening before a held or watched stock goes ex-dividend (off by default).
    dividend_reminders: bool | None = None


class DeleteAccountRequest(BaseModel):
    """POST /users/me/delete: the password, plus a 2FA or recovery code when 2FA is on."""

    model_config = ConfigDict(extra="forbid")

    password: Annotated[str, Field(min_length=1, max_length=128)]
    code: TwoFactorCode | None = None
