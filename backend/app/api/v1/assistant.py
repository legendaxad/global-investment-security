"""AI market assistant: ask Claude about stocks, the (virtual) portfolio, watchlists and events.

Explains and analyses only: no price predictions, no buy or sell instructions. See
app.services.assistant for the tools and the rules Claude follows.
"""

import asyncio
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field, field_validator

from app.api.deps import CurrentUser, DbSession, MarketData, RedisClient, market_rate_limit
from app.core.config import settings
from app.core.errors import AppError
from app.services import assistant

router = APIRouter(prefix="/assistant", tags=["assistant"])


class AssistantStatus(BaseModel):
    enabled: bool
    daily_limit: int
    remaining_today: int
    max_message_chars: int
    disclaimer: str = assistant.DISCLAIMER


class ChatRequest(BaseModel):
    message: str = Field(min_length=1)
    history: Annotated[list[assistant.ChatTurn], Field(max_length=100)] = []

    @field_validator("message")
    @classmethod
    def _message(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Message is empty")
        if len(value) > settings.AI_MAX_MESSAGE_CHARS:
            raise ValueError(f"Message is longer than {settings.AI_MAX_MESSAGE_CHARS} characters")
        return value


class ChatResponse(assistant.ChatResult):
    disclaimer: str = assistant.DISCLAIMER


@router.get("/status", response_model=AssistantStatus)
async def status(user: CurrentUser, redis: RedisClient) -> AssistantStatus:
    """Whether the assistant is configured, and how many questions are left today."""
    return AssistantStatus(
        enabled=settings.assistant_enabled,
        daily_limit=settings.AI_MESSAGES_PER_DAY,
        remaining_today=await assistant.remaining_today(redis, user),
        max_message_chars=settings.AI_MAX_MESSAGE_CHARS,
    )


@router.post("/chat", response_model=ChatResponse, dependencies=[Depends(market_rate_limit)])
async def chat(
    body: ChatRequest, user: CurrentUser, db: DbSession, redis: RedisClient, market: MarketData
) -> ChatResponse:
    """Answer one question. The page sends the earlier turns (text only) as `history`;
    nothing is stored. 503 when no Claude API key is configured, 429 over the limits."""
    if not settings.assistant_enabled:
        raise AppError(503, "The AI assistant is not configured", code="assistant_disabled")
    remaining = await assistant.check_quota(redis, user)
    try:
        async with asyncio.timeout(settings.AI_CHAT_DEADLINE_SECONDS):
            result = await assistant.chat(db, market, user, body.history, body.message, remaining)
    except TimeoutError:
        raise AppError(503, "The AI assistant took too long. Try a simpler question.",
                       code="assistant_timeout") from None
    return ChatResponse(**result.model_dump())
