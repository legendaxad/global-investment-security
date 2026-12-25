"""Community: opt-in profiles and privacy, posts, comments, follows, feed, reports, moderation."""

from types import SimpleNamespace

import fakeredis
import pytest
from httpx import AsyncClient
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import settings
from app.models import AuditEvent, AuditLog, CommunityFollow, CommunityPost, CommunityProfile, CommunityReport, User
from app.schemas.community import clean_text
from tests.conftest import PASSWORD, add_stock, login_user, register_user
from tests.test_admin import make_superadmin, unlock

API = "/api/v1/community"
H = dict[str, str]


@pytest.fixture(autouse=True)
def _limits(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "PAPER_TRADING_ENABLED", "on")
    monkeypatch.setattr(settings, "COMMUNITY_POSTS_PER_MINUTE", 1000)


@pytest.fixture
async def stock(db: AsyncSession, exchanges: dict[str, int]) -> None:
    await add_stock(db, next(iter(exchanges.values())), "AAPL", "Apple Inc")
    await add_stock(db, next(iter(exchanges.values())), "KO", "Coca-Cola")


async def member(client: AsyncClient, name: str, *, profile: bool = True, **fields: object) -> H:
    email = f"{name}@example.com"
    await register_user(client, email=email)
    headers = {"Authorization": f"Bearer {(await login_user(client, email=email))['access_token']}"}
    if profile:
        resp = await client.put(f"{API}/me", headers=headers, json={"nickname": name, **fields})
        assert resp.status_code == 200, resp.text
    return headers


async def post(client: AsyncClient, headers: H, body: str = "Thoughts?", symbol: str = "AAPL") -> int:
    resp = await client.post(f"{API}/stocks/{symbol}/posts", headers=headers, json={"body": body})
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


async def bodies(client: AsyncClient, headers: H, path: str) -> list[str]:
    resp = await client.get(f"{API}/{path}", headers=headers)
    assert resp.status_code == 200, resp.text
    return [p["body"] for p in resp.json()["items"]]


async def test_everything_needs_a_login(client: AsyncClient) -> None:
    for path in ("me", "feed", "users/ann", "users/ann/posts", "stocks/AAPL/posts", "posts/1/comments"):
        assert (await client.get(f"{API}/{path}")).status_code == 401, path


async def test_profiles_are_private_until_switched_on(client: AsyncClient) -> None:
    ann, bob = await member(client, "ann"), await member(client, "bob")
    mine = (await client.get(f"{API}/me", headers=ann)).json()
    assert (mine["is_public"], mine["show_performance"], mine["show_rank"]) == (False, False, False)
    # A private profile answers exactly like one that doesn't exist.
    hidden, missing = [await client.get(f"{API}/users/{n}", headers=bob) for n in ("ann", "nobody")]
    assert hidden.status_code == missing.status_code == 404 and hidden.json() == missing.json()
    assert (await client.get(f"{API}/users/ann/posts", headers=bob)).status_code == 404
    assert (await client.put(f"{API}/users/ann/follow", headers=bob)).status_code == 404
    own = await client.get(f"{API}/users/ann", headers=ann)
    assert own.status_code == 200 and own.json()["is_me"] is True


