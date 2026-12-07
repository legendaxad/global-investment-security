"""audit_event: add telegram_linked and telegram_unlinked

Revision ID: c8e1f0a2b6d4
Revises: 1b75a22d1d5b
Create Date: 2026-12-07 12:00:00

Written by hand: autogenerate does not detect new enum values. Same pattern as
b7c4e2f1a9d3: ALTER TYPE ... ADD VALUE in an autocommit block, PostgreSQL only (SQLite in
tests stores the enum as VARCHAR).
"""
from collections.abc import Sequence

from alembic import op

revision: str = "c8e1f0a2b6d4"
down_revision: str | None = "1b75a22d1d5b"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

NEW_VALUES = ("telegram_linked", "telegram_unlinked")


def upgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    with op.get_context().autocommit_block():
        for value in NEW_VALUES:
            op.execute(f"ALTER TYPE audit_event ADD VALUE IF NOT EXISTS '{value}'")


def downgrade() -> None:
    # PostgreSQL cannot drop enum values; leaving them is harmless to older code.
    pass
