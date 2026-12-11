"""Public: ask for an invite (/request-access on the website). No login.

The answer is always 202 {"status": "received"}: for a stored request, a filled-in honeypot, a
repeated email, or an email that already has an account. Only the per-IP limit answers 429,
and a missing or wrong CAPTCHA (when Turnstile is configured) 400/503.
"""

from fastapi import APIRouter, status

from app.api.deps import Client, DbSession, RedisClient
from app.core import rate_limit
from app.schemas.admin import AccessRequestCreate, AccessRequestReceived
from app.services import admin_ops, captcha

router = APIRouter(prefix="/access-requests", tags=["access requests"])


@router.post("", response_model=AccessRequestReceived, status_code=status.HTTP_202_ACCEPTED)
async def request_access(
    data: AccessRequestCreate, db: DbSession, redis: RedisClient, client: Client
) -> AccessRequestReceived:
    await captcha.verify(data.captcha_token, "access_request", client.ip)
    if data.website:  # honeypot: only bots fill in the hidden field
        await rate_limit.hit(redis, f"access_request:ip:{client.ip or 'unknown'}", 3600)
        return AccessRequestReceived()
    await admin_ops.submit_request(
        db, redis,
        admin_ops.RequestInput(name=data.name, email=str(data.email), reason=data.reason,
                               telegram_username=data.telegram_username, language=data.language),
        client,
    )
    return AccessRequestReceived()