async def test_a_public_profile_shows_only_what_was_chosen(client: AsyncClient, stock: None) -> None:
    ann, bob = await member(client, "ann"), await member(client, "bob")
    lists = [(await client.post("/api/v1/watchlists", headers=ann, json={"name": n})).json()["id"] for n in ("Open", "Secret")]
    for i in lists:
        await client.post(f"/api/v1/watchlists/{i}/items", headers=ann, json={"symbol": "AAPL"})
    await client.get("/api/v1/paper/portfolio", headers=ann)
    await client.put("/api/v1/paper/leaderboard/profile", headers=ann, json={"nickname": "ann"})

    base = {"nickname": "ann", "bio": " Long term\n only ", "is_public": True}
    await client.put(f"{API}/me", headers=ann, json=base)
    seen = (await client.get(f"{API}/users/ANN", headers=bob)).json()
    assert seen["bio"] == "Long term  only"
    assert (seen["performance"], seen["rank"], seen["watchlists"]) == (None, None, [])

    full = base | {"show_performance": True, "show_rank": True, "public_watchlist_ids": [lists[0]]}
    assert (await client.put(f"{API}/me", headers=ann, json=full)).status_code == 200
    resp = await client.get(f"{API}/users/ann", headers=bob)
    seen = resp.json()
    assert seen["performance"]["return_pct"] == 0.0 and seen["rank"] == 1
    assert seen["watchlists"] == [{"name": "Open", "symbols": ["AAPL"]}]
    assert "example.com" not in resp.text and "Secret" not in resp.text and "Alice" not in resp.text

    # Saving again without the list makes it private again.
    await client.put(f"{API}/me", headers=ann, json=base)
    assert (await client.get(f"{API}/users/ann", headers=bob)).json()["watchlists"] == []


async def test_you_cannot_publish_someone_elses_watchlist(client: AsyncClient) -> None:
    ann, bob = await member(client, "ann"), await member(client, "bob")
    theirs = (await client.post("/api/v1/watchlists", headers=ann, json={"name": "Mine"})).json()["id"]
    resp = await client.put(f"{API}/me", headers=bob, json={"nickname": "bob", "public_watchlist_ids": [theirs]})
    assert resp.status_code == 404
    assert [w["is_public"] for w in (await client.get(f"{API}/me", headers=ann)).json()["watchlists"]] == [False]


async def test_nicknames_are_shared_with_the_leaderboard(client: AsyncClient) -> None:
    ann, bob = await member(client, "ann"), await member(client, "bob")
    lb = "/api/v1/paper/leaderboard/profile"
    assert (await client.put(lb, headers=bob, json={"nickname": "ANN"})).json()["code"] == "nickname_taken"
    assert (await client.put(lb, headers=ann, json={"nickname": "Ann_LB"})).status_code == 200
    assert (await client.get(f"{API}/me", headers=ann)).json()["suggested_nickname"] == "Ann_LB"
    taken = await client.put(f"{API}/me", headers=bob, json={"nickname": "ann_lb"})
    assert taken.status_code == 409 and taken.json()["code"] == "nickname_taken"
    for bad in ("ab", "has space", "admin", "<b>x</b>"):
        assert (await client.put(f"{API}/me", headers=bob, json={"nickname": bad})).status_code == 422, bad


async def test_posting_needs_a_nickname_and_valid_text(client: AsyncClient, stock: None) -> None:
    new = await member(client, "newbie", profile=False)
    resp = await client.post(f"{API}/stocks/AAPL/posts", headers=new, json={"body": "hi"})
    assert resp.status_code == 409 and resp.json()["code"] == "community_profile_required"
    ann = await member(client, "ann")
    for bad in ("", "  \n ", "\u202e", "x" * 1001):
        assert (await client.post(f"{API}/stocks/AAPL/posts", headers=ann, json={"body": bad})).status_code == 422
    assert (await client.post(f"{API}/stocks/NOPE/posts", headers=ann, json={"body": "hi"})).status_code == 404


def test_clean_text() -> None:
    assert clean_text(" a\x00b\r\n\n\n\nc\u202e ") == "a b\n\nc"


