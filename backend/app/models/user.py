"""Users, login sessions and audit logs."""

import enum
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    LargeBinary,
    String,
    Text,
    false,
    text,
    true,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import BigIntPK, CreatedAtMixin, TimestampMixin, Base, pg_enum


class Language(enum.StrEnum):
    """Supported interface languages."""

    uz = "uz"
    ko = "ko"
    en = "en"
    ru = "ru"


class AuditEvent(enum.StrEnum):
    """Security-relevant events written to audit_logs."""

    register = "register"
    login_success = "login_success"
    login_failed = "login_failed"
    login_rate_limited = "login_rate_limited"
    logout = "logout"
    refresh = "refresh"
    refresh_reuse_detected = "refresh_reuse_detected"
    password_changed = "password_changed"
    two_fa_setup_started = "2fa_setup_started"
    two_fa_enabled = "2fa_enabled"
    two_fa_disabled = "2fa_disabled"
    two_fa_failed = "2fa_failed"
    recovery_code_used = "recovery_code_used"
    telegram_linked = "telegram_linked"
    telegram_unlinked = "telegram_unlinked"
    account_deleted = "account_deleted"
    access_requested = "access_requested"
    # Superadmin (/admin and the bot's admin commands)
    admin_role_changed = "admin_role_changed"
    admin_password_set = "admin_password_set"
    admin_login_success = "admin_login_success"
    admin_login_failed = "admin_login_failed"
    admin_locked = "admin_locked"
    admin_logout = "admin_logout"
    admin_bot_unlock = "admin_bot_unlock"
    admin_bot_unlock_failed = "admin_bot_unlock_failed"
    admin_bot_lock = "admin_bot_lock"
    admin_access_denied = "admin_access_denied"
    admin_invite_created = "admin_invite_created"
    admin_invite_revoked = "admin_invite_revoked"
    admin_user_disabled = "admin_user_disabled"
    admin_user_enabled = "admin_user_enabled"
    admin_sessions_revoked = "admin_sessions_revoked"
    admin_request_approved = "admin_request_approved"
    admin_request_rejected = "admin_request_rejected"
    # v1.1.1
    signup_cap_reached = "signup_cap_reached"
    admin_reset_link_created = "admin_reset_link_created"
    password_reset = "password_reset"
    admin_broadcast = "admin_broadcast"
    announcements_changed = "announcements_changed"
    # v1.2.0
    paper_reset = "paper_reset"
    forgot_password_requested = "forgot_password_requested"
    # v1.6.0
    community_post_removed = "community_post_removed"
    community_report_dismissed = "community_report_dismissed"


class UserRole(enum.StrEnum):
    """user, or superadmin: exactly one account at most (a partial unique index), set by CLI only."""

    user = "user"
    superadmin = "superadmin"


SUPERADMIN_ONLY = text("role = 'superadmin'")


class User(TimestampMixin, Base):
    """A registered account. Soft-deleted via deleted_at."""

    __tablename__ = "users"
    # At most ONE superadmin: a second row with role='superadmin' violates this index.
    __table_args__ = (
        Index(
            "uq_users_single_superadmin", "role", unique=True,
            postgresql_where=SUPERADMIN_ONLY, sqlite_where=SUPERADMIN_ONLY,
        ),
        # Leaderboard nicknames are unique whatever their case ("Bull" and "bull" clash).
        Index("uq_users_leaderboard_nickname_lower", text("lower(leaderboard_nickname)"), unique=True),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(String(320), unique=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    display_name: Mapped[str] = mapped_column(String(60), nullable=False)
    language: Mapped[Language] = mapped_column(
        pg_enum(Language, "language"), default=Language.en, server_default=Language.en.value
    )
    timezone: Mapped[str] = mapped_column(
        String(64), default="Asia/Seoul", server_default="Asia/Seoul"
    )
    totp_secret_enc: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    is_2fa_enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    # Last accepted TOTP time step: a code from this step or earlier is a replay.
    totp_last_used_step: Mapped[int | None] = mapped_column(BigInteger)
    telegram_id: Mapped[int | None] = mapped_column(BigInteger, unique=True, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    email_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Never settable through the API: only `python -m app.scripts.set_role` (scripts/admin.sh).
    role: Mapped[UserRole] = mapped_column(
        pg_enum(UserRole, "user_role"), default=UserRole.user, server_default=UserRole.user.value, nullable=False
    )
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Announcements from the superadmin (/broadcast) on Telegram. Off: /notify_off or Settings.
    announcements_enabled: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default=true(), nullable=False
    )
    # Paper trading leaderboard: set = joined under this public nickname; NULL = not listed.
    leaderboard_nickname: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # A Telegram message the evening before a watchlist stock reports earnings. Off in Settings.
    earnings_reminders: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default=true(), nullable=False
    )
    # A Telegram message the evening before a held or watched stock goes ex-dividend. Opt-in.
    dividend_reminders: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=false(), nullable=False
    )


