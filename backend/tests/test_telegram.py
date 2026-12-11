"""Telegram linking (user routes) and the bot's internal API (/internal/telegram/*)."""

import fakeredis
import httpx
import pytest
import respx
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models import Stock, User
from app.models.user import AuditEvent, AuditLog
from app.services.telegram_link import CODE_ALPHABET, CODE_KEY
from tests.conftest import FINNHUB, auth_for

LINK_CODE = "/api/v1/auth/telegram/link-code"
INTERNAL = "/api/v1/internal/telegram"
SECRET = "test-bot-secret-that-is-at-least-32-chars"
QUOTE_JSON = {"c": 190.5, "d": 1.5, "dp": 0.79, "h": 191.0, "l": 188.0, "o": 189.0, "pc": 189.0, "t": 1765000000}
ALICE_TG, BOB_TG = 111_111_111, 222_222_222


def bot(telegram_id: int | None = None) -> dict[str, str]:
    headers = {"X-Bot-Secret": SECRET}
    if telegram_id is not None:
        headers["X-Telegram-Id"] = str(telegram_id)
    return headers


async def new_code(client: AsyncClient, headers: dict[str, str]) -> str:
    resp = await client.post(LINK_CODE, headers=headers)
    assert resp.status_code == 200, resp.text
    return resp.json()["code"]


async def link(client: AsyncClient, code: str, telegram_id: int) -> httpx.Response:
    return await client.post(
        f"{INTERNAL}/link", headers=bot(), json={"code": code, "telegram_id": telegram_id, "telegram_username": "alice_tg"}
    )


@pytest.fixture
async def linked_alice(client: AsyncClient, auth_headers: dict[str, str]) -> dict[str, str]:
    """Alice (from auth_headers) linked to ALICE_TG. Returns her web auth headers."""
    resp = await link(client, await new_code(client, auth_headers), ALICE_TG)
    assert resp.status_code == 200, resp.text
    return auth_headers


async def audit_events(db: AsyncSession, event: AuditEvent) -> list[AuditLog]:
    return list(await db.scalars(select(AuditLog).where(AuditLog.event == event).order_by(AuditLog.id)))


# --- link codes ----------------------------------------------------------------------------


async def test_link_code_format_ttl_and_deep_link(
    client: AsyncClient, auth_headers: dict[str, str], redis: fakeredis.FakeAsyncRedis
) -> None:
    body = (await client.post(LINK_CODE, headers=auth_headers)).json()
    code = body["code"]
    assert len(code) == 8 and set(code) <= set(CODE_ALPHABET) and not set(code) & set("0O1I")
    assert body["expires_in"] == 600
    assert body["deep_link"] == f"https://t.me/gis_test_bot?start={code}"
    assert 590 <= await redis.ttl(CODE_KEY + code) <= 600
    assert (await client.post(LINK_CODE)).status_code == 401


async def test_link_code_limit_five_per_hour(client: AsyncClient, auth_headers: dict[str, str]) -> None:
    for _ in range(5):
        assert (await client.post(LINK_CODE, headers=auth_headers)).status_code == 200
    resp = await client.post(LINK_CODE, headers=auth_headers)
    assert resp.status_code == 429 and int(resp.headers["Retry-After"]) > 0


async def test_link_is_single_use_and_writes_audit(
    client: AsyncClient, auth_headers: dict[str, str], db: AsyncSession
) -> None:
    code = await new_code(client, auth_headers)
    resp = await link(client, code.lower(), ALICE_TG)  # case-insensitive
    assert resp.status_code == 200
    assert resp.json() == {"display_name": "Alice", "language": "en", "timezone": "Asia/Seoul",
                           "announcements_enabled": True}
    assert resp.headers["X-User-Language"] == "en"

    again = await link(client, code, BOB_TG)
    assert again.status_code == 400 and again.json()["code"] == "invalid_code"

    user = await db.scalar(select(User).where(User.email == "alice@example.com"))
    assert user is not None and user.telegram_id == ALICE_TG
    [row] = await audit_events(db, AuditEvent.telegram_linked)
    assert row.user_id == user.id and row.details == {"telegram_id": ALICE_TG, "telegram_username": "alice_tg"}


async def test_wrong_or_expired_code_fails(
    client: AsyncClient, auth_headers: dict[str, str], redis: fakeredis.FakeAsyncRedis
) -> None:
    assert (await link(client, "ZZZZZZZZ", ALICE_TG)).status_code == 400
    assert (await link(client, "not a code!", ALICE_TG)).status_code == 400
    code = await new_code(client, auth_headers)
    await redis.delete(CODE_KEY + code)  # what the 10-minute TTL does
    resp = await link(client, code, ALICE_TG)
    assert resp.status_code == 400 and resp.json()["detail"] == "Invalid or expired link code"


