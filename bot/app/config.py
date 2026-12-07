"""Bot settings, from environment variables only (the root .env when run locally)."""

import re
from functools import lru_cache
from typing import Literal

from pydantic import SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

MIN_SECRET_LENGTH = 32
# Telegram allows 1-256 characters A-Z a-z 0-9 _ - in secret_token.
WEBHOOK_SECRET_RE = re.compile(r"^[A-Za-z0-9_-]{32,256}$")
WEBHOOK_PATH_RE = re.compile(r"^[A-Za-z0-9_-]{16,128}$")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=("../.env", ".env"), env_file_encoding="utf-8", extra="ignore")

    TELEGRAM_BOT_TOKEN: SecretStr | None = None
    BOT_API_SECRET: SecretStr | None = None
    BACKEND_URL: str = "http://backend:8000"
    BACKEND_TIMEOUT_SECONDS: float = 20.0  # a watchlist with many symbols can take a while
    LOG_LEVEL: str = "INFO"
    LOG_FORMAT: Literal["text", "json"] = "text"
    SENTRY_DSN: SecretStr | None = None
    SENTRY_ENVIRONMENT: str = "production"

    # --- Webhook mode (Week 6). Polling stays the default. ---
    BOT_MODE: Literal["polling", "webhook"] = "polling"
    # Public HTTPS origin Telegram calls, e.g. https://example.com (Nginx forwards to us).
    TELEGRAM_WEBHOOK_BASE_URL: str = ""
    # Random path segment: /telegram/webhook/<this>. Keeps random scanners off the handler.
    TELEGRAM_WEBHOOK_PATH: SecretStr | None = None
    # Sent by Telegram in X-Telegram-Bot-Api-Secret-Token; compared in constant time.
    TELEGRAM_WEBHOOK_SECRET: SecretStr | None = None
    WEBHOOK_HOST: str = "0.0.0.0"
    WEBHOOK_PORT: int = 8081
    # On start/stop, drop updates that queued while the bot was down (setWebhook/deleteWebhook).
    DROP_PENDING_UPDATES: bool = False
    # Liveness file the container health check reads (see app/health.py).
    HEARTBEAT_FILE: str = "/tmp/bot-heartbeat"

    @field_validator(
        "TELEGRAM_BOT_TOKEN", "BOT_API_SECRET", "TELEGRAM_WEBHOOK_PATH", "TELEGRAM_WEBHOOK_SECRET", "SENTRY_DSN",
        mode="before",
    )
    @classmethod
    def _blank_is_none(cls, value: object) -> object:
        return None if isinstance(value, str) and not value.strip() else value

    @field_validator("BOT_API_SECRET")
    @classmethod
    def _secret_length(cls, value: SecretStr | None) -> SecretStr | None:
        if value is not None and len(value.get_secret_value()) < MIN_SECRET_LENGTH:
            raise ValueError(f"BOT_API_SECRET must be at least {MIN_SECRET_LENGTH} characters")
        return value

    @model_validator(mode="after")
    def _webhook_settings(self) -> "Settings":
        if self.BOT_MODE != "webhook":
            return self
        if not self.TELEGRAM_WEBHOOK_BASE_URL.startswith("https://"):
            raise ValueError("BOT_MODE=webhook needs TELEGRAM_WEBHOOK_BASE_URL starting with https://")
        if self.TELEGRAM_WEBHOOK_SECRET is None or not WEBHOOK_SECRET_RE.fullmatch(self.TELEGRAM_WEBHOOK_SECRET.get_secret_value()):
            raise ValueError("TELEGRAM_WEBHOOK_SECRET must be 32-256 characters of A-Z a-z 0-9 _ -")
        if self.TELEGRAM_WEBHOOK_PATH is None or not WEBHOOK_PATH_RE.fullmatch(self.TELEGRAM_WEBHOOK_PATH.get_secret_value()):
            raise ValueError("TELEGRAM_WEBHOOK_PATH must be 16-128 characters of A-Z a-z 0-9 _ -")
        return self

    @property
    def webhook_route(self) -> str:
        """The local route, e.g. /telegram/webhook/abc... (same path Nginx forwards)."""
        assert self.TELEGRAM_WEBHOOK_PATH is not None
        return f"/telegram/webhook/{self.TELEGRAM_WEBHOOK_PATH.get_secret_value()}"

    @property
    def webhook_url(self) -> str:
        return self.TELEGRAM_WEBHOOK_BASE_URL.rstrip("/") + self.webhook_route


@lru_cache
def get_settings() -> Settings:
    return Settings()
