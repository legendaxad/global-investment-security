"""Community: opt-in public profiles, posts and comments about stocks, follows and reports.

Privacy: other people see a nickname and only what its owner switched on. A profile that is
not public is a 404, exactly like one that does not exist. Posts by disabled or deleted
accounts and posts removed by the superadmin are never returned.
"""

import uuid
from collections import Counter
from decimal import Decimal
from typing import Any, Literal

from redis.asyncio import Redis
from sqlalchemy import Select, delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.core import rate_limit
from app.core.config import settings
from app.core.errors import AppError, not_found
from app.models.base import as_utc, utcnow
from app.models.community import CommunityFollow, CommunityPost, CommunityProfile, CommunityReport, ReportReason
from app.models.features import Watchlist, WatchlistItem
from app.models.market import Stock
from app.models.paper import PaperPortfolio, PaperPortfolioStatus, PaperPosition
from app.models.user import AuditEvent, User
from app.schemas.community import ProfileUpdate
from app.services import paper_leaderboard
from app.services.audit import write_audit
from app.services.auth_service import ClientInfo
from app.services.market_data import MarketDataService
from app.services.watchlists import find_stock

MAX_REPORTED = 100


def _no_profile() -> AppError:
    return not_found("Profile not found", code="profile_not_found")


def _no_post() -> AppError:
    return not_found("Post not found", code="post_not_found")


# --- profiles --------------------------------------------------------------------------------


async def my_profile(db: AsyncSession, user: User) -> dict[str, Any]:
    profile = await db.get(CommunityProfile, user.id)
    lists = (
        await db.scalars(select(Watchlist).where(Watchlist.user_id == user.id).order_by(Watchlist.sort_order, Watchlist.created_at))
    ).all()
    return {
        "nickname": profile.nickname if profile else None,
        "bio": profile.bio if profile else None,
        "is_public": bool(profile and profile.is_public),
        "show_performance": bool(profile and profile.show_performance),
        "show_rank": bool(profile and profile.show_rank),
        "watchlists": [{"id": w.id, "name": w.name, "is_public": w.is_public} for w in lists],
        "suggested_nickname": user.leaderboard_nickname,
    }


async def save_profile(db: AsyncSession, user: User, data: ProfileUpdate) -> dict[str, Any]:
    nickname = paper_leaderboard.validate_nickname(data.nickname)
    if await paper_leaderboard.nickname_in_use(db, nickname, user.id):
        raise AppError(409, "That nickname is taken", code="nickname_taken")
    wanted = set(data.public_watchlist_ids)
    owned = set((await db.scalars(select(Watchlist.id).where(Watchlist.user_id == user.id))).all())
    if wanted - owned:
        raise not_found("Watchlist not found")

    profile = await db.get(CommunityProfile, user.id)
    if profile is None:
        profile = CommunityProfile(user_id=user.id, nickname=nickname)
        db.add(profile)
    profile.nickname = nickname
    profile.bio = data.bio
    profile.is_public = data.is_public
    profile.show_performance = data.show_performance
    profile.show_rank = data.show_rank
    try:
        await db.flush()
        await db.execute(update(Watchlist).where(Watchlist.user_id == user.id).values(is_public=Watchlist.id.in_(wanted)))
        await db.commit()
    except IntegrityError as exc:  # two people picking the same name at the same moment
        await db.rollback()
        raise AppError(409, "That nickname is taken", code="nickname_taken") from exc
    db.expire_all()
    await db.refresh(user)
    return await my_profile(db, user)


async def _visible(db: AsyncSession, viewer: User, nickname: str) -> tuple[CommunityProfile, User]:
    """The profile and its owner, or 404 when it isn't public (you always see your own)."""
    row = (
        await db.execute(
            select(CommunityProfile, User)
            .join(User, User.id == CommunityProfile.user_id)
            .where(func.lower(CommunityProfile.nickname) == nickname.lower(), User.is_active.is_(True))
        )
    ).first()
    if row is None or not (row[0].is_public or row[1].id == viewer.id):
        raise _no_profile()
    return row[0], row[1]


async def _performance(db: AsyncSession, market: MarketDataService, owner: User) -> dict[str, Any] | None:
    """Return of the owner's current virtual portfolio at cached quotes (never a provider call)."""
    if not settings.paper_enabled_for(owner.role.value):
        return None
    portfolio = await db.scalar(
        select(PaperPortfolio).where(PaperPortfolio.user_id == owner.id, PaperPortfolio.status == PaperPortfolioStatus.active)
    )
    if portfolio is None or not portfolio.starting_cash:
        return None
    rows = (
        await db.execute(
            select(PaperPosition.qty, PaperPosition.avg_cost, Stock.symbol)
            .join(Stock, Stock.id == PaperPosition.stock_id)
            .where(PaperPosition.portfolio_id == portfolio.id)
        )
    ).all()
    equity = portfolio.cash
    for qty, avg_cost, symbol in rows:
        peeked = await market.peek_quote(symbol)
        equity += (Decimal(str(peeked.value.price)) if peeked is not None else avg_cost) * qty
    pct = float((equity - portfolio.starting_cash) / portfolio.starting_cash * 100)
    return {"return_pct": round(pct, 2), "positions": len(rows), "since": as_utc(portfolio.created_at).date().isoformat()}


