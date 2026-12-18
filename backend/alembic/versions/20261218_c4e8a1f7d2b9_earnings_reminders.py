"""v1.3.0: earnings reminder opt-out

Revision ID: c4e8a1f7d2b9
Revises: b8d4f2a6c913
Create Date: 2026-12-18

* users.earnings_reminders (default true): a Telegram message the evening before a
  watchlist stock reports earnings; switched off in Settings.

Additive only.
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c4e8a1f7d2b9"
down_revision: str | None = "b8d4f2a6c913"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("users", sa.Column("earnings_reminders", sa.Boolean(), server_default=sa.true(), nullable=False))


def downgrade() -> None:
    op.drop_column("users", "earnings_reminders")
