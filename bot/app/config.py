"""Bot settings, from environment variables only (the root .env when run locally)."""

from functools import lru_cache

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

MIN_SECRET_LENGTH = 32


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=("../.env", ".env"), env_file_encoding="utf-8", extra="ignore")

    TELEGRAM_BOT_TOKEN: SecretStr | None = None
    BOT_API_SECRET: SecretStr | None = None
    BACKEND_URL: str = "http://backend:8000"
    BACKEND_TIMEOUT_SECONDS: float = 20.0  # a watchlist with many symbols can take a while
    LOG_LEVEL: str = "INFO"

    @field_validator("TELEGRAM_BOT_TOKEN", "BOT_API_SECRET", mode="before")
    @classmethod
    def _blank_is_none(cls, value: object) -> object:
        return None if isinstance(value, str) and not value.strip() else value

    @field_validator("BOT_API_SECRET")
    @classmethod
    def _secret_length(cls, value: SecretStr | None) -> SecretStr | None:
        if value is not None and len(value.get_secret_value()) < MIN_SECRET_LENGTH:
            raise ValueError(f"BOT_API_SECRET must be at least {MIN_SECRET_LENGTH} characters")
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()
