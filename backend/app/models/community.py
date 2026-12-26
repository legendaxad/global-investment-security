"""Community: opt-in public profiles, discussions on stock pages, follows and reports.

Nothing here is linked to an email or a real name: other people only ever see the nickname.
"""

import enum
import uuid
from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Index, String, Text, false, text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, BigIntPK, CreatedAtMixin, TimestampMixin, pg_enum


class ReportReason(enum.StrEnum):
    """Why a post was reported."""

    spam = "spam"
    abuse = "abuse"
    scam = "scam"  # pump-and-dump, paid tips, "guaranteed" returns
    other = "other"


class CommunityProfile(TimestampMixin, Base):
    """A community nickname and what its owner chose to show. Every sharing switch starts off."""

    __tablename__ = "community_profiles"
    # Unique whatever the case ("Bull" and "bull" clash), as on the leaderboard.
    __table_args__ = (Index("uq_community_profiles_nickname_lower", text("lower(nickname)"), unique=True),)

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    nickname: Mapped[str] = mapped_column(String(20), nullable=False)
    bio: Mapped[str | None] = mapped_column(String(200))
    # Off: /u/{nickname} is a 404 for others and nobody can follow. Posts still show the nickname.
    is_public: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false(), nullable=False)
    show_performance: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false(), nullable=False)
    show_rank: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false(), nullable=False)


class CommunityPost(CreatedAtMixin, Base):
    """A post about one stock, or (parent_id set) a comment on a post. Comments are one level deep."""

    __tablename__ = "community_posts"
    __table_args__ = (
        Index("ix_community_posts_stock_id_id", "stock_id", "id"),
        Index("ix_community_posts_user_id_id", "user_id", "id"),
        Index("ix_community_posts_parent_id_id", "parent_id", "id"),
    )

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    stock_id: Mapped[int] = mapped_column(ForeignKey("stocks.id", ondelete="CASCADE"), nullable=False)
    parent_id: Mapped[int | None] = mapped_column(ForeignKey("community_posts.id", ondelete="CASCADE"))
    body: Mapped[str] = mapped_column(Text, nullable=False)  # plain text
    # Set by the superadmin after a report: hidden from everyone, kept as a record.
    removed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CommunityFollow(CreatedAtMixin, Base):
    """follower sees followee's posts in their feed."""

    __tablename__ = "community_follows"
    __table_args__ = (CheckConstraint("follower_id <> followee_id", name="not_self"),)

    follower_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    followee_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, index=True
    )


class CommunityReport(CreatedAtMixin, Base):
    """One person's report of one post. Open until the superadmin removes the post or dismisses it."""

    __tablename__ = "community_reports"

    post_id: Mapped[int] = mapped_column(ForeignKey("community_posts.id", ondelete="CASCADE"), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    reason: Mapped[ReportReason] = mapped_column(pg_enum(ReportReason, "community_report_reason"), nullable=False)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
