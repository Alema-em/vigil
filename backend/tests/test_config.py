"""Settings come from the environment, with local defaults."""

import pytest
from pydantic import ValidationError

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


def test_rule_thresholds_default_to_the_plan(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("VELOCITY_MAX_PAYMENTS", "VELOCITY_WINDOW_SECONDS", "GEO_MAX_SPEED_KMH"):
        monkeypatch.delenv(name, raising=False)
    settings = Settings()
    assert settings.velocity_max_payments == 5
    assert settings.velocity_window_seconds == 120
    assert settings.geo_max_speed_kmh == 900
    assert settings.geo_min_distance_km == 100
    assert settings.amount_min_history == 10
    assert settings.amount_sigma == 3
    assert settings.shared_device_max_accounts == 3
    assert settings.shared_device_window_seconds == 24 * 3600


def test_rule_thresholds_are_overridable_by_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("VELOCITY_MAX_PAYMENTS", "8")
    monkeypatch.setenv("VELOCITY_WINDOW_SECONDS", "60")
    monkeypatch.setenv("GEO_MAX_SPEED_KMH", "700.5")
    monkeypatch.setenv("AMOUNT_SIGMA", "4")
    monkeypatch.setenv("SHARED_DEVICE_MAX_ACCOUNTS", "4")
    monkeypatch.setenv("SHARED_DEVICE_WINDOW_SECONDS", "3600")
    settings = Settings()
    assert settings.velocity_max_payments == 8
    assert settings.velocity_window_seconds == 60
    assert settings.geo_max_speed_kmh == 700.5
    assert settings.amount_sigma == 4
    assert settings.shared_device_max_accounts == 4
    assert settings.shared_device_window_seconds == 3600


def test_db_pool_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DB_POOL_SIZE", raising=False)
    monkeypatch.delenv("DB_MAX_OVERFLOW", raising=False)
    settings = Settings()
    assert settings.db_pool_size == 20
    assert settings.db_max_overflow == 20


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("VELOCITY_MAX_PAYMENTS", "0"),
        ("VELOCITY_WINDOW_SECONDS", "-1"),
        ("GEO_MAX_SPEED_KMH", "0"),
        ("AMOUNT_SIGMA", "0"),
        ("AMOUNT_MIN_HISTORY", "0"),
        ("STATE_TTL_SECONDS", "0"),
        ("SHARED_DEVICE_MAX_ACCOUNTS", "0"),
        ("SHARED_DEVICE_WINDOW_SECONDS", "0"),
    ],
)
def test_invalid_thresholds_are_rejected(
    monkeypatch: pytest.MonkeyPatch, name: str, value: str
) -> None:
    monkeypatch.setenv(name, value)
    with pytest.raises(ValidationError):
        Settings()
