"""Community request and response models. Other people's emails, names and ids never appear."""

import re
import uuid
from datetime import datetime
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from app.models.community import ReportReason

MAX_BODY = 1000
# Control characters, and the invisible bidirectional overrides that can disguise text.
_UNSAFE = re.compile(r"[\x00-\x09\x0b-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]")


def clean_text(value: str) -> str:
    value = _UNSAFE.sub(" ", value.replace("\r\n", "\n"))
    return re.sub(r"\n{3,}", "\n\n", value).strip()


def _body(value: str) -> str:
    value = clean_text(value)
    if not value:
        raise ValueError("The text is empty")
    return value


def _bio(value: str | None) -> str | None:
    return (clean_text(value).replace("\n", " ") or None) if value is not None else None


class PostCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    body: Annotated[str, Field(min_length=1, max_length=MAX_BODY), AfterValidator(_body)]


class ReportCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: ReportReason


class ProfileUpdate(BaseModel):
    """PUT /community/me: the whole profile. Everything but the nickname defaults to private."""

    model_config = ConfigDict(extra="forbid")

    nickname: Annotated[str, Field(max_length=40)]
    bio: Annotated[str | None, Field(max_length=200), AfterValidator(_bio)] = None
    is_public: bool = False
    show_performance: bool = False
    show_rank: bool = False
    public_watchlist_ids: Annotated[list[uuid.UUID], Field(max_length=50)] = []


class MyWatchlist(BaseModel):
    id: uuid.UUID
    name: str
    is_public: bool


class MyProfile(BaseModel):
    """Your own settings. nickname is null until you set up a profile."""

    nickname: str | None
    bio: str | None
    is_public: bool
    show_performance: bool
    show_rank: bool
    watchlists: list[MyWatchlist]
    suggested_nickname: str | None  # your leaderboard nickname, if you have one


class Performance(BaseModel):
    """Paper trading (virtual money) return since the current portfolio started."""

    return_pct: float
    positions: int
    since: str


class PublicWatchlist(BaseModel):
    name: str
    symbols: list[str]


class PublicProfile(BaseModel):
    nickname: str
    bio: str | None
    joined: str  # date
    followers: int
    following: int
    is_me: bool
    is_public: bool
    followed_by_me: bool
    performance: Performance | None  # null: not shared
    rank: int | None  # null: not shared, or not on the leaderboard
    watchlists: list[PublicWatchlist]


class FollowState(BaseModel):
    followed_by_me: bool
    followers: int


class Author(BaseModel):
    nickname: str
    is_public: bool  # whether /u/{nickname} exists


class PostOut(BaseModel):
    id: int
    parent_id: int | None
    symbol: str
    body: str
    created_at: datetime
    author: Author
    mine: bool
    comments: int


class PostsPage(BaseModel):
    items: list[PostOut]
    next_cursor: int | None


class ReportedPost(BaseModel):
    """For the superadmin: a post with open reports."""

    id: int
    parent_id: int | None
    symbol: str
    body: str
    created_at: datetime
    nickname: str | None
    author_email: str
    reports: int
    reasons: dict[str, int]


class ReportsResponse(BaseModel):
    items: list[ReportedPost]
