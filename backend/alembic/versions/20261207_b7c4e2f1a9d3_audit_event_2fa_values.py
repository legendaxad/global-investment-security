"""audit_event: add 2FA events

Revision ID: b7c4e2f1a9d3
Revises: 29541dbc0758
Create Date: 2026-12-07 20:30:00

Autogenerate does not detect new enum values, so this is written by hand.
On PostgreSQL, ALTER TYPE ... ADD VALUE runs in an autocommit block: older PostgreSQL
versions refuse it inside a transaction, and a new value can't be used in the transaction
that adds it. Other databases (SQLite in tests) store the enum as VARCHAR: nothing to do.
"""
from collections.abc import Sequence

from alembic import op

revision: str = "b7c4e2f1a9d3"
down_revision: str | None = "29541dbc0758"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

NEW_VALUES = (
    "2fa_setup_started",
    "2fa_enabled",
    "2fa_disabled",
    "2fa_failed",
    "recovery_code_used",
)


def upgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    with op.get_context().autocommit_block():
        for value in NEW_VALUES:
            op.execute(f"ALTER TYPE audit_event ADD VALUE IF NOT EXISTS '{value}'")


def downgrade() -> None:
    # PostgreSQL cannot drop a value from an enum type. Removing them would mean
    # rebuilding the type and deleting the audit rows that use them, so the values are
    # left in place: unused enum values are harmless to the older code.
    pass
