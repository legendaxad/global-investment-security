"""send_telegram_notifications with the Telegram Bot API mocked by respx."""

import json
import logging
import time
import uuid
from datetime import timedelta

import fakeredis
import httpx
import pytest
import respx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import settings
from app.models import Notification, User
from app.models.base import utcnow
from app.models.features import NotificationChannel, NotificationStatus
from app.models.user import AuditEvent, AuditLog, Language
from app.services.telegram_sender import (
    PAUSE_KEY,
    TelegramSender,
    build_sender,
    run_send_telegram,
    send_telegram_notifications,
)

TOKEN = "123456789:TEST-tg-token-S3CRET_abcdefghijk"
SEND_URL = f"https://api.telegram.org/bot{TOKEN}/sendMessage"
OK = httpx.Response(200, json={"ok": True, "result": {"message_id": 1}})


@pytest.fixture
async def sender() -> TelegramSender:
    sender = build_sender()
    assert sender is not None
    return sender


async def add_user(
    db: AsyncSession, email: str, telegram_id: int | None, language: Language = Language.en
) -> uuid.UUID:
    user = User(
        email=email, password_hash="x", display_name=email.split("@")[0], telegram_id=telegram_id, language=language
    )
    db.add(user)
    await db.commit()
    return user.id


async def queue(
    db: AsyncSession,
    user_id: uuid.UUID,
    message: str = "AAPL is $201.30, above your alert at $200.00. Delayed data. Not financial advice.",
    channel: NotificationChannel = NotificationChannel.telegram,
    **extra: object,
) -> int:
    notification = Notification(user_id=user_id, channel=channel, message=message, **extra)
    db.add(notification)
    await db.commit()
    return notification.id


async def reload(db: AsyncSession, notification_id: int) -> Notification:
    db.expire_all()
    notification = await db.get(Notification, notification_id)
    assert notification is not None
    return notification


async def test_sent_marks_sent_and_escapes_html(
    session_factory: async_sessionmaker[AsyncSession],
    db: AsyncSession,
    redis: fakeredis.FakeAsyncRedis,
    sender: TelegramSender,
    respx_mock: respx.MockRouter,
) -> None:
    route = respx_mock.post(SEND_URL).mock(return_value=OK)
    user = await add_user(db, "a@example.com", 4242)
    nid = await queue(db, user, message='<script>alert("x")</script> & AT&T <b>')

    summary = await send_telegram_notifications(session_factory, redis, sender)
    assert (summary.picked, summary.sent) == (1, 1)
    notification = await reload(db, nid)
    assert notification.status is NotificationStatus.sent and notification.sent_at is not None

    payload = json.loads(route.calls.last.request.content)
    assert payload["chat_id"] == 4242 and payload["parse_mode"] == "HTML"
    assert "&lt;script&gt;" in payload["text"] and "AT&amp;T &lt;b&gt;" in payload["text"]
    assert "<script>" not in payload["text"]
    assert payload["text"].startswith("\U0001f514 <b>Price alert</b>\n")  # our own markup only

    # Nothing left: a second run sends nothing.
    assert (await send_telegram_notifications(session_factory, redis, sender)).picked == 0
    assert route.call_count == 1


async def test_429_leaves_queued_and_pauses(
    session_factory: async_sessionmaker[AsyncSession],
    db: AsyncSession,
    redis: fakeredis.FakeAsyncRedis,
    sender: TelegramSender,
    respx_mock: respx.MockRouter,
) -> None:
    route = respx_mock.post(SEND_URL).mock(
        return_value=httpx.Response(429, json={"ok": False, "error_code": 429, "parameters": {"retry_after": 7}})
    )
    user = await add_user(db, "a@example.com", 4242)
    first, second = await queue(db, user), await queue(db, user)

    summary = await send_telegram_notifications(session_factory, redis, sender)
    assert summary.rate_limited and summary.sent == 0
    assert route.call_count == 1  # stopped at the first 429
    for nid in (first, second):
        n = await reload(db, nid)
        assert n.status is NotificationStatus.queued and n.attempts == 0
    assert 0 < await redis.ttl(PAUSE_KEY) <= 7

    assert "wait" in str(await run_send_telegram(session_factory, redis, sender))  # paused
    assert route.call_count == 1


