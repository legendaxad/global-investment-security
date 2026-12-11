"""Schemas for /api/v1/admin/*, the public access request form and the bot's admin routes."""

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, StringConstraints, field_validator

from app.models.user import Language

Note = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class AdminSessionOut(BaseModel):
    two_factor_enabled: bool
    password_set: bool
    unlocked: bool
    expires_at: datetime | None
    locked_seconds: int
    session_minutes: int
    # The website hides the Invites tab when sign-up is open (invites still work).
    registration_mode: Literal["open", "invite", "closed"] = "invite"


class AdminUnlockRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    password: Annotated[str, Field(min_length=1, max_length=256)]
    code: Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^\d{6}$")]


# --- invites ---------------------------------------------------------------------------------


class InviteCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    count: Annotated[int, Field(ge=1, le=20)] = 1
    days: Annotated[int, Field(ge=1, le=90)] | None = 14  # null = never expires
    note: Note | None = None


class InviteOut(BaseModel):
    id: uuid.UUID
    prefix: str | None
    note: str | None
    status: Literal["unused", "used", "expired", "revoked"]
    created_at: datetime
    expires_at: datetime | None
    used_at: datetime | None
    used_by_email: str | None
    revoked_at: datetime | None


class CreatedInviteOut(InviteOut):
    """Only in the create / approve response: the full code is never shown again."""

    code: str
    link: str


class InvitesResponse(BaseModel):
    items: list[InviteOut]


class CreatedInvitesResponse(BaseModel):
    items: list[CreatedInviteOut]


# --- access requests -------------------------------------------------------------------------


class AccessRequestCreate(BaseModel):
    """The public /request-access form. `website` is a honeypot: people leave it empty."""

    model_config = ConfigDict(extra="forbid")

    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
    email: EmailStr
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
    telegram_username: Annotated[str, StringConstraints(strip_whitespace=True, max_length=33)] | None = None
    language: Language = Language.en
    website: Annotated[str, StringConstraints(max_length=200)] | None = None
    # Cloudflare Turnstile token; required when TURNSTILE_SECRET_KEY is set.
    captcha_token: Annotated[str, StringConstraints(strip_whitespace=True, max_length=2048)] | None = None

    @field_validator("telegram_username")
    @classmethod
    def _username(cls, value: str | None) -> str | None:
        if not value:
            return None
        value = value.removeprefix("@")
        if not (5 <= len(value) <= 32) or not all(c.isascii() and (c.isalnum() or c == "_") for c in value):
            raise ValueError("a Telegram username is 5-32 letters, digits or _")
        return value


class AccessRequestReceived(BaseModel):
    status: Literal["received"] = "received"


class AccessRequestOut(BaseModel):
    id: uuid.UUID
    name: str
    email: str
    reason: str
    telegram_username: str | None
    language: str
    status: Literal["pending", "approved", "rejected"]
    created_at: datetime
    decided_at: datetime | None
    decision_note: str | None
    has_account: bool
    invite: InviteOut | None


class AccessRequestsResponse(BaseModel):
    items: list[AccessRequestOut]


class RejectRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    note: Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)] | None = None


class ApprovedRequestOut(BaseModel):
    request: AccessRequestOut
    invite: CreatedInviteOut


# --- users -----------------------------------------------------------------------------------


class AdminUserOut(BaseModel):
    """Never password hashes, TOTP secrets, recovery codes or Telegram ids."""

    id: uuid.UUID
    email: str
    display_name: str
    created_at: datetime
    last_login_at: datetime | None
    is_2fa_enabled: bool
    telegram_linked: bool
    role: Literal["user", "superadmin"]
    is_active: bool


class AdminUsersResponse(BaseModel):
    items: list[AdminUserOut]
    total: int
    page: int
    limit: int


class SessionsRevoked(BaseModel):
    revoked: int


# --- audit -----------------------------------------------------------------------------------


class AuditOut(BaseModel):
    id: int
    event: str
    created_at: datetime
    email: str | None
    ip: str | None
    details: dict[str, Any] | None


class AuditPage(BaseModel):
    items: list[AuditOut]
    next_cursor: int | None


# --- status ----------------------------------------------------------------------------------


class StatusResponse(BaseModel):
    """See app.services.admin_status for every field. Sections are kept as plain objects."""

    generated_at: datetime
    level: str
    services: list[dict[str, Any]]
    database: dict[str, Any]
    redis: dict[str, Any]
    providers: dict[str, Any]
    alerts: dict[str, Any]
    security: dict[str, Any]
    host: dict[str, Any]
    app: dict[str, Any]
    paper: dict[str, Any] | None = None  # v1.2.0


# --- bot (internal) --------------------------------------------------------------------------


class BotAdminState(BaseModel):
    unlocked: bool
    seconds_left: int
    locked_seconds: int
    method: Literal["totp", "password"]


class BotUnlockRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    secret: Annotated[str, Field(min_length=1, max_length=256)]


class BotInviteCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    days: Annotated[int, Field(ge=1, le=90)] | None = 14
    note: Note | None = None


class BotHeartbeat(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: Literal["polling", "webhook"] | None = None


# --- the superadmin's Telegram dashboard (v1.1.1) ---------------------------------------------


class AdminUserDetail(AdminUserOut):
    """/user in the bot. Still never password hashes, secrets or Telegram ids."""

    language: str
    timezone: str
    announcements_enabled: bool
    active_sessions: int
    alerts: int
    watchlists: int


class BotUsersPage(BaseModel):
    items: list[AdminUserOut]
    total: int
    page: int
    pages: int


class BotUserLookup(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=320)]


class BotPrepareAction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["disable", "enable", "revoke", "reset"]


class BotBroadcastPrepare(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]


class PreparedOut(BaseModel):
    token: str
    action: Literal["disable", "enable", "revoke", "reset", "broadcast"]
    expires_in: int
    email: str | None = None
    display_name: str | None = None
    is_active: bool | None = None
    recipients: int | None = None
    text: str | None = None


class ConfirmedOut(BaseModel):
    action: Literal["disable", "enable", "revoke", "reset", "broadcast"]
    user: AdminUserDetail | None = None
    sessions_revoked: int | None = None
    link: str | None = None
    expires_at: datetime | None = None
    recipients: int | None = None


class BotAuditItem(BaseModel):
    """An audit row for the bot: no details (they can hold Telegram ids)."""

    id: int
    event: str
    created_at: datetime
    email: str | None
    ip: str | None


class BotAuditResponse(BaseModel):
    items: list[BotAuditItem]


class BotStatsOut(BaseModel):
    text: str
    data: dict[str, Any]