async def test_telegram_id_linked_to_another_user_is_409(
    client: AsyncClient, linked_alice: dict[str, str], db: AsyncSession
) -> None:
    bob = await auth_for(client, "bob@example.com")
    bob_code = await new_code(client, bob)
    resp = await link(client, bob_code, ALICE_TG)
    assert resp.status_code == 409 and resp.json()["code"] == "already_linked"
    # The code was not burnt: Bob can still use it from his own Telegram.
    assert (await link(client, bob_code, BOB_TG)).status_code == 200
    # Alice linking her own account again is fine.
    assert (await link(client, await new_code(client, linked_alice), ALICE_TG)).status_code == 200
    assert len(await audit_events(db, AuditEvent.telegram_linked)) == 2


async def test_link_attempts_rate_limited_per_telegram_id(client: AsyncClient, auth_headers: dict[str, str]) -> None:
    for _ in range(5):
        assert (await link(client, "ZZZZZZZZ", ALICE_TG)).status_code == 400
    good = await new_code(client, auth_headers)
    assert (await link(client, good, ALICE_TG)).status_code == 429  # even a valid code
    assert (await link(client, good, BOB_TG)).status_code == 200  # other ids unaffected


async def test_unlink_from_web_and_from_bot(client: AsyncClient, linked_alice: dict[str, str], db: AsyncSession) -> None:
    assert (await client.get(f"{INTERNAL}/me", headers=bot(ALICE_TG))).status_code == 200
    assert (await client.delete("/api/v1/auth/telegram", headers=linked_alice)).status_code == 204
    resp = await client.get(f"{INTERNAL}/me", headers=bot(ALICE_TG))
    assert resp.status_code == 401 and resp.json() == {"detail": "Telegram account is not linked", "code": "not_linked"}

    await link(client, await new_code(client, linked_alice), ALICE_TG)
    assert (await client.post(f"{INTERNAL}/unlink", headers=bot(), json={"telegram_id": ALICE_TG})).status_code == 204
    assert (await client.post(f"{INTERNAL}/unlink", headers=bot(), json={"telegram_id": ALICE_TG})).status_code == 401
    reasons = [row.details["reason"] for row in await audit_events(db, AuditEvent.telegram_unlinked)]  # type: ignore[index]
    assert reasons == ["web", "bot"]


# --- internal API authentication -----------------------------------------------------------


async def test_internal_routes_require_the_bot_secret(client: AsyncClient, linked_alice: dict[str, str]) -> None:
    url = f"{INTERNAL}/me"
    tg = {"X-Telegram-Id": str(ALICE_TG)}
    assert (await client.get(url, headers=tg)).status_code == 401
    assert (await client.get(url, headers=tg | {"X-Bot-Secret": "wrong" * 8})).status_code == 403
    # A valid user access token alone is NOT accepted, nor with a wrong secret.
    assert (await client.get(url, headers=tg | linked_alice)).status_code == 401
    assert (await client.get(url, headers=tg | linked_alice | {"X-Bot-Secret": "x"})).status_code == 403
    # Not even for linking.
    resp = await client.post(f"{INTERNAL}/link", headers=linked_alice, json={"code": "ABCDEFGH", "telegram_id": 5})
    assert resp.status_code == 401
    assert (await client.get(url, headers=bot(ALICE_TG))).status_code == 200


async def test_internal_api_off_without_secret(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "BOT_API_SECRET", None)
    assert (await client.get(f"{INTERNAL}/me", headers=bot(ALICE_TG))).status_code == 503


async def test_unlinked_and_invalid_telegram_ids(client: AsyncClient) -> None:
    assert (await client.get(f"{INTERNAL}/me", headers=bot(999))).status_code == 401
    assert (await client.get(f"{INTERNAL}/me", headers=bot())).status_code == 422  # header missing
    assert (await client.get(f"{INTERNAL}/me", headers=bot() | {"X-Telegram-Id": "-5"})).status_code == 422
    assert (await client.get(f"{INTERNAL}/me", headers=bot() | {"X-Telegram-Id": "abc"})).status_code == 422


async def test_rate_limit_per_telegram_id(client: AsyncClient, linked_alice: dict[str, str]) -> None:
    for _ in range(settings.BOT_REQUESTS_PER_MINUTE - 1):  # linking used one request
        assert (await client.get(f"{INTERNAL}/me", headers=bot(ALICE_TG))).status_code == 200
    resp = await client.get(f"{INTERNAL}/me", headers=bot(ALICE_TG))
    assert resp.status_code == 429 and resp.json()["code"] == "rate_limited" and "Retry-After" in resp.headers
    # Unlinked ids are limited too (before the user lookup), and ids are independent.
    assert (await client.get(f"{INTERNAL}/me", headers=bot(999))).status_code == 401


# --- internal API features -----------------------------------------------------------------


async def test_quote_and_market(
    client: AsyncClient, linked_alice: dict[str, str], respx_mock: respx.MockRouter
) -> None:
    respx_mock.get(f"{FINNHUB}/quote").mock(return_value=httpx.Response(200, json=QUOTE_JSON))
    resp = await client.get(f"{INTERNAL}/quote/aapl", headers=bot(ALICE_TG))
    assert resp.status_code == 200
    body = resp.json()
    assert body["symbol"] == "AAPL" and body["price"] == 190.5 and body["delayed"] is True and body["disclaimer"]
    assert resp.headers["X-User-Timezone"] == "Asia/Seoul"
    assert (await client.get(f"{INTERNAL}/quote/AA$PL", headers=bot(ALICE_TG))).status_code == 422
    market = (await client.get(f"{INTERNAL}/market", headers=bot(ALICE_TG))).json()
    assert [i["symbol"] for i in market["items"]] == ["SPY", "QQQ", "DIA"]