async def test_403_blocked_fails_and_unlinks(
    session_factory: async_sessionmaker[AsyncSession],
    db: AsyncSession,
    redis: fakeredis.FakeAsyncRedis,
    sender: TelegramSender,
    respx_mock: respx.MockRouter,
) -> None:
    respx_mock.post(SEND_URL).mock(
        return_value=httpx.Response(403, json={"ok": False, "description": "Forbidden: bot was blocked by the user"})
    )
    user = await add_user(db, "a@example.com", 4242)
    first, second = await queue(db, user), await queue(db, user)

    summary = await send_telegram_notifications(session_factory, redis, sender)
    assert summary.blocked == 1
    assert (await reload(db, first)).status is NotificationStatus.failed
    # The user is unlinked, so the second one is no longer for Telegram: stays queued, no failure.
    assert (await reload(db, second)).status is NotificationStatus.queued
    db.expire_all()
    assert (await db.get(User, user)).telegram_id is None  # type: ignore[union-attr]
    [audit] = await db.scalars(select(AuditLog).where(AuditLog.event == AuditEvent.telegram_unlinked))
    assert audit.user_id == user and audit.details == {"telegram_id": 4242, "reason": "bot_blocked"}


async def test_errors_retry_with_backoff_then_fail(
    session_factory: async_sessionmaker[AsyncSession],
    db: AsyncSession,
    redis: fakeredis.FakeAsyncRedis,
    sender: TelegramSender,
    respx_mock: respx.MockRouter,
) -> None:
    route = respx_mock.post(SEND_URL).mock(return_value=httpx.Response(500, json={"ok": False}))
    user = await add_user(db, "a@example.com", 4242)
    nid = await queue(db, user)

    await send_telegram_notifications(session_factory, redis, sender)
    n = await reload(db, nid)
    assert (n.status, n.attempts) == (NotificationStatus.queued, 1)
    assert n.next_attempt_at is not None

    # Backoff: not retried right away.
    assert (await send_telegram_notifications(session_factory, redis, sender)).picked == 0
    later = utcnow() + timedelta(hours=1)
    await send_telegram_notifications(session_factory, redis, sender, now=later)
    assert (await reload(db, nid)).attempts == 2
    await send_telegram_notifications(session_factory, redis, sender, now=later + timedelta(hours=1))
    n = await reload(db, nid)
    assert (n.status, n.attempts) == (NotificationStatus.failed, 3)
    assert route.call_count == 3

    # Network errors count the same way.
    route.mock(side_effect=httpx.ConnectError("boom"))
    other = await queue(db, user)
    await send_telegram_notifications(session_factory, redis, sender)
    assert (await reload(db, other)).attempts == 1


async def test_users_without_telegram_and_other_channels_are_skipped(
    session_factory: async_sessionmaker[AsyncSession],
    db: AsyncSession,
    redis: fakeredis.FakeAsyncRedis,
    sender: TelegramSender,
    respx_mock: respx.MockRouter,
) -> None:
    route = respx_mock.post(SEND_URL).mock(return_value=OK)
    unlinked = await add_user(db, "no-tg@example.com", None)
    linked = await add_user(db, "tg@example.com", 4242)
    skipped = [
        await queue(db, unlinked),
        await queue(db, linked, channel=NotificationChannel.push),
    ]
    wanted = await queue(db, linked)

    summary = await send_telegram_notifications(session_factory, redis, sender)
    assert (summary.picked, summary.sent, summary.failed) == (1, 1, 0)
    assert route.call_count == 1
    assert (await reload(db, wanted)).status is NotificationStatus.sent
    for nid in skipped:
        n = await reload(db, nid)
        assert (n.status, n.attempts) == (NotificationStatus.queued, 0)


async def test_oldest_first_and_batch_size(
    session_factory: async_sessionmaker[AsyncSession],
    db: AsyncSession,
    redis: fakeredis.FakeAsyncRedis,
    sender: TelegramSender,
    respx_mock: respx.MockRouter,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "NOTIFY_BATCH_SIZE", 2)
    route = respx_mock.post(SEND_URL).mock(return_value=OK)
    user = await add_user(db, "a@example.com", 4242)
    ids = [await queue(db, user, message=f"message {i}") for i in range(3)]

    assert (await send_telegram_notifications(session_factory, redis, sender)).sent == 2
    texts = [json.loads(c.request.content)["text"] for c in route.calls]
    assert texts[0].endswith("message 0") and texts[1].endswith("message 1")
    assert (await reload(db, ids[2])).status is NotificationStatus.queued


async def test_global_send_rate_is_limited(
    session_factory: async_sessionmaker[AsyncSession],
    db: AsyncSession,
    redis: fakeredis.FakeAsyncRedis,
    sender: TelegramSender,
    respx_mock: respx.MockRouter,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "TELEGRAM_MESSAGES_PER_SECOND", 2)
    respx_mock.post(SEND_URL).mock(return_value=OK)
    user = await add_user(db, "a@example.com", 4242)
    for _ in range(3):
        await queue(db, user)
    started = time.monotonic()
    assert (await send_telegram_notifications(session_factory, redis, sender)).sent == 3
    assert time.monotonic() - started >= 0.9  # the third message waited for the next second