class Session(CreatedAtMixin, Base):
    """A refresh-token session. Only the SHA-256 hash of the token is stored."""

    __tablename__ = "sessions"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    refresh_token_hash: Mapped[str] = mapped_column(
        String(64), unique=True, index=True, nullable=False
    )
    device_name: Mapped[str | None] = mapped_column(String(100))
    ip: Mapped[str | None] = mapped_column(String(45))
    user_agent: Mapped[str | None] = mapped_column(String(255))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    replaced_by_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("sessions.id", ondelete="SET NULL")
    )
    # Superadmin only: /admin is unlocked (admin password + TOTP) until this time. Fixed, never
    # extended; a refresh copies it to the new session unchanged; logout and "lock" clear it.
    admin_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AuditLog(CreatedAtMixin, Base):
    """Append-only record of security events. Never contains passwords or tokens."""

    __tablename__ = "audit_logs"
    __table_args__ = (Index("ix_audit_logs_user_id_created_at", "user_id", "created_at"),)

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    event: Mapped[AuditEvent] = mapped_column(pg_enum(AuditEvent, "audit_event"), nullable=False)
    ip: Mapped[str | None] = mapped_column(String(45))
    user_agent: Mapped[str | None] = mapped_column(String(255))
    details: Mapped[dict[str, Any] | None] = mapped_column(JSON)


class RecoveryCode(CreatedAtMixin, Base):
    """A one-time 2FA recovery code. Only an Argon2 hash is stored."""

    __tablename__ = "user_recovery_codes"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    code_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class InviteCode(CreatedAtMixin, Base):
    """A single-use registration invite (REGISTRATION_MODE=invite).

    Only the SHA-256 hash of the code is stored: the plain code is shown once, when it is created.
    """

    __tablename__ = "invite_codes"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    code_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    # A reminder for the admin ("for the beta testers"): don't put personal data here.
    note: Mapped[str | None] = mapped_column(String(100))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    used_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    # The first 4 characters of the code, so the admin list can tell invites apart.
    code_prefix: Mapped[str | None] = mapped_column(String(4))
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )


class AdminCredential(TimestampMixin, Base):
    """The superadmin's separate admin password (Argon2id). Set by CLI only, never via the API."""

    __tablename__ = "admin_credentials"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)


class AccessRequestStatus(enum.StrEnum):
    pending = "pending"
    approved = "approved"
    rejected = "rejected"


class AccessRequest(CreatedAtMixin, Base):
    """Someone asking for an invite on /request-access. Approving creates a 14-day invite."""

    __tablename__ = "access_requests"
    __table_args__ = (Index("ix_access_requests_status_created_at", "status", "created_at"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    email: Mapped[str] = mapped_column(String(320), nullable=False, index=True)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    telegram_username: Mapped[str | None] = mapped_column(String(32))
    language: Mapped[Language] = mapped_column(pg_enum(Language, "language"), nullable=False)
    status: Mapped[AccessRequestStatus] = mapped_column(
        pg_enum(AccessRequestStatus, "access_request_status"),
        default=AccessRequestStatus.pending,
        server_default=AccessRequestStatus.pending.value,
        nullable=False,
    )
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decided_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    invite_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("invite_codes.id", ondelete="SET NULL"))
    decision_note: Mapped[str | None] = mapped_column(String(200))


class PasswordResetToken(CreatedAtMixin, Base):
    """A one-time password reset link, made by the superadmin and handed to the user by hand.

    Only the SHA-256 hash of the token is stored. Using it sets a new password and ends every
    session; making a new one for the same user cancels the older ones.
    """

    __tablename__ = "password_reset_tokens"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