async def test_posts_comments_and_paging(client: AsyncClient, stock: None) -> None:
    ann, bob = await member(client, "ann"), await member(client, "bob", is_public=True)
    ids = [await post(client, ann, f"p{i}") for i in range(3)]
    await post(client, ann, "other stock", "KO")
    first = (await client.get(f"{API}/stocks/aapl/posts?limit=2", headers=bob)).json()
    assert [p["body"] for p in first["items"]] == ["p2", "p1"]
    assert await bodies(client, bob, f"stocks/AAPL/posts?limit=2&cursor={first['next_cursor']}") == ["p0"]
    assert first["items"][0]["author"] == {"nickname": "ann", "is_public": False} and first["items"][0]["mine"] is False

    for text in ("c0", "c1"):
        made = await client.post(f"{API}/posts/{ids[0]}/comments", headers=bob, json={"body": text})
        assert made.status_code == 201 and made.json()["mine"] is True and made.json()["symbol"] == "AAPL"
    assert await bodies(client, ann, f"posts/{ids[0]}/comments") == ["c0", "c1"]
    # Comments are not posts, are counted on their post, and can't be replied to.
    listed = (await client.get(f"{API}/stocks/AAPL/posts", headers=ann)).json()["items"]
    assert [(p["body"], p["comments"]) for p in listed] == [("p2", 0), ("p1", 0), ("p0", 2)]
    assert (await client.post(f"{API}/posts/{made.json()['id']}/comments", headers=ann, json={"body": "x"})).status_code == 422


async def test_only_the_author_can_delete(client: AsyncClient, db: AsyncSession, stock: None) -> None:
    ann, bob = await member(client, "ann"), await member(client, "bob")
    pid = await post(client, ann)
    await client.post(f"{API}/posts/{pid}/comments", headers=bob, json={"body": "c"})
    assert (await client.delete(f"{API}/posts/{pid}", headers=bob)).status_code == 404
    assert (await client.delete(f"{API}/posts/{pid}", headers=ann)).status_code == 204
    assert await db.scalar(select(func.count()).select_from(CommunityPost)) == 0  # the comment too


async def test_follow_and_feed(client: AsyncClient, stock: None) -> None:
    ann = await member(client, "ann", is_public=True)
    bob = await member(client, "bob")
    await post(client, ann, "from ann")
    await post(client, bob, "from bob")
    assert await bodies(client, bob, "feed") == []
    assert await bodies(client, bob, "feed?scope=everyone") == ["from bob", "from ann"]
    for _ in range(2):  # following twice is the same as once
        assert (await client.put(f"{API}/users/ann/follow", headers=bob)).json() == {"followed_by_me": True, "followers": 1}
    assert await bodies(client, bob, "feed") == ["from ann"]
    assert (await client.get(f"{API}/users/ann", headers=bob)).json()["followed_by_me"] is True
    assert (await client.put(f"{API}/users/ann/follow", headers=ann)).json()["code"] == "cannot_follow_self"

    # Going private takes her out of the feed; unfollowing still works.
    await client.put(f"{API}/me", headers=ann, json={"nickname": "ann"})
    assert await bodies(client, bob, "feed") == []
    assert (await client.delete(f"{API}/users/ann/follow", headers=bob)).json() == {"followed_by_me": False, "followers": 0}
    assert (await client.delete(f"{API}/users/ann/follow", headers=bob)).status_code == 404


async def test_follow_limit(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "COMMUNITY_MAX_FOLLOWING", 1)
    for name in ("ann", "cat"):
        await member(client, name, is_public=True)
    bob = await member(client, "bob")
    assert (await client.put(f"{API}/users/ann/follow", headers=bob)).status_code == 200
    assert (await client.put(f"{API}/users/cat/follow", headers=bob)).json()["code"] == "follow_limit"


async def test_post_rate_limit(client: AsyncClient, stock: None, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "COMMUNITY_POSTS_PER_MINUTE", 2)
    ann = await member(client, "ann")
    for _ in range(2):
        await post(client, ann)
    resp = await client.post(f"{API}/stocks/AAPL/posts", headers=ann, json={"body": "x"})
    assert resp.status_code == 429 and resp.json()["code"] == "post_rate_limited" and int(resp.headers["retry-after"]) > 0


