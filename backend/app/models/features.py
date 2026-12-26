"""User features: watchlists, price alerts and notifications (no real trading)."""

import enum
import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    false,
    func,
    text,
    true,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import BigIntPK, Base, CreatedAtMixin, pg_enum, utcnow


class AlertCondition(enum.StrEnum):
    """When an alert fires."""

    price_above = "price_above"
    price_below = "price_below"
    pct_change_up = "pct_change_up"
    pct_change_down = "pct_change_down"


class NotificationChannel(enum.StrEnum):
    """Where a notification is delivered."""

    telegram = "telegram"
    push = "push"
    email = "email"


class NotificationStatus(enum.StrEnum):
    """Delivery state of a notification."""

    queued = "queued"
    sent = "sent"
    failed = "failed"
    expired = "expired"  # too old to be useful; never sent


class Watchlist(CreatedAtMixin, Base):
    """A named list of stocks a user follows."""

    __tablename__ = "watchlists"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    name: Mapped[str] = mapped_column(String(50), nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # Shown on the owner's community profile, if that is public too.
    is_public: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false(), nullable=False)


class WatchlistItem(Base):
    """A stock inside a watchlist."""

    __tablename__ = "watchlist_items"

    watchlist_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("watchlists.id", ondelete="CASCADE"), primary_key=True
    )
    stock_id: Mapped[int] = mapped_column(
        ForeignKey("stocks.id", ondelete="CASCADE"), primary_key=True
    )
    added_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, server_default=func.now(), nullable=False
    )
    sort_order: Mapped[int] = mapped_column(Integer, default=0, server_default="0")


class Alert(CreatedAtMixin, Base):
    """A price alert set by a user."""

    __tablename__ = "alerts"
    __table_args__ = (Index("ix_alerts_stock_id_is_active", "stock_id", "is_active"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    stock_id: Mapped[int] = mapped_column(
        ForeignKey("stocks.id", ondelete="CASCADE"), nullable=False
    )
    condition: Mapped[AlertCondition] = mapped_column(
        pg_enum(AlertCondition, "alert_condition"), nullable=False
    )
    threshold: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    channel: Mapped[NotificationChannel] = mapped_column(
        pg_enum(NotificationChannel, "notification_channel"),
        default=NotificationChannel.telegram,
        server_default=NotificationChannel.telegram.value,
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    cooldown_minutes: Mapped[int] = mapped_column(Integer, default=60, server_default="60")
    last_triggered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Notification(CreatedAtMixin, Base):
    """A message sent (or queued) to a user."""

    __tablename__ = "notifications"
    __table_args__ = (
        Index("ix_notifications_user_id_created_at", "user_id", "created_at"),
        # The delivery worker scans only queued rows; keep that index small.
        Index(
            "ix_notifications_queued",
            "channel",
            "id",
            postgresql_where=text("status = 'queued'"),
            sqlite_where=text("status = 'queued'"),
        ),
    )

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    alert_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("alerts.id", ondelete="SET NULL")
    )
    channel: Mapped[NotificationChannel] = mapped_column(
        pg_enum(NotificationChannel, "notification_channel"), nullable=False
    )
    message: Mapped[str] = mapped_column(Text, nullable=False)  # English text
    # Structured alert facts (app.services.alert_messages.AlertData), rendered in the user's
    # language at send time. NULL for rows created before it existed: `message` is sent.
    data: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    status: Mapped[NotificationStatus] = mapped_column(
        pg_enum(NotificationStatus, "notification_status"),
        default=NotificationStatus.queued,
        server_default=NotificationStatus.queued.value,
    )
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Delivery attempts that failed with a retryable error; failed after NOTIFY_MAX_ATTEMPTS.
    attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    # Not retried before this time (backoff after a failed attempt).
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