async def test_not_configured_and_overlap(
    session_factory: async_sessionmaker[AsyncSession], redis: fakeredis.FakeAsyncRedis, sender: TelegramSender
) -> None:
    assert "not set" in str(await run_send_telegram(session_factory, redis, None))
    await redis.set("lock:send_telegram", "other-worker")
    assert "in progress" in str(await run_send_telegram(session_factory, redis, sender))


async def test_token_never_logged(
    session_factory: async_sessionmaker[AsyncSession],
    db: AsyncSession,
    redis: fakeredis.FakeAsyncRedis,
    sender: TelegramSender,
    respx_mock: respx.MockRouter,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    respx_mock.post(SEND_URL).mock(
        side_effect=[httpx.Response(400, json={"ok": False, "description": f"Bad Request: echo bot{TOKEN}"}), OK]
    )
    user = await add_user(db, "a@example.com", 4242)
    await queue(db, user)
    await send_telegram_notifications(session_factory, redis, sender)  # 400 -> warning with description
    logging.getLogger("httpx").info("HTTP Request: POST %s", SEND_URL)  # what httpx logs
    assert "sendMessage" in caplog.text
    assert TOKEN not in caplog.text and "S3CRET" not in caplog.text


def test_worker_schedules_delivery_every_10_seconds() -> None:
    from app.workers.settings import WorkerSettings, schedule

    assert schedule(10) == {"second": {0, 10, 20, 30, 40, 50}}
    names = {job.name for job in WorkerSettings.cron_jobs}
    assert names == {
        "cron:check_alerts", "cron:send_telegram_notifications", "cron:purge_old_records",
        "cron:send_admin_messages", "cron:admin_watch", "cron:daily_report", "cron:fill_paper_orders",
        "cron:earnings_reminders", "cron:dividend_reminders",
    }
    fill = next(job for job in WorkerSettings.cron_jobs if job.name == "cron:fill_paper_orders")
    assert fill.second == {30} and fill.minute == set(range(60))  # every minute, 30 s after check_alerts
    assert WorkerSettings.health_check_interval == 60  # the container health check reads it


# --- translated alert text -------------------------------------------------------------------

DATA = {"v": 1, "symbol": "AAPL", "condition": "price_above", "threshold": "200.0000", "price": 201.3, "change_pct": 1.2}
ENGLISH = "AAPL is $201.30, above your alert at $200.00 (+1.2% today). Delayed data. Not financial advice."


@pytest.mark.parametrize(
    ("language", "title", "body"),
    [
        (Language.en, "Price alert", ENGLISH),
        (Language.uz, "Narx ogohlantirishi",
         "AAPL narxi $201.30, ogohlantirishingizdagi $200.00 dan yuqori (bugun +1.2%). "
         "Kechiktirilgan ma’lumot. Moliyaviy maslahat emas."),
        (Language.ko, "가격 알림",
         "AAPL 현재 $201.30, 알림 기준 $200.00 이상입니다 (오늘 +1.2%). 지연된 데이터입니다. 투자 조언이 아닙니다."),
        (Language.ru, "Ценовое оповещение",
         "AAPL стоит $201.30, выше вашего порога $200.00 (+1.2% за день). "
         "Данные с задержкой. Не является финансовым советом."),
    ],
)
async def test_alert_text_rendered_in_users_language_at_send_time(
    session_factory: async_sessionmaker[AsyncSession],
    db: AsyncSession,
    redis: fakeredis.FakeAsyncRedis,
    sender: TelegramSender,
    respx_mock: respx.MockRouter,
    language: Language,
    title: str,
    body: str,
) -> None:
    route = respx_mock.post(SEND_URL).mock(return_value=OK)
    user = await add_user(db, "a@example.com", 4242, language)
    await queue(db, user, message=ENGLISH, data=DATA)
    await send_telegram_notifications(session_factory, redis, sender)
    assert json.loads(route.calls.last.request.content)["text"] == f"\U0001f514 <b>{title}</b>\n{body}"


async def test_language_is_read_when_sending_not_when_queued(
    session_factory: async_sessionmaker[AsyncSession],
    db: AsyncSession,
    redis: fakeredis.FakeAsyncRedis,
    sender: TelegramSender,
    respx_mock: respx.MockRouter,
) -> None:
    route = respx_mock.post(SEND_URL).mock(return_value=OK)
    user_id = await add_user(db, "a@example.com", 4242, Language.en)
    await queue(db, user_id, message=ENGLISH, data=DATA)
    user = await db.get(User, user_id)
    user.language = Language.uz  # type: ignore[union-attr]  (e.g. /lang uz after the alert fired)
    await db.commit()
    await send_telegram_notifications(session_factory, redis, sender)
    assert "ogohlantirishingizdagi" in json.loads(route.calls.last.request.content)["text"]


@pytest.mark.parametrize("data", [None, {}, {"symbol": "AAPL"}, {"v": 1, "symbol": "AAPL", "condition": "nope"}])
async def test_rows_without_usable_data_send_stored_text(
    session_factory: async_sessionmaker[AsyncSession],
    db: AsyncSession,
    redis: fakeredis.FakeAsyncRedis,
    sender: TelegramSender,
    respx_mock: respx.MockRouter,
    data: dict | None,
) -> None:
    route = respx_mock.post(SEND_URL).mock(return_value=OK)
    user = await add_user(db, "a@example.com", 4242, Language.ru)
    nid = await queue(db, user, message="Old plain text <kept> as is", data=data)
    await send_telegram_notifications(session_factory, redis, sender)
    text = json.loads(route.calls.last.request.content)["text"]
    assert text == "\U0001f514 <b>Ценовое оповещение</b>\nOld plain text &lt;kept&gt; as is"
    assert (await reload(db, nid)).status is NotificationStatus.sent


async def test_dynamic_values_in_data_are_escaped(
    session_factory: async_sessionmaker[AsyncSession],
    db: AsyncSession,
    redis: fakeredis.FakeAsyncRedis,
    sender: TelegramSender,
    respx_mock: respx.MockRouter,
) -> None:
    route = respx_mock.post(SEND_URL).mock(return_value=OK)
    user = await add_user(db, "a@example.com", 4242)
    await queue(db, user, message="x", data=DATA | {"symbol": "<b>X&Y</b>"})
    await send_telegram_notifications(session_factory, redis, sender)
    text = json.loads(route.calls.last.request.content)["text"]
    assert "&lt;b&gt;X&amp;Y&lt;/b&gt; is $201.30" in text and "<b>X" not in text


# --- expiry ----------------------------------------------------------------------------------


async def test_old_queued_notifications_expire_and_are_never_sent(
    session_factory: async_sessionmaker[AsyncSession],
    db: AsyncSession,
    redis: fakeredis.FakeAsyncRedis,
    sender: TelegramSender,
    respx_mock: respx.MockRouter,
) -> None:
    route = respx_mock.post(SEND_URL).mock(return_value=OK)
    linked = await add_user(db, "tg@example.com", 4242)
    unlinked = await add_user(db, "no-tg@example.com", None)
    old = utcnow() - timedelta(hours=25)
    old_linked = await queue(db, linked, created_at=old)
    old_unlinked = await queue(db, unlinked, created_at=old)
    old_push = await queue(db, linked, channel=NotificationChannel.push, created_at=old)
    old_retrying = await queue(db, linked, created_at=old, attempts=1, next_attempt_at=utcnow())
    old_sent = await queue(db, linked, created_at=old, status=NotificationStatus.sent)
    fresh = await queue(db, linked, created_at=utcnow() - timedelta(hours=23))

    summary = await send_telegram_notifications(session_factory, redis, sender)
    assert (summary.expired, summary.sent) == (3, 1)
    assert route.call_count == 1
    statuses = {nid: (await reload(db, nid)).status for nid in (old_linked, old_unlinked, old_push, old_retrying, old_sent, fresh)}
    assert statuses == {
        old_linked: NotificationStatus.expired,
        old_unlinked: NotificationStatus.expired,
        old_push: NotificationStatus.queued,  # other channels are not ours to expire
        old_retrying: NotificationStatus.expired,
        old_sent: NotificationStatus.sent,
        fresh: NotificationStatus.sent,
    }
    # Expired stays expired: later runs never pick it up.
    assert (await send_telegram_notifications(session_factory, redis, sender)).picked == 0
    assert route.call_count == 1


async def test_expiry_runs_even_without_a_bot_token(
    session_factory: async_sessionmaker[AsyncSession], db: AsyncSession, redis: fakeredis.FakeAsyncRedis
) -> None:
    user = await add_user(db, "tg@example.com", 4242)
    nid = await queue(db, user, created_at=utcnow() - timedelta(days=3))
    assert "expired=1" in str(await run_send_telegram(session_factory, redis, None))
    assert (await reload(db, nid)).status is NotificationStatus.expired
