"""seed exchanges

Revision ID: a1b2c3d4e5f6
Revises: 64ee52b35017
Create Date: 2026-12-07 13:30:00

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from app.scripts.seed_exchanges import EXCHANGES

revision: str = "a1b2c3d4e5f6"
down_revision: str | None = "64ee52b35017"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

exchanges = sa.table(
    "exchanges",
    sa.column("code", sa.String),
    sa.column("name", sa.String),
    sa.column("country", sa.String),
    sa.column("currency", sa.String),
    sa.column("timezone", sa.String),
)


def upgrade() -> None:
    """Insert the four supported exchanges."""
    op.bulk_insert(exchanges, EXCHANGES)


def downgrade() -> None:
    """Remove the seeded exchanges."""
    codes = [row["code"] for row in EXCHANGES]
    op.execute(exchanges.delete().where(exchanges.c.code.in_(codes)))
