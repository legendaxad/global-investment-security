"""v1.2.0: paper trading (virtual money only) and self-service password reset audit events

Revision ID: b8d4f2a6c913
Revises: a7c3e9d2b4f1
Create Date: 2026-12-12

* paper_portfolios, paper_orders, paper_positions, paper_cash_ledger (+ their enums).
* audit_event: paper_reset, forgot_password_requested (ALTER TYPE ... ADD VALUE, PostgreSQL only,
  last, in an autocommit block: it can't run inside a transaction).

Additive only: no existing row is rewritten, so the old version keeps working until the new
images start. Downgrade drops the four tables and their enums (all paper trading data is lost).
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "b8d4f2a6c913"
down_revision: str | None = "a7c3e9d2b4f1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

AUDIT_VALUES = ("paper_reset", "forgot_password_requested")

ENUMS = {
    "paper_portfolio_status": ("active", "archived"),
    "paper_order_side": ("buy", "sell"),
    "paper_order_status": ("pending", "filled", "rejected", "cancelled", "expired"),
    "paper_ledger_kind": ("initial", "buy", "sell", "fee"),
}


def _enum(name: str) -> sa.Enum:
    # create_type=False: the types are created once, explicitly, below.
    if op.get_bind().dialect.name == "postgresql":
        return postgresql.ENUM(*ENUMS[name], name=name, create_type=False)
    return sa.Enum(*ENUMS[name], name=name)


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        for name, values in ENUMS.items():
            postgresql.ENUM(*values, name=name).create(bind, checkfirst=True)

    op.create_table(
        "paper_portfolios",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("status", _enum("paper_portfolio_status"), server_default="active", nullable=False),
        sa.Column("starting_cash", sa.Numeric(18, 2), nullable=False),
        sa.Column("cash", sa.Numeric(18, 2), nullable=False),
        sa.Column("reserved_cash", sa.Numeric(18, 2), server_default="0", nullable=False),
        sa.Column("realized_pnl", sa.Numeric(18, 2), server_default="0", nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_paper_portfolios_user_id_users"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_paper_portfolios")),
    )
    op.create_index(op.f("ix_paper_portfolios_user_id"), "paper_portfolios", ["user_id"], unique=False)
    op.create_index(
        "uq_paper_portfolios_active_user", "paper_portfolios", ["user_id"], unique=True,
        postgresql_where=sa.text("status = 'active'"), sqlite_where=sa.text("status = 'active'"),
    )

    op.create_table(
        "paper_orders",
        sa.Column("id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), autoincrement=True, nullable=False),
        sa.Column("portfolio_id", sa.Uuid(), nullable=False),
        sa.Column("stock_id", sa.Integer(), nullable=False),
        sa.Column("side", _enum("paper_order_side"), nullable=False),
        sa.Column("qty", sa.Integer(), nullable=False),
        sa.Column("status", _enum("paper_order_status"), server_default="pending", nullable=False),
        sa.Column("client_order_id", sa.String(length=64), nullable=True),
        sa.Column("est_price", sa.Numeric(18, 4), nullable=False),
        sa.Column("reserved_amount", sa.Numeric(18, 2), server_default="0", nullable=False),
        sa.Column("fill_price", sa.Numeric(18, 4), nullable=True),
        sa.Column("amount", sa.Numeric(18, 2), nullable=True),
        sa.Column("fee", sa.Numeric(18, 2), nullable=True),
        sa.Column("realized_pnl", sa.Numeric(18, 2), nullable=True),
        sa.Column("quote_ts", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reject_reason", sa.String(length=32), nullable=True),
        sa.Column("submitted_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("fill_after", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["portfolio_id"], ["paper_portfolios.id"],
            name=op.f("fk_paper_orders_portfolio_id_paper_portfolios"), ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["stock_id"], ["stocks.id"], name=op.f("fk_paper_orders_stock_id_stocks"), ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_paper_orders")),
        sa.UniqueConstraint("portfolio_id", "client_order_id", name=op.f("uq_paper_orders_portfolio_id_client_order_id")),
    )
    op.create_index("ix_paper_orders_portfolio_id_id", "paper_orders", ["portfolio_id", "id"], unique=False)
    op.create_index(
        "ix_paper_orders_pending", "paper_orders", ["fill_after"], unique=False,
        postgresql_where=sa.text("status = 'pending'"), sqlite_where=sa.text("status = 'pending'"),
    )

    op.create_table(
        "paper_positions",
        sa.Column("portfolio_id", sa.Uuid(), nullable=False),
        sa.Column("stock_id", sa.Integer(), nullable=False),
        sa.Column("qty", sa.Integer(), nullable=False),
        sa.Column("reserved_qty", sa.Integer(), server_default="0", nullable=False),
        sa.Column("avg_cost", sa.Numeric(18, 4), nullable=False),
        sa.Column("realized_pnl", sa.Numeric(18, 2), server_default="0", nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["portfolio_id"], ["paper_portfolios.id"],
            name=op.f("fk_paper_positions_portfolio_id_paper_portfolios"), ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["stock_id"], ["stocks.id"], name=op.f("fk_paper_positions_stock_id_stocks"), ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("portfolio_id", "stock_id", name=op.f("pk_paper_positions")),
    )

    op.create_table(
        "paper_cash_ledger",
        sa.Column("id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), autoincrement=True, nullable=False),
        sa.Column("portfolio_id", sa.Uuid(), nullable=False),
        sa.Column("kind", _enum("paper_ledger_kind"), nullable=False),
        sa.Column("amount", sa.Numeric(18, 2), nullable=False),
        sa.Column("order_id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["portfolio_id"], ["paper_portfolios.id"],
            name=op.f("fk_paper_cash_ledger_portfolio_id_paper_portfolios"), ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["order_id"], ["paper_orders.id"], name=op.f("fk_paper_cash_ledger_order_id_paper_orders"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_paper_cash_ledger")),
    )
    op.create_index(op.f("ix_paper_cash_ledger_portfolio_id"), "paper_cash_ledger", ["portfolio_id"], unique=False)

    if bind.dialect.name == "postgresql":
        with op.get_context().autocommit_block():
            for value in AUDIT_VALUES:
                op.execute(f"ALTER TYPE audit_event ADD VALUE IF NOT EXISTS '{value}'")


def downgrade() -> None:
    op.drop_index(op.f("ix_paper_cash_ledger_portfolio_id"), table_name="paper_cash_ledger")
    op.drop_table("paper_cash_ledger")
    op.drop_table("paper_positions")
    op.drop_index("ix_paper_orders_pending", table_name="paper_orders")
    op.drop_index("ix_paper_orders_portfolio_id_id", table_name="paper_orders")
    op.drop_table("paper_orders")
    op.drop_index("uq_paper_portfolios_active_user", table_name="paper_portfolios")
    op.drop_index(op.f("ix_paper_portfolios_user_id"), table_name="paper_portfolios")
    op.drop_table("paper_portfolios")
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        for name in ENUMS:
            postgresql.ENUM(name=name).drop(bind, checkfirst=True)
    # PostgreSQL cannot drop enum values from audit_event; older code never writes them.
