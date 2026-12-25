"""Community routes (prefix /community): opt-in profiles, stock discussions, follows and a feed.

Everything needs a login. Logic and privacy rules: app.services.community.
"""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Path, Query, Response, status

from app.api.deps import CurrentUser, DbSession, MarketData, RedisClient, Symbol, market_rate_limit
from app.schemas.community import (
    FollowState,
    MyProfile,
    PostCreate,
    PostOut,
    PostsPage,
    ProfileUpdate,
    PublicProfile,
    ReportCreate,
)
from app.services import community as service

router = APIRouter(prefix="/community", tags=["community"], dependencies=[Depends(market_rate_limit)])

Nickname = Annotated[str, Path(pattern=r"^[A-Za-z0-9_-]{3,20}$")]
PostId = Annotated[int, Path(ge=1, le=2**63 - 1)]
Cursor = Annotated[int | None, Query(ge=1, le=2**63 - 1)]
Limit = Annotated[int, Query(ge=1, le=50)]


@router.get("/me", response_model=MyProfile)
async def get_my_profile(user: CurrentUser, db: DbSession) -> MyProfile:
    """Your community settings. nickname is null until you create a profile."""
    return MyProfile.model_validate(await service.my_profile(db, user))


@router.put("/me", response_model=MyProfile)
async def save_my_profile(data: ProfileUpdate, user: CurrentUser, db: DbSession) -> MyProfile:
    """Create or replace your profile: the nickname and what others may see."""
    return MyProfile.model_validate(await service.save_profile(db, user, data))


@router.get("/feed", response_model=PostsPage)
async def get_feed(
    user: CurrentUser, db: DbSession, scope: Literal["following", "everyone"] = "following",
    cursor: Cursor = None, limit: Limit = 20,
) -> PostsPage:
    """Newest posts from people you follow, or from everyone."""
    return PostsPage.model_validate(await service.feed(db, user, scope, cursor, limit))


@router.get("/users/{nickname}", response_model=PublicProfile)
async def get_profile(nickname: Nickname, user: CurrentUser, db: DbSession, redis: RedisClient, market: MarketData) -> PublicProfile:
    """A public profile. 404 when it doesn't exist or isn't public."""
    return PublicProfile.model_validate(await service.public_profile(db, redis, market, user, nickname))


@router.get("/users/{nickname}/posts", response_model=PostsPage)
async def get_user_posts(nickname: Nickname, user: CurrentUser, db: DbSession, cursor: Cursor = None, limit: Limit = 20) -> PostsPage:
    return PostsPage.model_validate(await service.user_posts(db, user, nickname, cursor, limit))


@router.put("/users/{nickname}/follow", response_model=FollowState)
async def follow(nickname: Nickname, user: CurrentUser, db: DbSession) -> FollowState:
    return FollowState.model_validate(await service.set_follow(db, user, nickname, True))


@router.delete("/users/{nickname}/follow", response_model=FollowState)
async def unfollow(nickname: Nickname, user: CurrentUser, db: DbSession) -> FollowState:
    return FollowState.model_validate(await service.set_follow(db, user, nickname, False))


@router.get("/stocks/{symbol}/posts", response_model=PostsPage)
async def get_stock_posts(symbol: Symbol, user: CurrentUser, db: DbSession, cursor: Cursor = None, limit: Limit = 20) -> PostsPage:
    """The discussion on a stock page, newest first."""
    return PostsPage.model_validate(await service.stock_posts(db, user, symbol, cursor, limit))


@router.post("/stocks/{symbol}/posts", response_model=PostOut, status_code=status.HTTP_201_CREATED)
async def post_on_stock(symbol: Symbol, data: PostCreate, user: CurrentUser, db: DbSession, redis: RedisClient) -> PostOut:
    """Plain text. Needs a community nickname (409 community_profile_required)."""
    return PostOut.model_validate(await service.create_post(db, redis, user, data.body, symbol=symbol))


@router.get("/posts/{post_id}/comments", response_model=PostsPage)
async def get_comments(post_id: PostId, user: CurrentUser, db: DbSession, cursor: Cursor = None, limit: Limit = 50) -> PostsPage:
    """Oldest first."""
    return PostsPage.model_validate(await service.comments(db, user, post_id, cursor, limit))


@router.post("/posts/{post_id}/comments", response_model=PostOut, status_code=status.HTTP_201_CREATED)
async def comment(post_id: PostId, data: PostCreate, user: CurrentUser, db: DbSession, redis: RedisClient) -> PostOut:
    return PostOut.model_validate(await service.create_post(db, redis, user, data.body, parent_id=post_id))


@router.delete("/posts/{post_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_post(post_id: PostId, user: CurrentUser, db: DbSession) -> Response:
    """Delete your own post (with its comments) or comment."""
    await service.delete_post(db, user, post_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/posts/{post_id}/report", status_code=status.HTTP_204_NO_CONTENT)
async def report(post_id: PostId, data: ReportCreate, user: CurrentUser, db: DbSession) -> Response:
    """Tell the site's admin about a post. The author isn't told who reported it."""
    await service.report_post(db, user, post_id, data.reason)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
