"""add stocks asset_type

Revision ID: 7d637b3a8d1a
Revises: a1b2c3d4e5f6
Create Date: 2026-12-07 05:52:03.489265

Adds stocks.asset_type ("Common Stock", "ETP") filled in by app.scripts.load_us_stocks.
Autogenerate also offered to drop price_candles_ts_idx; that index is created by
TimescaleDB's create_hypertable, so it is kept (and now ignored in alembic/env.py).
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "7d637b3a8d1a"
down_revision: str | None = "a1b2c3d4e5f6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("stocks", sa.Column("asset_type", sa.String(length=32), nullable=True))


def downgrade() -> None:
    op.drop_column("stocks", "asset_type")
