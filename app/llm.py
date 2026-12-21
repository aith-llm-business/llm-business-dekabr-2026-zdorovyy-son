"""Настройки и клиент OpenAI-совместимого шлюза Disputa."""

from openai import OpenAI
from pydantic import AnyHttpUrl, Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class LLMSettings(BaseSettings):
    """Загружает параметры подключения из окружения и локального .env."""

    model_config = SettingsConfigDict(
        env_prefix="OPENAI_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        hide_input_in_errors=True,
    )

    base_url: AnyHttpUrl = Field()
    api_key: SecretStr = Field(min_length=1)
    model: str = Field(min_length=1, pattern=r"\S")


def create_client(settings: LLMSettings) -> OpenAI:
    """Создаёт SDK-клиент для настроенного шлюза."""
    return OpenAI(
        base_url=str(settings.base_url),
        api_key=settings.api_key.get_secret_value(),
    )
