"""Настройки из переменных окружения / .env. Секреты хранятся как SecretStr и не попадают в логи."""

from __future__ import annotations

from functools import cached_property
from typing import Literal

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_MODELS = {"anthropic": "claude-sonnet-5-5", "openai": "gpt-4o-mini"}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    bot_token: SecretStr
    admin_ids_raw: str = Field(default="", alias="ADMIN_IDS")

    llm_provider: Literal["none", "anthropic", "openai"] = "none"
    llm_model: str = ""
    anthropic_api_key: SecretStr | None = None
    openai_api_key: SecretStr | None = None
    openai_base_url: str | None = None

    rate_limit_per_minute: int = Field(default=20, ge=1, le=120)
    max_message_length: int = Field(default=1000, ge=50, le=4000)
    llm_daily_token_budget: int = Field(default=300_000, ge=1000)
    llm_history_messages: int = Field(default=12, ge=2, le=50)

    database_url: str = "sqlite+aiosqlite:///data/bot.db"
    business_file: str = "business.yaml"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"

    @model_validator(mode="after")
    def _check(self) -> Settings:
        if ":" not in self.bot_token.get_secret_value():
            raise ValueError("BOT_TOKEN выглядит некорректно (ожидается формат 123456:ABC...)")
        _ = self.admin_ids  # валидируем формат сразу при старте
        if self.llm_provider == "anthropic" and not _filled(self.anthropic_api_key):
            raise ValueError("LLM_PROVIDER=anthropic, но ANTHROPIC_API_KEY не задан")
        if self.llm_provider == "openai" and not _filled(self.openai_api_key):
            raise ValueError("LLM_PROVIDER=openai, но OPENAI_API_KEY не задан")
        if self.openai_base_url == "":
            self.openai_base_url = None
        return self

    @cached_property
    def admin_ids(self) -> frozenset[int]:
        try:
            return frozenset(int(x) for x in self.admin_ids_raw.replace(" ", "").split(",") if x)
        except ValueError as e:
            raise ValueError("ADMIN_IDS должен быть списком чисел через запятую") from e

    @property
    def model_name(self) -> str:
        return self.llm_model or DEFAULT_MODELS.get(self.llm_provider, "")


def _filled(secret: SecretStr | None) -> bool:
    return secret is not None and bool(secret.get_secret_value().strip())
