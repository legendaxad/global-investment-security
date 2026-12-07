"""GET / PATCH /users/me."""

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import User

ME = "/api/v1/users/me"


async def test_me_shows_telegram_status_not_id(client: AsyncClient, auth_headers: dict[str, str], db: AsyncSession) -> None:
    body = (await client.get(ME, headers=auth_headers)).json()
    assert body["telegram_linked"] is False and "telegram_id" not in body
    user = await db.scalar(select(User).where(User.email == "alice@example.com"))
    user.telegram_id = 4242  # type: ignore[union-attr]
    await db.commit()
    body = (await client.get(ME, headers=auth_headers)).json()
    assert body["telegram_linked"] is True and "4242" not in str(body)


async def test_patch_me_updates_fields(client: AsyncClient, auth_headers: dict[str, str]) -> None:
    resp = await client.patch(ME, headers=auth_headers, json={"display_name": "  Alice K ", "language": "uz", "timezone": "Asia/Tashkent"})
    assert resp.status_code == 200
    body = resp.json()
    assert (body["display_name"], body["language"], body["timezone"]) == ("Alice K", "uz", "Asia/Tashkent")
    # Partial update keeps the rest.
    body = (await client.patch(ME, headers=auth_headers, json={"language": "ko"})).json()
    assert (body["display_name"], body["language"], body["timezone"]) == ("Alice K", "ko", "Asia/Tashkent")
    assert (await client.get(ME, headers=auth_headers)).json()["language"] == "ko"


async def test_patch_me_validation(client: AsyncClient, auth_headers: dict[str, str]) -> None:
    for bad in (
        {"timezone": "Mars/Olympus"},
        {"timezone": "asia/seoul"},
        {"timezone": "../../etc/passwd"},
        {"language": "fr"},
        {"display_name": ""},
        {"display_name": "x" * 61},
        {"email": "new@example.com"},  # not changeable here
        {"is_2fa_enabled": False},
    ):
        assert (await client.patch(ME, headers=auth_headers, json=bad)).status_code == 422, bad
    assert (await client.patch(ME, json={"language": "uz"})).status_code == 401
