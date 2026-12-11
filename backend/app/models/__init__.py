"""All ORM models, imported here so Alembic sees every table."""

from app.models.base import Base
from app.models.features import (
    Alert,
    AlertCondition,
    Notification,
    NotificationChannel,
    NotificationStatus,
    Watchlist,
    WatchlistItem,
)
from app.models.market import CandleInterval, Exchange, PriceCandle, Stock
from app.models.user import (
    AccessRequest,
    AccessRequestStatus,
    AdminCredential,
    AuditEvent,
    AuditLog,
    InviteCode,
    Language,
    PasswordResetToken,
    RecoveryCode,
    Session,
    User,
    UserRole,
)

__all__ = [
    "AccessRequest",
    "AccessRequestStatus",
    "AdminCredential",
    "Alert",
    "AlertCondition",
    "AuditEvent",
    "AuditLog",
    "Base",
    "CandleInterval",
    "Exchange",
    "InviteCode",
    "Language",
    "Notification",
    "PasswordResetToken",
    "NotificationChannel",
    "NotificationStatus",
    "PriceCandle",
    "RecoveryCode",
    "Session",
    "Stock",
    "User",
    "UserRole",
    "Watchlist",
    "WatchlistItem",
]
