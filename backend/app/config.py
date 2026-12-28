"""Runtime settings loaded from environment variables."""

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Local defaults are for Docker Compose and a developer machine.

    Every field can be overridden by an environment variable with the same name in
    upper case, for example VELOCITY_MAX_PAYMENTS=8.
    """

    model_config = SettingsConfigDict(extra="ignore")

    database_url: str = "postgresql+asyncpg://vigil:vigil@localhost:5432/vigil"
    redis_url: str = "redis://localhost:6379/0"
    # Keep ingest responsive when Redis is down: fail fast instead of hanging.
    redis_timeout_seconds: float = Field(default=1.0, gt=0)

    # Velocity: more than `velocity_max_payments` on one card inside the window.
    velocity_max_payments: int = Field(default=5, gt=0)
    velocity_window_seconds: int = Field(default=120, gt=0)

    # Impossible travel: both limits must be exceeded to trigger.
    geo_max_speed_kmh: float = Field(default=900.0, gt=0)
    geo_min_distance_km: float = Field(default=100.0, ge=0)

    # Amount outlier: amount > mean + sigma * std, after `amount_min_history` prior payments.
    amount_min_history: int = Field(default=10, gt=0)
    amount_sigma: float = Field(default=3.0, gt=0)
    # The std used for the z-score is never below this fraction of the mean, so an
    # account with identical past amounts does not trigger on a one-cent difference.
    amount_std_floor_ratio: float = Field(default=0.10, ge=0)

    # Redis state expires so it cannot grow forever. Velocity keys only need to outlive
    # their window, so they use a multiple of it.
    state_ttl_seconds: int = Field(default=7 * 24 * 3600, gt=0)
    velocity_ttl_multiplier: int = Field(default=2, ge=1)

    # Shared device: more than `shared_device_max_accounts` distinct accounts on one
    # device inside the rolling event-time window.
    shared_device_max_accounts: int = Field(default=3, gt=0)
    shared_device_window_seconds: int = Field(default=24 * 3600, gt=0)

    # Combined risk (noisy-or). Levels: low < 40, medium 40 to 69, high >= 70.
    risk_medium_threshold: int = Field(default=40, ge=0, le=100)
    risk_high_threshold: int = Field(default=70, ge=0, le=100)
    # ml_signal = scale * anomaly; scale 0.6 means ML alone never reaches high.
    risk_ml_signal_scale: float = Field(default=0.6, ge=0, le=1)
    anomaly_model_path: str = "models/isolation_forest.joblib"
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173,http://localhost:8080"
    db_pool_size: int = Field(default=20, ge=1)
    db_max_overflow: int = Field(default=20, ge=0)
    vigil_timing: bool = False

    def cors_origin_list(self) -> list[str]:
        return [item.strip() for item in self.cors_origins.split(",") if item.strip()]


def get_settings() -> Settings:
    return Settings()
