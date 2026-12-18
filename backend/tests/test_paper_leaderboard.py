"""Paper trading leaderboard: opt-in nicknames, ranking at cached prices, privacy."""

from decimal import Decimal

import fakeredis
import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models import User
from app.models.paper import PaperPortfolio
from app.services import paper_leaderboard
from tests.conftest import login_user, register_user

API = "/api/v1/paper"


@pytest.fixture(autouse=True)
def _paper_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "PAPER_TRADING_ENABLED", "on")


async def _user(client: AsyncClient, email: str) -> dict[str, str]:
    await register_user(client, email=email)
    tokens = await login_user(client, email=email)
    return {"Authorization": f"Bearer {tokens['access_token']}"}


async def _set_cash(db: AsyncSession, email: str, cash: str) -> None:
    user = await db.scalar(select(User).where(User.email == email))
    portfolio = await db.scalar(select(PaperPortfolio).where(PaperPortfolio.user_id == user.id))  # type: ignore[union-attr]
    portfolio.cash = Decimal(cash)  # type: ignore[union-attr]
    await db.commit()


async def test_join_rank_and_privacy(client: AsyncClient, db: AsyncSession, redis: fakeredis.FakeAsyncRedis) -> None:
    a = await _user(client, "a@example.com")
    b = await _user(client, "b@example.com")
    c = await _user(client, "c@example.com")
    for h in (a, b, c):
        assert (await client.get(f"{API}/portfolio", headers=h)).status_code == 200
    await _set_cash(db, "a@example.com", "110000")
    await _set_cash(db, "b@example.com", "95000")
    await _set_cash(db, "c@example.com", "200000")  # never joins

    empty = (await client.get(f"{API}/leaderboard", headers=a)).json()
    assert empty["entries"] == [] and empty["me"] is None and empty["nickname"] is None

    resp = await client.put(f"{API}/leaderboard/profile", json={"nickname": "Bull_Run"}, headers=a)
    assert resp.status_code == 200, resp.text
    await client.put(f"{API}/leaderboard/profile", json={"nickname": "bear-1"}, headers=b)

    body = (await client.get(f"{API}/leaderboard", headers=b)).json()
    assert [(e["rank"], e["nickname"], e["return_pct"]) for e in body["entries"]] == [(1, "Bull_Run", 10.0), (2, "bear-1", -5.0)]
    assert body["me"]["rank"] == 2 and body["players"] == 2
    assert "example.com" not in str(body)

    # Leaving removes you at once (the cache is dropped).
    left = (await client.put(f"{API}/leaderboard/profile", json={"nickname": None}, headers=a)).json()
    assert [e["nickname"] for e in left["entries"]] == ["bear-1"] and left["nickname"] is None


async def test_nickname_rules(client: AsyncClient) -> None:
    a = await _user(client, "a@example.com")
    b = await _user(client, "b@example.com")
    assert (await client.put(f"{API}/leaderboard/profile", json={"nickname": "Trader"}, headers=a)).status_code == 200
    taken = await client.put(f"{API}/leaderboard/profile", json={"nickname": "trader"}, headers=b)
    assert taken.status_code == 409 and taken.json()["code"] == "nickname_taken"
    for bad in ["ab", "has space", "<script>", "admin", "x" * 21]:
        resp = await client.put(f"{API}/leaderboard/profile", json={"nickname": bad}, headers=b)
        assert resp.status_code == 422, bad
    # Renaming to your own name in another case is fine.
    assert (await client.put(f"{API}/leaderboard/profile", json={"nickname": "TRADER"}, headers=a)).status_code == 200


async def test_off_means_404(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    a = await _user(client, "a@example.com")
    monkeypatch.setattr(settings, "PAPER_TRADING_ENABLED", "off")
    assert (await client.get(f"{API}/leaderboard", headers=a)).status_code == 404


def test_validate_nickname_trims() -> None:
    assert paper_leaderboard.validate_nickname("  ok_name ") == "ok_name"
