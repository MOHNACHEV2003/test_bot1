from __future__ import annotations

from functools import lru_cache

from beartype import beartype
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Настройки приложения, читаются из файла .env."""

    bot_token: str = Field(..., alias="BOT_TOKEN", min_length=1)
    proxy_url: str | None = Field(
        default=None,
        alias="PROXY_URL",
        description="HTTP/SOCKS прокси для запросов к Telegram API, например http://127.0.0.1:10801",
    )
    database_url: str = Field(
        default="sqlite+aiosqlite:///./data/bot.db",
        alias="DATABASE_URL",
        min_length=1,
        description="URL БД (SQLite сейчас; позже можно заменить на PostgreSQL)",
    )

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


@lru_cache
@beartype
def get_settings() -> Settings:
    """Вернуть закэшированный экземпляр настроек."""
    return Settings()  # type: ignore[call-arg]  # значения приходят из .env
