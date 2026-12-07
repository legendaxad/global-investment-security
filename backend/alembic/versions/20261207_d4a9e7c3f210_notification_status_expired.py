"""notification_status: add "expired"

Revision ID: d4a9e7c3f210
Revises: b507ea1bae97
Create Date: 2026-12-07

Written by hand (autogenerate does not detect enum values). ALTER TYPE ... ADD VALUE runs
in an autocommit block, PostgreSQL only; SQLite (tests) stores the enum as VARCHAR.
"""
from collections.abc import Sequence

from alembic import op

revision: str = "d4a9e7c3f210"
down_revision: str | None = "b507ea1bae97"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE notification_status ADD VALUE IF NOT EXISTS 'expired'")


def downgrade() -> None:
    # PostgreSQL cannot drop an enum value, so it stays in the type. Rows that use it are
    # turned into 'failed' (also never sent), because older code cannot read 'expired'.
    if op.get_bind().dialect.name != "postgresql":
        return
    op.execute("UPDATE notifications SET status = 'failed' WHERE status = 'expired'")
