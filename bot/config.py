"""Configuração lida do `.env` (pydantic-settings)."""

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_ignore_empty=True,  # variável vazia vale como "não definida"
        extra="ignore",  # linhas antigas do `.env` (ex.: `DEV_GUILD_ID`) são ignoradas
    )

    discord_token: SecretStr
    database_path: str = "data/rpg.sqlite3"
