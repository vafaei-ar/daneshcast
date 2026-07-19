"""Validated application configuration loaded from environment variables."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    telegram_bot_token: SecretStr
    allowed_telegram_user_ids: Annotated[frozenset[int], NoDecode]
    daneshcast_data_dir: Path = Path("data")
    notebooklm_profile: str | None = "default"
    daneshcast_retain_artifacts: bool = True

    @field_validator("allowed_telegram_user_ids", mode="before")
    @classmethod
    def parse_user_ids(cls, value: object) -> object:
        if isinstance(value, str):
            values = [item.strip() for item in value.split(",") if item.strip()]
            if not values:
                raise ValueError("at least one allowed Telegram user ID is required")
            try:
                return frozenset(int(item) for item in values)
            except ValueError as exc:
                raise ValueError("Telegram user IDs must be integers") from exc
        return value

    @field_validator("telegram_bot_token")
    @classmethod
    def token_must_not_be_empty(cls, value: SecretStr) -> SecretStr:
        if not value.get_secret_value().strip():
            raise ValueError("Telegram bot token must not be empty")
        return value

    @field_validator("daneshcast_data_dir")
    @classmethod
    def expand_data_dir(cls, value: Path) -> Path:
        return value.expanduser().resolve()