async def test_a_disabled_account_disappears(client: AsyncClient, db: AsyncSession, stock: None) -> None:
    ann, bob = await member(client, "ann", is_public=True), await member(client, "bob")
    pid = await post(client, ann)
    await client.put(f"{API}/users/ann/follow", headers=bob)
    await db.execute(update(User).where(User.email == "ann@example.com").values(is_active=False))
    await db.commit()
    assert await bodies(client, bob, "stocks/AAPL/posts") == [] == await bodies(client, bob, "feed")
    assert (await client.get(f"{API}/users/ann", headers=bob)).status_code == 404
    assert (await client.get(f"{API}/posts/{pid}/comments", headers=bob)).status_code == 404


async def test_deleting_the_account_removes_everything(client: AsyncClient, db: AsyncSession, stock: None) -> None:
    ann, bob = await member(client, "ann", is_public=True), await member(client, "bob", is_public=True)
    mine, theirs = await post(client, ann), await post(client, bob)
    await client.post(f"{API}/posts/{mine}/comments", headers=bob, json={"body": "c"})
    await client.post(f"{API}/posts/{theirs}/report", headers=ann, json={"reason": "spam"})
    await client.put(f"{API}/users/bob/follow", headers=ann)
    await client.put(f"{API}/users/ann/follow", headers=bob)
    assert (await client.post("/api/v1/users/me/delete", headers=ann, json={"password": PASSWORD})).status_code in (200, 204)
    for model, left in ((CommunityProfile, 1), (CommunityPost, 1), (CommunityFollow, 0), (CommunityReport, 0)):
        assert await db.scalar(select(func.count()).select_from(model)) == left, model


async def test_reports_and_moderation(
    client: AsyncClient, session_factory: async_sessionmaker[AsyncSession], db: AsyncSession, stock: None,
    redis: fakeredis.FakeAsyncRedis,
) -> None:
    boss: SimpleNamespace = await make_superadmin(client, session_factory)
    await unlock(client, session_factory, boss)
    ann, bob, cat = [await member(client, n) for n in ("ann", "bob", "cat")]
    bad, fine = await post(client, ann, "Guaranteed 10x, DM me"), await post(client, ann, "Good quarter")
    reply = (await client.post(f"{API}/posts/{bad}/comments", headers=bob, json={"body": "scam"})).json()["id"]

    async def report(headers: H, pid: int, reason: str) -> int:
        return (await client.post(f"{API}/posts/{pid}/report", headers=headers, json={"reason": reason})).status_code

    assert await report(ann, bad, "spam") == 422  # your own
    assert await report(bob, bad, "nonsense") == 422
    assert [await report(bob, bad, "scam"), await report(bob, bad, "scam"), await report(cat, bad, "spam")] == [204] * 3
    assert await report(bob, fine, "other") == 204

    assert (await client.get("/api/v1/admin/reports", headers=ann)).status_code == 404
    listed = (await client.get("/api/v1/admin/reports", headers=boss.headers)).json()["items"]
    assert [(p["id"], p["reports"], p["reasons"]) for p in listed] == [(bad, 2, {"scam": 1, "spam": 1}), (fine, 1, {"other": 1})]
    assert listed[0]["author_email"] == "ann@example.com"

    assert (await client.post(f"/api/v1/admin/reports/{bad}/remove", headers=ann)).status_code == 404
    assert (await client.post(f"/api/v1/admin/reports/{bad}/remove", headers=boss.headers)).status_code == 204
    assert (await client.post(f"/api/v1/admin/reports/{fine}/dismiss", headers=boss.headers)).status_code == 204
    assert (await client.get("/api/v1/admin/reports", headers=boss.headers)).json()["items"] == []
    assert await bodies(client, bob, "stocks/AAPL/posts") == ["Good quarter"]
    # Its thread is closed too, and the author can't delete the record.
    assert (await client.get(f"{API}/posts/{bad}/comments", headers=bob)).status_code == 404
    assert await report(cat, reply, "spam") == 404
    assert (await client.delete(f"{API}/posts/{bad}", headers=ann)).status_code == 404
    events = (await db.scalars(select(AuditLog.event).where(AuditLog.details.is_not(None)))).all()
    assert {AuditEvent.community_post_removed, AuditEvent.community_report_dismissed} <= set(events)