async def test_default_watchlist_add_get_remove(
    client: AsyncClient, linked_alice: dict[str, str], respx_mock: respx.MockRouter, stocks: dict[str, Stock]
) -> None:
    respx_mock.get(f"{FINNHUB}/quote").mock(return_value=httpx.Response(200, json=QUOTE_JSON))
    h = bot(ALICE_TG)
    assert (await client.post(f"{INTERNAL}/watchlist/items", headers=h, json={"symbol": "aapl"})).status_code == 201
    dup = await client.post(f"{INTERNAL}/watchlist/items", headers=h, json={"symbol": "AAPL"})
    assert dup.status_code == 409 and dup.json()["code"] == "already_in_watchlist"
    unknown = await client.post(f"{INTERNAL}/watchlist/items", headers=h, json={"symbol": "NOPE"})
    assert unknown.status_code == 404 and unknown.json()["code"] == "symbol_not_found"
    assert (await client.post(f"{INTERNAL}/watchlist/items", headers=h, json={"symbol": "<b>"})).status_code == 422
    # Errors still carry the user's language.
    assert unknown.headers["X-User-Language"] == "en"

    detail = (await client.get(f"{INTERNAL}/watchlist", headers=h)).json()
    assert detail["name"] == "My Watchlist" and [i["symbol"] for i in detail["items"]] == ["AAPL"]
    assert detail["items"][0]["quote"]["price"] == 190.5
    # Same list as the web app sees.
    web = (await client.get("/api/v1/watchlists", headers=linked_alice)).json()["items"]
    assert web[0]["id"] == detail["id"] and web[0]["item_count"] == 1

    assert (await client.delete(f"{INTERNAL}/watchlist/items/AAPL", headers=h)).status_code == 204
    gone = await client.delete(f"{INTERNAL}/watchlist/items/AAPL", headers=h)
    assert gone.status_code == 404 and gone.json()["code"] == "not_in_watchlist"


async def test_alerts_create_list_pause_delete(
    client: AsyncClient, linked_alice: dict[str, str], respx_mock: respx.MockRouter, stocks: dict[str, Stock]
) -> None:
    respx_mock.get(f"{FINNHUB}/quote").mock(return_value=httpx.Response(200, json=QUOTE_JSON))
    h = bot(ALICE_TG)
    resp = await client.post(
        f"{INTERNAL}/alerts", headers=h, json={"symbol": "aapl", "condition": "price_above", "threshold": 200}
    )
    assert resp.status_code == 201
    alert = resp.json()
    assert alert["symbol"] == "AAPL" and alert["channel"] == "telegram" and alert["is_active"]

    # Backend validation applies: never trust the bot.
    for bad in (
        {"symbol": "AAPL", "condition": "price_above", "threshold": 0},
        {"symbol": "AAPL", "condition": "pct_change_up", "threshold": 80},
        {"symbol": "AAPL", "condition": "buy", "threshold": 5},
        {"symbol": "AAPL;DROP", "condition": "price_below", "threshold": 5},
    ):
        assert (await client.post(f"{INTERNAL}/alerts", headers=h, json=bad)).status_code == 422, bad

    listed = (await client.get(f"{INTERNAL}/alerts?active=true", headers=h)).json()
    assert [a["id"] for a in listed["items"]] == [alert["id"]] and listed["items"][0]["current_price"] == 190.5

    paused = await client.patch(f"{INTERNAL}/alerts/{alert['id']}", headers=h, json={"is_active": False})
    assert paused.status_code == 200 and paused.json()["is_active"] is False
    assert (await client.get(f"{INTERNAL}/alerts?active=true", headers=h)).json()["items"] == []

    # Another linked user cannot touch it.
    bob = await auth_for(client, "bob@example.com")
    await link(client, await new_code(client, bob), BOB_TG)
    other = await client.delete(f"{INTERNAL}/alerts/{alert['id']}", headers=bot(BOB_TG))
    assert other.status_code == 404 and other.json()["code"] == "alert_not_found"

    assert (await client.delete(f"{INTERNAL}/alerts/{alert['id']}", headers=h)).status_code == 204


async def test_language(client: AsyncClient, linked_alice: dict[str, str]) -> None:
    resp = await client.put(f"{INTERNAL}/language", headers=bot(ALICE_TG), json={"language": "uz"})
    assert resp.status_code == 200 and resp.json()["language"] == "uz"
    assert resp.headers["X-User-Language"] == "uz"
    assert (await client.get("/api/v1/users/me", headers=linked_alice)).json()["language"] == "uz"
    assert (await client.put(f"{INTERNAL}/language", headers=bot(ALICE_TG), json={"language": "fr"})).status_code == 422
