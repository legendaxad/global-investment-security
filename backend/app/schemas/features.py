"""Schemas for watchlists, alerts and notifications."""

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator

from app.models.base import as_utc
from app.models.features import AlertCondition, NotificationChannel, NotificationStatus
from app.providers.base import Quote
from app.services.alerts import AlertView, threshold_error
from app.services.market_data import DISCLAIMER
from app.services.watchlists import WatchlistEntry

# Lowercase is accepted and uppercased (the pattern runs before the uppercasing).
SymbolStr = Annotated[
    str,
    StringConstraints(strip_whitespace=True, pattern=r"^[A-Za-z0-9.\-]{1,16}$"),
    AfterValidator(str.upper),
]
WatchlistName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=50)]
Threshold = Annotated[Decimal, Field(gt=0, max_digits=18, decimal_places=4)]
Cooldown = Annotated[int, Field(ge=5, le=1440)]
# Always timezone-aware UTC in responses (SQLite returns naive datetimes).
UtcDatetime = Annotated[datetime, AfterValidator(as_utc)]


# --- watchlists -----------------------------------------------------------------


class WatchlistCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: WatchlistName


class WatchlistUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: WatchlistName | None = None
    sort_order: Annotated[int, Field(ge=0, le=10_000)] | None = None


class WatchlistOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    sort_order: int
    item_count: int = 0
    created_at: UtcDatetime


class WatchlistsResponse(BaseModel):
    items: list[WatchlistOut]


class WatchlistItemCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    symbol: SymbolStr


class WatchlistItemOut(BaseModel):
    symbol: str
    name: str
    exchange: str
    sort_order: int
    quote: Quote | None
    stale: bool = False


class WatchlistDetail(WatchlistOut):
    items: list[WatchlistItemOut]
    disclaimer: str = DISCLAIMER

    @classmethod
    def build(cls, watchlist: object, entries: "list[WatchlistEntry]") -> "WatchlistDetail":
        base = WatchlistOut.model_validate(watchlist).model_copy(update={"item_count": len(entries)})
        return cls(**base.model_dump(), items=[WatchlistItemOut(**vars(e)) for e in entries])


class WatchlistReorder(BaseModel):
    model_config = ConfigDict(extra="forbid")

    symbols: Annotated[list[SymbolStr], Field(min_length=1, max_length=50)]

    @field_validator("symbols")
    @classmethod
    def _no_duplicates(cls, value: list[str]) -> list[str]:
        if len(set(value)) != len(value):
            raise ValueError("symbols must not repeat")
        return value


# --- alerts ----------------------------------------------------------------------


class AlertCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    symbol: SymbolStr
    condition: AlertCondition
    threshold: Threshold
    channel: NotificationChannel = NotificationChannel.telegram
    cooldown_minutes: Cooldown = 60

    @model_validator(mode="after")
    def _threshold_fits_condition(self) -> "AlertCreate":
        """pct conditions: 0.1-50; price conditions: 0.01-1,000,000."""
        if (error := threshold_error(self.condition, self.threshold)) is not None:
            raise ValueError(error)
        return self


class AlertUpdate(BaseModel):
    """Only these fields can change; the symbol and condition are fixed."""

    model_config = ConfigDict(extra="forbid")

    threshold: Threshold | None = None
    cooldown_minutes: Cooldown | None = None
    is_active: bool | None = None


class AlertOut(BaseModel):
    id: uuid.UUID
    symbol: str
    condition: AlertCondition
    threshold: float
    channel: NotificationChannel
    cooldown_minutes: int
    is_active: bool
    last_triggered_at: UtcDatetime | None
    created_at: UtcDatetime
    current_price: float | None = None

    @classmethod
    def from_view(cls, view: AlertView) -> "AlertOut":
        a = view.alert
        return cls(
            id=a.id,
            symbol=view.symbol,
            condition=a.condition,
            threshold=float(a.threshold),
            channel=a.channel,
            cooldown_minutes=a.cooldown_minutes,
            is_active=a.is_active,
            last_triggered_at=a.last_triggered_at,
            created_at=a.created_at,
            current_price=view.current_price,
        )


class AlertsResponse(BaseModel):
    items: list[AlertOut]
    disclaimer: str = DISCLAIMER


# --- notifications ---------------------------------------------------------------


class NotificationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    alert_id: uuid.UUID | None
    channel: NotificationChannel
    message: str
    data: dict[str, Any] | None = Field(
        default=None, description="Alert facts (symbol, condition, threshold, price, change_pct) for localized display"
    )
    status: NotificationStatus
    created_at: UtcDatetime
    sent_at: UtcDatetime | None
    read_at: UtcDatetime | None


class NotificationsResponse(BaseModel):
    items: list[NotificationOut]
    next_cursor: str | None = Field(description="Pass as ?before= to get the next page; null at the end")
