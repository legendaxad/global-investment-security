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
    false,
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


class User(TimestampMixin, Base):
    """A registered account. Soft-deleted via deleted_at."""

    __tablename__ = "users"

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
