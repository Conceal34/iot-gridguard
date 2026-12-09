"""Environment-driven application configuration."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_LOCAL_DB = f"sqlite:///{(REPO_ROOT / 'backend' / 'gridguard_dev.db').as_posix()}"


class Settings(BaseSettings):
    """Application settings loaded from environment variables or `.env`."""

    model_config = SettingsConfigDict(
        env_file=str(REPO_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "GridGuard API"
    app_version: str = "1.0.0"
    api_v1_prefix: str = "/api/v1"
    environment: str = "development"

    database_url: str = DEFAULT_LOCAL_DB
    gridguard_api_key: str = ""
    require_api_key: bool = False
    require_api_key_for_reads: bool = False

    cors_origins: str = "*"
    rate_limit_per_minute: int = 120
    device_offline_threshold_seconds: int = 45

    if_model_path: str = str(REPO_ROOT / "ml" / "models" / "artifacts" / "isolation_forest_latest.joblib")
    rf_model_path: str = str(REPO_ROOT / "ml" / "models" / "artifacts" / "random_forest_latest.joblib")
    log_level: str = "INFO"

    @property
    def cors_origins_list(self) -> list[str]:
        raw = self.cors_origins.strip()
        if raw == "*":
            return ["*"]
        return [item.strip() for item in raw.split(",") if item.strip()]


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()
