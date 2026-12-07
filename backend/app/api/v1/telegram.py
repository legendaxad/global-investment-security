"""Telegram account linking for logged-in users (prefix /auth/telegram)."""

from fastapi import APIRouter, Response, status

from app.api.deps import CurrentUser, DbSession, RedisClient
from app.schemas.telegram import LinkCodeResponse
from app.services import telegram_link

router = APIRouter(prefix="/auth/telegram", tags=["telegram"])


@router.post("/link-code", response_model=LinkCodeResponse)
async def create_link_code(user: CurrentUser, redis: RedisClient) -> LinkCodeResponse:
    """A single-use code (10 minutes) to link Telegram: open deep_link, or send /link <code> to the bot."""
    code = await telegram_link.create_link_code(redis, user)
    return LinkCodeResponse(code=code.code, expires_in=code.expires_in, deep_link=code.deep_link)


@router.delete("", status_code=status.HTTP_204_NO_CONTENT)
async def unlink_telegram(user: CurrentUser, db: DbSession) -> Response:
    """Unlink Telegram. Alerts stay; they are no longer delivered to Telegram."""
    await telegram_link.unlink(db, user, reason="web")
    return Response(status_code=status.HTTP_204_NO_CONTENT)
