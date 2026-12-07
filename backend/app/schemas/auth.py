"""Request and response schemas for auth and user endpoints."""

import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, StringConstraints, model_validator

from app.models.user import Language

Password = Annotated[str, Field(min_length=10, max_length=128)]
DisplayName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]
RefreshTokenStr = Annotated[str, StringConstraints(min_length=20, max_length=256)]


class RegisterRequest(BaseModel):
    """New account details."""

    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    password: Password
    display_name: DisplayName
    language: Language = Language.en

    @model_validator(mode="after")
    def _password_not_email(self) -> "RegisterRequest":
        """Reject a password that is the same as the email address."""
        if self.password.strip().lower() == str(self.email).lower():
            raise ValueError("Password must not be the same as the email address")
        return self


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


class UserOut(BaseModel):
    """Public view of a user. Never includes password hashes or 2FA secrets."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: EmailStr
    display_name: str
    language: Language
    timezone: str
    is_2fa_enabled: bool
    email_verified_at: datetime | None
    created_at: datetime