async def _rank(db: AsyncSession, redis: Redis, market: MarketDataService, owner: User) -> int | None:
    if owner.leaderboard_nickname is None or not settings.paper_enabled_for(owner.role.value):
        return None
    me = (await paper_leaderboard.leaderboard(db, redis, market, owner))["me"]
    return me["rank"] if me else None


async def _public_watchlists(db: AsyncSession, owner: User) -> list[dict[str, Any]]:
    rows = (
        await db.execute(
            select(Watchlist.id, Watchlist.name, Stock.symbol)
            .outerjoin(WatchlistItem, WatchlistItem.watchlist_id == Watchlist.id)
            .outerjoin(Stock, Stock.id == WatchlistItem.stock_id)
            .where(Watchlist.user_id == owner.id, Watchlist.is_public.is_(True))
            .order_by(Watchlist.sort_order, Watchlist.created_at, WatchlistItem.sort_order)
        )
    ).all()
    lists: dict[uuid.UUID, dict[str, Any]] = {}
    for list_id, name, symbol in rows:
        entry = lists.setdefault(list_id, {"name": name, "symbols": []})
        if symbol:
            entry["symbols"].append(symbol)
    return list(lists.values())


async def _count_follows(db: AsyncSession, user_id: uuid.UUID, side: Literal["followers", "following"]) -> int:
    """Only active accounts count."""
    mine, other = (
        (CommunityFollow.followee_id, CommunityFollow.follower_id)
        if side == "followers"
        else (CommunityFollow.follower_id, CommunityFollow.followee_id)
    )
    query = select(func.count()).select_from(CommunityFollow).join(User, User.id == other)
    return await db.scalar(query.where(mine == user_id, User.is_active.is_(True))) or 0


async def _follows(db: AsyncSession, viewer: User, owner_id: uuid.UUID) -> bool:
    return await db.get(CommunityFollow, (viewer.id, owner_id)) is not None


async def public_profile(
    db: AsyncSession, redis: Redis, market: MarketDataService, viewer: User, nickname: str
) -> dict[str, Any]:
    profile, owner = await _visible(db, viewer, nickname)
    return {
        "nickname": profile.nickname,
        "bio": profile.bio,
        "joined": as_utc(profile.created_at).date().isoformat(),
        "followers": await _count_follows(db, owner.id, "followers"),
        "following": await _count_follows(db, owner.id, "following"),
        "is_me": owner.id == viewer.id,
        "is_public": profile.is_public,
        "followed_by_me": await _follows(db, viewer, owner.id),
        "performance": await _performance(db, market, owner) if profile.show_performance else None,
        "rank": await _rank(db, redis, market, owner) if profile.show_rank else None,
        "watchlists": await _public_watchlists(db, owner),
    }


# --- follows ---------------------------------------------------------------------------------


async def set_follow(db: AsyncSession, viewer: User, nickname: str, follow: bool) -> dict[str, Any]:
    """Follow or unfollow. Both are idempotent."""
    if follow:
        _, owner = await _visible(db, viewer, nickname)
        if owner.id == viewer.id:
            raise AppError(422, "You can't follow yourself", code="cannot_follow_self")
        if not await _follows(db, viewer, owner.id):
            if await _count_follows(db, viewer.id, "following") >= settings.COMMUNITY_MAX_FOLLOWING:
                raise AppError(409, "You follow too many people", code="follow_limit")
            db.add(CommunityFollow(follower_id=viewer.id, followee_id=owner.id))
            try:
                await db.commit()
            except IntegrityError:  # a double click: already followed
                await db.rollback()
        owner_id = owner.id
    else:
        # Unfollowing works even after the profile went private.
        found = await db.scalar(
            select(CommunityProfile.user_id).where(func.lower(CommunityProfile.nickname) == nickname.lower())
        )
        if found is None or not await _follows(db, viewer, found):
            raise _no_profile()
        owner_id = found
        await db.execute(
            delete(CommunityFollow).where(CommunityFollow.follower_id == viewer.id, CommunityFollow.followee_id == owner_id)
        )
        await db.commit()
    return {"followed_by_me": follow, "followers": await _count_follows(db, owner_id, "followers")}


