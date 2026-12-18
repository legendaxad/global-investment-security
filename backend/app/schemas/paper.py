"""Schemas for paper trading (virtual money only). Amounts are JSON numbers in virtual US dollars."""

import uuid
from dataclasses import asdict
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from typing_extensions import Annotated

from app.models.paper import PaperOrderSide, PaperOrderStatus
from app.schemas.features import SymbolStr, UtcDatetime
from app.services.paper import Estimate, OrderView, PortfolioView

SIMULATION_NOTICE = "Simulation · virtual money. No real trading, no deposits, no prizes, no real money."

ClientOrderId = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{8,64}$")]
Qty = Annotated[int, Field(ge=1, le=10_000_000)]


def _num(value: Decimal | None) -> float | None:
    return float(value) if value is not None else None


def _floats(data: dict[str, Any]) -> dict[str, Any]:
    return {k: (float(v) if isinstance(v, Decimal) else v) for k, v in data.items()}


class OrderCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    symbol: SymbolStr
    side: PaperOrderSide
    qty: Qty
    # Any random id the client makes per ticket: a retried request returns the same order.
    client_order_id: ClientOrderId | None = None


class OrderPreview(BaseModel):
    model_config = ConfigDict(extra="forbid")

    symbol: SymbolStr
    side: PaperOrderSide
    qty: Qty


class ResetRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirm: Literal[True]


class OrderOut(BaseModel):
    id: int
    symbol: str
    name: str
    side: PaperOrderSide
    qty: int
    status: PaperOrderStatus
    est_price: float
    reserved_amount: float
    fill_price: float | None
    amount: float | None
    fee: float | None
    realized_pnl: float | None
    reject_reason: str | None
    client_order_id: str | None
    submitted_at: UtcDatetime
    fill_after: UtcDatetime
    expires_at: UtcDatetime
    closed_at: UtcDatetime | None

    @classmethod
    def from_view(cls, view: OrderView) -> "OrderOut":
        return cls.model_validate(_floats(asdict(view)))


class OrdersResponse(BaseModel):
    items: list[OrderOut]
    next_cursor: int | None
    notice: str = SIMULATION_NOTICE


class PositionOut(BaseModel):
    symbol: str
    name: str
    qty: int
    reserved_qty: int
    avg_cost: float
    cost_basis: float
    price: float | None
    price_as_of: UtcDatetime | None
    price_stale: bool
    market_value: float
    unrealized_pnl: float | None
    unrealized_pnl_pct: float | None
    realized_pnl: float
    industry: str | None = None


class MarketStatus(BaseModel):
    is_open: bool
    closes_at: datetime | None
    next_open: datetime | None


class PortfolioOut(BaseModel):
    id: uuid.UUID
    created_at: UtcDatetime
    starting_cash: float
    cash: float
    reserved_cash: float
    available_cash: float
    positions_value: float
    equity: float
    realized_pnl: float
    unrealized_pnl: float
    total_pnl: float
    total_pnl_pct: float
    positions: list[PositionOut]
    pending_orders: list[OrderOut]
    market: MarketStatus
    resets_left: int
    next_reset_at: UtcDatetime | None
    rules: dict[str, Any]
    notice: str = SIMULATION_NOTICE

    @classmethod
    def from_view(cls, view: PortfolioView) -> "PortfolioOut":
        data = _floats({k: getattr(view, k) for k in view.__dataclass_fields__})
        data["positions"] = [_floats(asdict(p)) for p in view.positions]
        data["pending_orders"] = [OrderOut.from_view(o) for o in view.pending_orders]
        return cls.model_validate(data)


class EstimateOut(BaseModel):
    symbol: str
    name: str
    side: PaperOrderSide
    qty: int
    quote_price: float
    price: float
    amount: float
    fee: float
    total: float
    reserve: float
    quote_as_of: UtcDatetime
    quote_stale: bool
    fill_after: UtcDatetime
    market_open: bool
    notice: str = SIMULATION_NOTICE

    @classmethod
    def from_estimate(cls, est: Estimate) -> "EstimateOut":
        return cls.model_validate(_floats(asdict(est)))


class PaperStatus(BaseModel):
    """Whether paper trading is open to the caller (the website shows or hides it)."""

    enabled: bool


class BotOrderPrepare(BaseModel):
    model_config = ConfigDict(extra="forbid")

    symbol: SymbolStr
    side: PaperOrderSide
    qty: Qty


class BotPrepared(BaseModel):
    token: str
    expires_in: int
    estimate: EstimateOut | None = None
    resets_left: int | None = None


class BotConfirmed(BaseModel):
    action: Literal["order", "reset"]
    order: OrderOut | None = None


class BotForgotOut(BaseModel):
    link: str
    minutes: int


class LeaderboardEntry(BaseModel):
    rank: int
    nickname: str
    return_pct: float
    positions: int
    since: str  # the date the current virtual portfolio started


class LeaderboardOut(BaseModel):
    """Top players, your own row (if you joined) and your nickname. Virtual money only."""

    entries: list[LeaderboardEntry]
    me: LeaderboardEntry | None
    nickname: str | None
    players: int
    as_of: datetime


class LeaderboardJoin(BaseModel):
    """nickname: join or rename; null: leave the leaderboard."""

    model_config = ConfigDict(extra="forbid")

    nickname: str | None = Field(default=None, max_length=40)
