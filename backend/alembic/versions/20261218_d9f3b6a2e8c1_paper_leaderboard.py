"""v1.3.0: paper trading leaderboard nickname

Revision ID: d9f3b6a2e8c1
Revises: c4e8a1f7d2b9
Create Date: 2026-12-18

* users.leaderboard_nickname (nullable): set when the user joins the paper trading
  leaderboard, NULL otherwise. Unique ignoring case.

Additive only.
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d9f3b6a2e8c1"
down_revision: str | None = "c4e8a1f7d2b9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("users", sa.Column("leaderboard_nickname", sa.String(length=20), nullable=True))
    op.create_index(
        "uq_users_leaderboard_nickname_lower", "users", [sa.text("lower(leaderboard_nickname)")], unique=True
    )


def downgrade() -> None:
    op.drop_index("uq_users_leaderboard_nickname_lower", table_name="users")
    op.drop_column("users", "leaderboard_nickname")
