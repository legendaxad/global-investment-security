"""v1.4.0: dividend reminder opt-in

Revision ID: e2a7c5d9b314
Revises: d9f3b6a2e8c1
Create Date: 2026-12-19

* users.dividend_reminders (default false): a Telegram message the evening before a stock
  the user holds (paper) or watches goes ex-dividend; switched on in Settings.

Dividend data itself is not stored: it is cached in Redis. Additive only.
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e2a7c5d9b314"
down_revision: str | None = "d9f3b6a2e8c1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("users", sa.Column("dividend_reminders", sa.Boolean(), server_default=sa.false(), nullable=False))


def downgrade() -> None:
    op.drop_column("users", "dividend_reminders")
