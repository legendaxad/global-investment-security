"""Notifications API: user-scoped, newest first, cursor pagination, mark as read."""

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Notification, NotificationChannel, User
from app.models.features import NotificationStatus
from tests.conftest import auth_for

API = "/api/v1/notifications"


async def add_notifications(db: AsyncSession, email: str, count: int, prefix: str) -> None:
    user = await db.scalar(select(User).where(User.email == email))
    assert user is not None
    for i in range(count):
        db.add(Notification(user_id=user.id, channel=NotificationChannel.telegram, message=f"{prefix} {i}"))
        await db.commit()  # one by one, so ids follow creation order


async def test_requires_auth(client: AsyncClient) -> None:
    assert (await client.get(API)).status_code == 401


async def test_list_is_user_scoped_newest_first_with_cursor(
    client: AsyncClient, auth_headers: dict[str, str], db: AsyncSession
) -> None:
    bob = await auth_for(client, "bob@example.com")
    await add_notifications(db, "alice@example.com", 5, "alice")
    await add_notifications(db, "bob@example.com", 2, "bob")

    page1 = (await client.get(f"{API}?limit=2", headers=auth_headers)).json()
    assert [n["message"] for n in page1["items"]] == ["alice 4", "alice 3"]
    assert page1["next_cursor"]
    page2 = (await client.get(f"{API}?limit=2&before={page1['next_cursor']}", headers=auth_headers)).json()
    assert [n["message"] for n in page2["items"]] == ["alice 2", "alice 1"]
    page3 = (await client.get(f"{API}?limit=2&before={page2['next_cursor']}", headers=auth_headers)).json()
    assert [n["message"] for n in page3["items"]] == ["alice 0"] and page3["next_cursor"] is None

    bob_items = (await client.get(API, headers=bob)).json()["items"]
    assert [n["message"] for n in bob_items] == ["bob 1", "bob 0"]
    assert all(n["status"] == "queued" and n["read_at"] is None for n in bob_items)


async def test_bad_cursor_and_limit(client: AsyncClient, auth_headers: dict[str, str]) -> None:
    assert (await client.get(f"{API}?before=abc", headers=auth_headers)).status_code == 422
    assert (await client.get(f"{API}?before=-1", headers=auth_headers)).status_code == 422
    assert (await client.get(f"{API}?limit=0", headers=auth_headers)).status_code == 422
    assert (await client.get(f"{API}?limit=101", headers=auth_headers)).status_code == 422


async def test_mark_read(client: AsyncClient, auth_headers: dict[str, str], db: AsyncSession) -> None:
    bob = await auth_for(client, "bob@example.com")
    await add_notifications(db, "alice@example.com", 1, "alice")
    [item] = (await client.get(API, headers=auth_headers)).json()["items"]

    # Someone else's notification: 404, and it stays unread.
    assert (await client.post(f"{API}/{item['id']}/read", headers=bob)).status_code == 404
    resp = await client.post(f"{API}/{item['id']}/read", headers=auth_headers)
    assert resp.status_code == 200 and resp.json()["read_at"] is not None
    again = await client.post(f"{API}/{item['id']}/read", headers=auth_headers)
    assert again.json()["read_at"] == resp.json()["read_at"]  # idempotent
    assert (await client.post(f"{API}/999999/read", headers=auth_headers)).status_code == 404


async def test_expired_and_alert_data_are_listed(
    client: AsyncClient, auth_headers: dict[str, str], db: AsyncSession
) -> None:
    user = await db.scalar(select(User).where(User.email == "alice@example.com"))
    assert user is not None
    data = {"v": 1, "symbol": "AAPL", "condition": "price_above", "threshold": "200.0000", "price": 201.3, "change_pct": 1.2}
    db.add(Notification(user_id=user.id, channel=NotificationChannel.telegram, message="old", status=NotificationStatus.expired))
    await db.commit()
    db.add(Notification(user_id=user.id, channel=NotificationChannel.telegram, message="new", data=data))
    await db.commit()
    items = (await client.get(API, headers=auth_headers)).json()["items"]
    assert [(n["message"], n["status"], n["data"]) for n in items] == [("new", "queued", data), ("old", "expired", None)]
    assert (await client.get(f"{API}?limit=1", headers=auth_headers)).json()["items"][0]["data"]["symbol"] == "AAPL"
