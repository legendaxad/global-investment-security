"""audit_event: add account_deleted

Revision ID: e5b2c9d17a40
Revises: d4a9e7c3f210
Create Date: 2026-12-08

Written by hand (autogenerate does not detect enum values): ALTER TYPE ... ADD VALUE in an
autocommit block, PostgreSQL only. SQLite (tests) stores the enum as VARCHAR.
"""
from collections.abc import Sequence

from alembic import op

revision: str = "e5b2c9d17a40"
down_revision: str | None = "d4a9e7c3f210"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE audit_event ADD VALUE IF NOT EXISTS 'account_deleted'")


def downgrade() -> None:
    # PostgreSQL cannot drop enum values; older code never writes it, so leaving it is harmless.
    pass
