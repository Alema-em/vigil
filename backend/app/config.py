"""Runtime settings loaded from environment variables."""

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Local defaults are for Docker Compose and a developer machine."""

    model_config = SettingsConfigDict(extra="ignore")

    database_url: str = "postgresql+asyncpg://vigil:vigil@localhost:5432/vigil"
    redis_url: str = "redis://localhost:6379/0"


def get_settings() -> Settings:
    return Settings()
