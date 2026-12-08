"""superadmin role, admin password, admin sessions, access requests, admin audit events

Revision ID: 9c4d2b7e1f30
Revises: f3a8c61d2e07
Create Date: 2026-12-09

* users.role (user | superadmin, default user) with a partial unique index: at most ONE
  superadmin. users.last_login_at for the admin user list.
* sessions.admin_until: /admin unlocked until this time (fixed 30 minutes).
* admin_credentials: the superadmin's separate admin password (Argon2id hash).
* invite_codes.code_prefix (first 4 characters, for the admin list) and created_by_user_id.
* access_requests: people asking for an invite on /request-access.
* audit_event: the admin events (ALTER TYPE ... ADD VALUE, PostgreSQL only, last, in an
  autocommit block: it can't run inside a transaction).
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "9c4d2b7e1f30"
down_revision: str | None = "f3a8c61d2e07"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

AUDIT_VALUES = (
    "access_requested",
    "admin_role_changed",
    "admin_password_set",
    "admin_login_success",
    "admin_login_failed",
    "admin_locked",
    "admin_logout",
    "admin_bot_unlock",
    "admin_bot_unlock_failed",
    "admin_bot_lock",
    "admin_access_denied",
    "admin_invite_created",
    "admin_invite_revoked",
    "admin_user_disabled",
    "admin_user_enabled",
    "admin_sessions_revoked",
    "admin_request_approved",
    "admin_request_rejected",
)

user_role = postgresql.ENUM("user", "superadmin", name="user_role")
request_status = postgresql.ENUM("pending", "approved", "rejected", name="access_request_status")


def upgrade() -> None:
    bind = op.get_bind()
    is_pg = bind.dialect.name == "postgresql"
    if is_pg:
        user_role.create(bind, checkfirst=True)
        request_status.create(bind, checkfirst=True)
    role_type = postgresql.ENUM(name="user_role", create_type=False) if is_pg else sa.String(10)
    status_type = postgresql.ENUM(name="access_request_status", create_type=False) if is_pg else sa.String(8)
    language_type = postgresql.ENUM(name="language", create_type=False) if is_pg else sa.String(2)

    op.add_column("users", sa.Column("role", role_type, server_default="user", nullable=False))
    op.add_column("users", sa.Column("last_login_at", sa.DateTime(timezone=True), nullable=True))
    op.create_index(
        "uq_users_single_superadmin", "users", ["role"], unique=True,
        postgresql_where=sa.text("role = 'superadmin'"), sqlite_where=sa.text("role = 'superadmin'"),
    )
    op.add_column("sessions", sa.Column("admin_until", sa.DateTime(timezone=True), nullable=True))

    op.add_column("invite_codes", sa.Column("code_prefix", sa.String(length=4), nullable=True))
    op.add_column("invite_codes", sa.Column("created_by_user_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        op.f("fk_invite_codes_created_by_user_id_users"), "invite_codes", "users",
        ["created_by_user_id"], ["id"], ondelete="SET NULL",
    )

    op.create_table(
        "admin_credentials",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("password_hash", sa.String(length=255), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_admin_credentials_user_id_users"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("user_id", name=op.f("pk_admin_credentials")),
    )

    op.create_table(
        "access_requests",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("email", sa.String(length=320), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("telegram_username", sa.String(length=32), nullable=True),
        sa.Column("language", language_type, nullable=False),
        sa.Column("status", status_type, server_default="pending", nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("decided_by", sa.Uuid(), nullable=True),
        sa.Column("invite_id", sa.Uuid(), nullable=True),
        sa.Column("decision_note", sa.String(length=200), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["decided_by"], ["users.id"], name=op.f("fk_access_requests_decided_by_users"), ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["invite_id"], ["invite_codes.id"], name=op.f("fk_access_requests_invite_id_invite_codes"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_access_requests")),
    )
    op.create_index(op.f("ix_access_requests_email"), "access_requests", ["email"])
    op.create_index("ix_access_requests_status_created_at", "access_requests", ["status", "created_at"])

    if is_pg:
        with op.get_context().autocommit_block():
            for value in AUDIT_VALUES:
                op.execute(f"ALTER TYPE audit_event ADD VALUE IF NOT EXISTS '{value}'")


def downgrade() -> None:
    op.drop_index("ix_access_requests_status_created_at", table_name="access_requests")
    op.drop_index(op.f("ix_access_requests_email"), table_name="access_requests")
    op.drop_table("access_requests")
    op.drop_table("admin_credentials")
    op.drop_constraint(op.f("fk_invite_codes_created_by_user_id_users"), "invite_codes", type_="foreignkey")
    op.drop_column("invite_codes", "created_by_user_id")
    op.drop_column("invite_codes", "code_prefix")
    op.drop_column("sessions", "admin_until")
    op.drop_index("uq_users_single_superadmin", table_name="users")
    op.drop_column("users", "last_login_at")
    op.drop_column("users", "role")
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        request_status.drop(bind, checkfirst=True)
        user_role.drop(bind, checkfirst=True)
    # audit_event values stay (PostgreSQL can't drop enum values; old code never writes them).
