"""
Application configuration — loaded from environment variables via pydantic-settings.
Single source of truth for all settings. No hardcoded values anywhere else.
"""
from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
    )

    # ── App ──────────────────────────────────────────────────────────────────
    app_name: str = "FinScope"
    app_env: Literal["development", "production"] = "development"
    debug: bool = False

    # ── Security ─────────────────────────────────────────────────────────────
    secret_key: str = "change-me-in-production"
    algorithm: str = "HS256"
    access_token_expire_minutes: int = 60
    refresh_token_expire_days: int = 30

    # ── Database ──────────────────────────────────────────────────────────────
    database_url: str = "postgresql+asyncpg://finscope:finscope@localhost:5432/finscope"
    database_url_sync: str = "postgresql://finscope:finscope@localhost:5432/finscope"
    db_pool_size: int = 10
    db_max_overflow: int = 20

    # ── Redis ─────────────────────────────────────────────────────────────────
    redis_url: str = "redis://localhost:6379/0"
    celery_broker_url: str = "redis://localhost:6379/0"
    celery_result_backend: str = "redis://localhost:6379/1"

    # ── Cloud Credentials ────────────────────────────────────────────────────
    aws_access_key_id: str = ""
    aws_secret_access_key: str = ""
    aws_default_region: str = "eu-west-1"

    azure_tenant_id: str = ""
    azure_client_id: str = ""
    azure_client_secret: str = ""
    azure_subscription_id: str = ""

    gcp_project_id: str = ""
    gcp_service_account_json: str = ""

    # ── Mock Mode ─────────────────────────────────────────────────────────────
    use_mock_data: bool = True
    mock_data_months: int = 6

    # ── Alerts ───────────────────────────────────────────────────────────────
    alert_webhook_url: str = ""
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    alert_from_email: str = "alerts@finscope.io"

    # ── Analytics ────────────────────────────────────────────────────────────
    anomaly_zscore_threshold: float = 2.5     # std deviations to flag anomaly
    anomaly_rolling_window: int = 14          # days for rolling baseline
    forecast_horizon_days: int = 90

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"


@lru_cache
def get_settings() -> Settings:
    """Cached settings instance — import this everywhere."""
    return Settings()
