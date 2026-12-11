"""Paper trading (v1.2.0): a virtual-money simulator. No real trading, no deposits, no prizes.

Money is virtual US dollars, stored as NUMERIC with 2 decimals (prices with 4). The cash ledger
holds every cash movement, and `paper_portfolios.cash` must always equal the ledger's sum.
"""

import enum
import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import BigIntPK, Base, CreatedAtMixin, TimestampMixin, pg_enum, utcnow

Money = Numeric(18, 2)
Price = Numeric(18, 4)


class PaperPortfolioStatus(enum.StrEnum):
    active = "active"
    archived = "archived"  # replaced by a reset; kept read-only


class PaperOrderSide(enum.StrEnum):
    buy = "buy"
    sell = "sell"


class PaperOrderStatus(enum.StrEnum):
    pending = "pending"
    filled = "filled"
    rejected = "rejected"  # could not fill (e.g. not enough cash at fill time)
    cancelled = "cancelled"  # by the user, or by a reset
    expired = "expired"  # no fresh quote for PAPER_ORDER_EXPIRY_TRADING_DAYS


class PaperLedgerKind(enum.StrEnum):
    initial = "initial"
    buy = "buy"
    sell = "sell"
    fee = "fee"


class PaperPortfolio(TimestampMixin, Base):
    """A user's virtual account. One active portfolio per user; a reset archives it."""

    __tablename__ = "paper_portfolios"
    __table_args__ = (
        Index(
            "uq_paper_portfolios_active_user",
            "user_id",
            unique=True,
            postgresql_where=text("status = 'active'"),
            sqlite_where=text("status = 'active'"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    status: Mapped[PaperPortfolioStatus] = mapped_column(
        pg_enum(PaperPortfolioStatus, "paper_portfolio_status"),
        default=PaperPortfolioStatus.active,
        server_default=PaperPortfolioStatus.active.value,
        nullable=False,
    )
    starting_cash: Mapped[Decimal] = mapped_column(Money, nullable=False)
    cash: Mapped[Decimal] = mapped_column(Money, nullable=False)  # including reserved cash
    reserved_cash: Mapped[Decimal] = mapped_column(Money, default=0, server_default="0", nullable=False)
    realized_pnl: Mapped[Decimal] = mapped_column(Money, default=0, server_default="0", nullable=False)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PaperOrder(Base):
    """A market order for whole shares. Filled by the worker after PAPER_FILL_DELAY_MINUTES."""

    __tablename__ = "paper_orders"
    __table_args__ = (
        UniqueConstraint("portfolio_id", "client_order_id"),
        Index("ix_paper_orders_portfolio_id_id", "portfolio_id", "id"),
        # The fill job scans only pending rows; keep that index small.
        Index(
            "ix_paper_orders_pending",
            "fill_after",
            postgresql_where=text("status = 'pending'"),
            sqlite_where=text("status = 'pending'"),
        ),
    )

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    portfolio_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("paper_portfolios.id", ondelete="CASCADE"), nullable=False
    )
    stock_id: Mapped[int] = mapped_column(ForeignKey("stocks.id", ondelete="RESTRICT"), nullable=False)
    side: Mapped[PaperOrderSide] = mapped_column(pg_enum(PaperOrderSide, "paper_order_side"), nullable=False)
    qty: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[PaperOrderStatus] = mapped_column(
        pg_enum(PaperOrderStatus, "paper_order_status"),
        default=PaperOrderStatus.pending,
        server_default=PaperOrderStatus.pending.value,
        nullable=False,
    )
    # Sent by the client so a retried request doesn't place a second order.
    client_order_id: Mapped[str | None] = mapped_column(String(64))
    est_price: Mapped[Decimal] = mapped_column(Price, nullable=False)  # the quote when placed
    reserved_amount: Mapped[Decimal] = mapped_column(Money, default=0, server_default="0", nullable=False)
    fill_price: Mapped[Decimal | None] = mapped_column(Price)
    amount: Mapped[Decimal | None] = mapped_column(Money)  # fill_price x qty
    fee: Mapped[Decimal | None] = mapped_column(Money)
    realized_pnl: Mapped[Decimal | None] = mapped_column(Money)  # sells only
    quote_ts: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reject_reason: Mapped[str | None] = mapped_column(String(32))
    submitted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, server_default=func.now(), nullable=False
    )
    fill_after: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # filled/rejected/...


class PaperPosition(Base):
    """Shares held. Removed when the last share is sold."""

    __tablename__ = "paper_positions"

    portfolio_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("paper_portfolios.id", ondelete="CASCADE"), primary_key=True
    )
    stock_id: Mapped[int] = mapped_column(ForeignKey("stocks.id", ondelete="RESTRICT"), primary_key=True)
    qty: Mapped[int] = mapped_column(Integer, nullable=False)
    reserved_qty: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    # Average cost per share, buy fees included, so realized + unrealized = equity - starting cash.
    avg_cost: Mapped[Decimal] = mapped_column(Price, nullable=False)
    realized_pnl: Mapped[Decimal] = mapped_column(Money, default=0, server_default="0", nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, server_default=func.now(), nullable=False
    )


class PaperCashLedger(CreatedAtMixin, Base):
    """Every movement of virtual cash. sum(amount) == the portfolio's cash, always."""

    __tablename__ = "paper_cash_ledger"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    portfolio_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("paper_portfolios.id", ondelete="CASCADE"), index=True, nullable=False
    )
    kind: Mapped[PaperLedgerKind] = mapped_column(pg_enum(PaperLedgerKind, "paper_ledger_kind"), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Money, nullable=False)  # signed
    order_id: Mapped[int | None] = mapped_column(ForeignKey("paper_orders.id", ondelete="SET NULL"))
