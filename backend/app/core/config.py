"""Typed settings, read from IG_* environment variables or backend/.env."""

from functools import lru_cache
from pathlib import Path
from typing import Literal, Self

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]
REPO_DIR = BACKEND_DIR.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="IG_", env_file=BACKEND_DIR / ".env", extra="ignore"
    )

    environment: Literal["development", "test", "production"] = "development"
    # No default on purpose: a shared fallback secret would let anyone forge tokens.
    secret_key: SecretStr = Field(min_length=32)
    database_url: str = f"sqlite:///{(REPO_DIR / 'storage' / 'intelliguard.db').as_posix()}"
    storage_dir: Path = REPO_DIR / "storage"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"

    # Encrypts camera credentials. When unset, a key is derived from secret_key, and changing
    # secret_key then means entering the camera credentials again.
    credential_key: SecretStr | None = Field(None, min_length=32)

    max_active_cameras: int = Field(16, ge=1)
    max_video_mb: int = Field(2048, ge=1)
    health_retention_days: int = Field(7, ge=1)
    # Tracks show where people moved, so they are not kept longer than needed.
    track_retention_days: int = Field(7, ge=1)
    # Movement is added up over periods of this length. The totals are kept longer than the tracks.
    analytics_minutes: Literal[15, 30, 60] = 30
    analytics_retention_days: int = Field(90, ge=1)
    # With fewer tracks than this, a heatmap would show the ways of single people.
    analytics_min_tracks: int = Field(5, ge=1)
    # Pictures of people are removed much sooner than the text records about events.
    evidence_retention_days: int = Field(30, ge=1)
    event_retention_days: int = Field(180, ge=1)
    # Readings of the system and grouped errors.
    metrics_retention_days: int = Field(30, ge=1)
    # Lets Prometheus read /metrics. Without it, there is no such address.
    metrics_token: SecretStr | None = Field(None, min_length=16)
    models_dir: Path = REPO_DIR / "models"
    detection_device: Literal["auto", "cuda", "cpu"] = "auto"

    # Alerts by email are off until a server is set.
    smtp_host: str = ""
    smtp_port: int = Field(587, ge=1, le=65535)
    smtp_security: Literal["starttls", "tls", "none"] = "starttls"
    smtp_username: str = ""
    smtp_password: SecretStr | None = None
    smtp_from: str = "IntelliGuard X <intelliguard@localhost>"
    # Where people open the application, for links in emails.
    public_url: str = "http://localhost:3000"

    access_token_minutes: int = Field(15, ge=1, le=60)
    refresh_token_days: int = Field(7, ge=1, le=90)
    refresh_grace_seconds: int = Field(10, ge=0, le=60)
    password_link_hours: int = Field(24, ge=1, le=168)
    cookie_secure: bool = False

    max_failed_logins: int = Field(5, ge=3)
    lockout_minutes: int = Field(5, ge=1)
    auth_requests_per_minute: int = Field(30, ge=1)

    @model_validator(mode="after")
    def _production_is_safe(self) -> Self:
        if self.environment == "production" and not self.cookie_secure:
            raise ValueError("IG_COOKIE_SECURE must be true in production")
        return self

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
