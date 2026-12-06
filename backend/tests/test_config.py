"""Settings come from the environment, with local defaults."""

import pytest

from app.config import Settings


def test_defaults_when_env_is_unset(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("REDIS_URL", raising=False)
    settings = Settings()
    assert settings.database_url == "postgresql+asyncpg://vigil:vigil@localhost:5432/vigil"
    assert settings.redis_url == "redis://localhost:6379/0"


def test_environment_overrides_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "sqlite+aiosqlite:///:memory:")
    monkeypatch.setenv("REDIS_URL", "redis://cache:6379/2")
    settings = Settings()
    assert settings.database_url == "sqlite+aiosqlite:///:memory:"
    assert settings.redis_url == "redis://cache:6379/2"
