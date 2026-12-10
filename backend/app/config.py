import secrets
from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Centralized, environment-overridable application configuration."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "Last-Mile Pharmacy Operations Decision-Support MVP"
    app_version: str = "1.0.0"
    app_env: str = Field(default="development")
    log_level: str = Field(default="INFO")

    database_url: str = Field(default="sqlite:///./tcu_mvp.db")
    cors_origins: str = Field(default="http://localhost:5173,http://127.0.0.1:5173")
    render_external_url: str | None = Field(default=None)

    # Demo / MVP authentication settings
    jwt_secret_key: str = Field(default_factory=lambda: secrets.token_urlsafe(32))
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 60
    allow_demo_headers: bool = True

    # Engine & policy thresholds (replacing magic numbers)
    rule_version: str = "rules-v1.0"
    forecast_version: str = "forecast-v1.0"
    default_horizon_days: int = 14
    default_lead_time_days: int = 7
    default_review_period_days: int = 7
    default_min_shelf_life_days: int = 14
    snapshot_freshness_hours: int = 24
    conservative_consumption_factor: float = 0.8
    missing_report_low_conf_threshold: float = 0.25
    min_history_days_for_gbm: int = 7
    min_pooled_train_rows: int = 30

    # Security & upload guardrails
    max_csv_bytes: int = 5 * 1024 * 1024
    max_csv_rows: int = 10_000
    rate_limit_per_minute: int = 120


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached singleton settings instance."""
    return Settings()
