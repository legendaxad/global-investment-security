"""Schemas for Telegram linking and the bot's internal API."""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.models.user import Language

# Telegram user ids are positive and fit in 52 bits today; BIGINT holds them.
TelegramId = Annotated[int, Field(gt=0, lt=2**63)]


class LinkCodeResponse(BaseModel):
    code: str
    expires_in: int = Field(description="Seconds until the code expires")
    deep_link: str | None = Field(description="https://t.me/<bot>?start=<code>; null if TELEGRAM_BOT_USERNAME is unset")


class TelegramLinkRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=32)]
    telegram_id: TelegramId
    telegram_username: Annotated[str, StringConstraints(max_length=64)] | None = None


class TelegramUnlinkRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    telegram_id: TelegramId


class LinkedUserOut(BaseModel):
    display_name: str
    language: Language
    timezone: str
    announcements_enabled: bool = True


class AnnouncementsUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool


class LanguageUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    language: Language