# --- posts and comments ----------------------------------------------------------------------


def _posts_query(viewer: User) -> Select[Any]:
    """Visible posts with their author's nickname, symbol and number of visible comments."""
    reply, replier = aliased(CommunityPost), aliased(User)
    comments = (
        select(func.count())
        .select_from(reply)
        .join(replier, replier.id == reply.user_id)
        .where(reply.parent_id == CommunityPost.id, reply.removed_at.is_(None), replier.is_active.is_(True))
        .correlate(CommunityPost)
        .scalar_subquery()
    )
    return (
        select(
            CommunityPost, CommunityProfile.nickname, CommunityProfile.is_public, Stock.symbol, comments,
            (CommunityPost.user_id == viewer.id).label("mine"),
        )
        .join(User, User.id == CommunityPost.user_id)
        .join(CommunityProfile, CommunityProfile.user_id == CommunityPost.user_id)
        .join(Stock, Stock.id == CommunityPost.stock_id)
        .where(CommunityPost.removed_at.is_(None), User.is_active.is_(True))
    )


def _post_out(row: Any) -> dict[str, Any]:
    post, nickname, is_public, symbol, comments, mine = row
    return {
        "id": post.id, "parent_id": post.parent_id, "symbol": symbol, "body": post.body,
        "created_at": as_utc(post.created_at), "author": {"nickname": nickname, "is_public": is_public},
        "mine": bool(mine), "comments": comments,
    }


async def _page(db: AsyncSession, query: Select[Any], cursor: int | None, limit: int, *, oldest_first: bool = False) -> dict[str, Any]:
    if cursor is not None:
        query = query.where(CommunityPost.id > cursor if oldest_first else CommunityPost.id < cursor)
    order = CommunityPost.id.asc() if oldest_first else CommunityPost.id.desc()
    rows = (await db.execute(query.order_by(order).limit(limit + 1))).all()
    items = [_post_out(r) for r in rows[:limit]]
    return {"items": items, "next_cursor": items[-1]["id"] if len(rows) > limit else None}


async def stock_posts(db: AsyncSession, viewer: User, symbol: str, cursor: int | None, limit: int) -> dict[str, Any]:
    stock = await find_stock(db, symbol)
    query = _posts_query(viewer).where(CommunityPost.stock_id == stock.id, CommunityPost.parent_id.is_(None))
    return await _page(db, query, cursor, limit)


async def user_posts(db: AsyncSession, viewer: User, nickname: str, cursor: int | None, limit: int) -> dict[str, Any]:
    _, owner = await _visible(db, viewer, nickname)
    query = _posts_query(viewer).where(CommunityPost.user_id == owner.id, CommunityPost.parent_id.is_(None))
    return await _page(db, query, cursor, limit)


async def feed(
    db: AsyncSession, viewer: User, scope: Literal["following", "everyone"], cursor: int | None, limit: int
) -> dict[str, Any]:
    """Newest posts: from the public profiles you follow, or from everyone."""
    query = _posts_query(viewer).where(CommunityPost.parent_id.is_(None))
    if scope == "following":
        followed = select(CommunityFollow.followee_id).where(CommunityFollow.follower_id == viewer.id)
        query = query.where(CommunityPost.user_id.in_(followed), CommunityProfile.is_public.is_(True))
    return await _page(db, query, cursor, limit)


async def _visible_post(db: AsyncSession, viewer: User, post_id: int) -> CommunityPost:
    """A post or comment the viewer can see. A comment under a hidden post is hidden too."""
    row = (await db.execute(_posts_query(viewer).where(CommunityPost.id == post_id))).first()
    if row is None:
        raise _no_post()
    post: CommunityPost = row[0]
    if post.parent_id is not None:
        parent = (await db.execute(_posts_query(viewer).where(CommunityPost.id == post.parent_id))).first()
        if parent is None:
            raise _no_post()
    return post


async def comments(db: AsyncSession, viewer: User, post_id: int, cursor: int | None, limit: int) -> dict[str, Any]:
    post = await _visible_post(db, viewer, post_id)
    return await _page(db, _posts_query(viewer).where(CommunityPost.parent_id == post.id), cursor, limit, oldest_first=True)


async def _check_post_limits(redis: Redis, user: User) -> None:
    for window, seconds, most in (
        ("minute", 60, settings.COMMUNITY_POSTS_PER_MINUTE), ("day", 86_400, settings.COMMUNITY_POSTS_PER_DAY)
    ):
        key = f"community:{window}:user:{user.id}"
        if await rate_limit.hit(redis, key, seconds) > most:
            _, retry = await rate_limit.get_count(redis, key)
            raise AppError(429, "You are posting too fast", {"Retry-After": str(max(retry, 1))}, code="post_rate_limited")


