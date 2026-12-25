"""v1.6.0: community (public profiles, stock discussions, follows, reports)

Revision ID: f1b6d3e8a725
Revises: e2a7c5d9b314
Create Date: 2026-12-25

* community_profiles, community_posts, community_follows, community_reports
  (+ enum community_report_reason).
* watchlists.is_public (default false): shown on the owner's public profile.
* audit_event: community_post_removed, community_report_dismissed (PostgreSQL only, last, in an
  autocommit block).

Additive only. Downgrade drops the four tables and the column (all community data is lost).
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "f1b6d3e8a725"
down_revision: str | None = "e2a7c5d9b314"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

REASONS = ("spam", "abuse", "scam", "other")
AUDIT_VALUES = ("community_post_removed", "community_report_dismissed")


def _created_at() -> sa.Column:
    return sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False)


def _user_fk(table: str, column: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint([column], ["users.id"], name=op.f(f"fk_{table}_{column}_users"), ondelete="CASCADE")


def upgrade() -> None:
    bind = op.get_bind()
    pg = bind.dialect.name == "postgresql"
    big_id = sa.BigInteger().with_variant(sa.Integer(), "sqlite")
    if pg:
        postgresql.ENUM(*REASONS, name="community_report_reason").create(bind, checkfirst=True)
        reason: sa.types.TypeEngine = postgresql.ENUM(*REASONS, name="community_report_reason", create_type=False)
    else:
        reason = sa.Enum(*REASONS, name="community_report_reason")

    op.add_column("watchlists", sa.Column("is_public", sa.Boolean(), server_default=sa.false(), nullable=False))

    op.create_table(
        "community_profiles",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("nickname", sa.String(length=20), nullable=False),
        sa.Column("bio", sa.String(length=200), nullable=True),
        sa.Column("is_public", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("show_performance", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("show_rank", sa.Boolean(), server_default=sa.false(), nullable=False),
        _created_at(),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        _user_fk("community_profiles", "user_id"),
        sa.PrimaryKeyConstraint("user_id", name=op.f("pk_community_profiles")),
    )
    op.create_index(
        "uq_community_profiles_nickname_lower", "community_profiles", [sa.text("lower(nickname)")], unique=True
    )

    op.create_table(
        "community_posts",
        sa.Column("id", big_id, autoincrement=True, nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("stock_id", sa.Integer(), nullable=False),
        sa.Column("parent_id", big_id, nullable=True),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("removed_at", sa.DateTime(timezone=True), nullable=True),
        _created_at(),
        _user_fk("community_posts", "user_id"),
        sa.ForeignKeyConstraint(
            ["stock_id"], ["stocks.id"], name=op.f("fk_community_posts_stock_id_stocks"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["parent_id"], ["community_posts.id"], name=op.f("fk_community_posts_parent_id_community_posts"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_community_posts")),
    )
    for column in ("stock_id", "user_id", "parent_id"):
        op.create_index(f"ix_community_posts_{column}_id", "community_posts", [column, "id"], unique=False)

    op.create_table(
        "community_follows",
        sa.Column("follower_id", sa.Uuid(), nullable=False),
        sa.Column("followee_id", sa.Uuid(), nullable=False),
        _created_at(),
        sa.CheckConstraint("follower_id <> followee_id", name=op.f("ck_community_follows_not_self")),
        _user_fk("community_follows", "follower_id"),
        _user_fk("community_follows", "followee_id"),
        sa.PrimaryKeyConstraint("follower_id", "followee_id", name=op.f("pk_community_follows")),
    )
    op.create_index(op.f("ix_community_follows_followee_id"), "community_follows", ["followee_id"], unique=False)

    op.create_table(
        "community_reports",
        sa.Column("post_id", big_id, nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("reason", reason, nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        _created_at(),
        sa.ForeignKeyConstraint(
            ["post_id"], ["community_posts.id"], name=op.f("fk_community_reports_post_id_community_posts"),
            ondelete="CASCADE",
        ),
        _user_fk("community_reports", "user_id"),
        sa.PrimaryKeyConstraint("post_id", "user_id", name=op.f("pk_community_reports")),
    )
    op.create_index(op.f("ix_community_reports_user_id"), "community_reports", ["user_id"], unique=False)

    if pg:
        with op.get_context().autocommit_block():
            for value in AUDIT_VALUES:
                op.execute(f"ALTER TYPE audit_event ADD VALUE IF NOT EXISTS '{value}'")


def downgrade() -> None:
    op.drop_table("community_reports")
    op.drop_table("community_follows")
    op.drop_table("community_posts")
    op.drop_table("community_profiles")
    op.drop_column("watchlists", "is_public")
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        postgresql.ENUM(name="community_report_reason").drop(bind, checkfirst=True)
    # PostgreSQL cannot drop enum values from audit_event; older code never writes them.
