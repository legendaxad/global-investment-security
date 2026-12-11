"""v1.1.1: password reset links, announcement opt-out, new audit events

Revision ID: a7c3e9d2b4f1
Revises: 9c4d2b7e1f30
Create Date: 2026-12-11

* users.announcements_enabled (default true): /notify_off in the bot or the Settings toggle.
* password_reset_tokens: one-time reset links made by the superadmin (SHA-256 hash only).
* audit_event: signup_cap_reached, admin_reset_link_created, password_reset, admin_broadcast,
  announcements_changed (ALTER TYPE ... ADD VALUE, PostgreSQL only, last, in an autocommit
  block: it can't run inside a transaction).

Additive only: no existing row is rewritten, so the old version keeps working until the new
images start.
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a7c3e9d2b4f1"
down_revision: str | None = "9c4d2b7e1f30"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

AUDIT_VALUES = (
    "signup_cap_reached",
    "admin_reset_link_created",
    "password_reset",
    "admin_broadcast",
    "announcements_changed",
)


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("announcements_enabled", sa.Boolean(), server_default=sa.true(), nullable=False),
    )
    op.create_table(
        "password_reset_tokens",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_password_reset_tokens_user_id_users"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"], ["users.id"],
            name=op.f("fk_password_reset_tokens_created_by_user_id_users"), ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_password_reset_tokens")),
        sa.UniqueConstraint("token_hash", name=op.f("uq_password_reset_tokens_token_hash")),
    )
    op.create_index(op.f("ix_password_reset_tokens_user_id"), "password_reset_tokens", ["user_id"], unique=False)

    if op.get_bind().dialect.name == "postgresql":
        with op.get_context().autocommit_block():
            for value in AUDIT_VALUES:
                op.execute(f"ALTER TYPE audit_event ADD VALUE IF NOT EXISTS '{value}'")


def downgrade() -> None:
    op.drop_index(op.f("ix_password_reset_tokens_user_id"), table_name="password_reset_tokens")
    op.drop_table("password_reset_tokens")
    op.drop_column("users", "announcements_enabled")
    # PostgreSQL cannot drop enum values; older code never writes them, so leaving them is harmless.