async def create_post(
    db: AsyncSession, redis: Redis, user: User, body: str, *, symbol: str | None = None, parent_id: int | None = None
) -> dict[str, Any]:
    """A post on a stock (symbol), or a comment on a post (parent_id)."""
    if await db.get(CommunityProfile, user.id) is None:
        raise AppError(409, "Choose a community nickname first", code="community_profile_required")
    if parent_id is not None:
        parent = await _visible_post(db, user, parent_id)
        if parent.parent_id is not None:
            raise AppError(422, "You can't reply to a comment", code="post_not_found")
        stock_id = parent.stock_id
    else:
        stock_id = (await find_stock(db, symbol or "")).id
    await _check_post_limits(redis, user)
    post = CommunityPost(user_id=user.id, stock_id=stock_id, parent_id=parent_id, body=body)
    db.add(post)
    await db.commit()
    return _post_out((await db.execute(_posts_query(user).where(CommunityPost.id == post.id))).one())


async def delete_post(db: AsyncSession, user: User, post_id: int) -> None:
    """Delete your own post (its comments go with it) or comment."""
    result = await db.execute(
        delete(CommunityPost).where(
            CommunityPost.id == post_id, CommunityPost.user_id == user.id, CommunityPost.removed_at.is_(None)
        )
    )
    await db.commit()
    if not result.rowcount:  # type: ignore[attr-defined]
        raise _no_post()


async def report_post(db: AsyncSession, user: User, post_id: int, reason: ReportReason) -> None:
    """Report someone else's post. Reporting it twice changes nothing."""
    post = await _visible_post(db, user, post_id)
    if post.user_id == user.id:
        raise AppError(422, "You can't report your own post", code="cannot_report_self")
    if await db.get(CommunityReport, (post.id, user.id)) is None:
        db.add(CommunityReport(post_id=post.id, user_id=user.id, reason=reason))
        try:
            await db.commit()
        except IntegrityError:
            await db.rollback()


# --- moderation (superadmin) -----------------------------------------------------------------


async def reported_posts(db: AsyncSession) -> list[dict[str, Any]]:
    """Posts with open reports, the most reported first."""
    open_reports = (
        select(CommunityReport.post_id, func.count().label("n"))
        .where(CommunityReport.resolved_at.is_(None))
        .group_by(CommunityReport.post_id)
        .subquery()
    )
    rows = (
        await db.execute(
            select(CommunityPost, CommunityProfile.nickname, User.email, Stock.symbol, open_reports.c.n)
            .join(open_reports, open_reports.c.post_id == CommunityPost.id)
            .join(User, User.id == CommunityPost.user_id)
            .outerjoin(CommunityProfile, CommunityProfile.user_id == CommunityPost.user_id)
            .join(Stock, Stock.id == CommunityPost.stock_id)
            .where(CommunityPost.removed_at.is_(None))
            .order_by(open_reports.c.n.desc(), CommunityPost.id)
            .limit(MAX_REPORTED)
        )
    ).all()
    reasons: dict[int, Counter[str]] = {}
    for post_id, reason in (
        await db.execute(
            select(CommunityReport.post_id, CommunityReport.reason).where(
                CommunityReport.post_id.in_([r[0].id for r in rows]), CommunityReport.resolved_at.is_(None)
            )
        )
    ).all():
        reasons.setdefault(post_id, Counter())[reason.value] += 1
    return [
        {"id": post.id, "parent_id": post.parent_id, "symbol": symbol, "body": post.body,
         "created_at": as_utc(post.created_at), "nickname": nickname, "author_email": email, "reports": n,
         "reasons": dict(reasons.get(post.id, {}))}
        for post, nickname, email, symbol, n in rows
    ]


async def resolve_reports(db: AsyncSession, admin: User, client: ClientInfo, post_id: int, *, remove: bool) -> None:
    """Hide the post from everyone, or dismiss its reports and leave it up."""
    post = await db.get(CommunityPost, post_id)
    if post is None or post.removed_at is not None:
        raise _no_post()
    now = utcnow()
    if remove:
        post.removed_at = now
    await db.execute(
        update(CommunityReport)
        .where(CommunityReport.post_id == post_id, CommunityReport.resolved_at.is_(None))
        .values(resolved_at=now)
    )
    event = AuditEvent.community_post_removed if remove else AuditEvent.community_report_dismissed
    await write_audit(db, event, user_id=admin.id, ip=client.ip, user_agent=client.user_agent,
                      details={"post_id": post_id, "author_id": str(post.user_id)})
    await db.commit()
