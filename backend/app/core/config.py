"""Application configuration loaded from environment variables / .env file.

Secrets are never hardcoded: if SMS_SECRET_KEY is not provided, a random key is
generated once and persisted under the data directory (local installs only).
"""
from __future__ import annotations

import secrets
from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="SMS_", env_file=str(BACKEND_DIR / ".env"), extra="ignore"
    )

    app_name: str = "Sunlight School Management System"
    app_version: str = "0.7.4"
    environment: str = "development"  # development | production | test

    data_dir: Path = BACKEND_DIR / "data"
    # PostgreSQL is the production target, e.g.
    # postgresql+pg8000://sms_app:password@localhost:5432/sms  (empty -> SQLite in data_dir)
    database_url: str = ""

    secret_key: str = ""
    access_token_minutes: int = 15
    refresh_token_days: int = 14
    jwt_algorithm: str = "HS256"

    cors_origins: list[str] = Field(
        default_factory=lambda: ["http://localhost:5173", "http://127.0.0.1:5173"]
    )

    login_rate_limit: int = 10  # attempts per window per IP+username
    login_rate_window_seconds: int = 300
    max_failed_logins: int = 5
    lockout_minutes: int = 15

    # The installed program (launcher.py) always turns this on: every API call except the license
    # routes then needs a valid, unexpired license key (app/core/license.py).
    license_required: bool = False
    # Built web app to serve; defaults to <repo>/frontend/dist. The installer points it at its own copy.
    frontend_dir: Path | None = None

    max_upload_mb: int = 5
    default_currency: str = "PKR"

    @property
    def upload_dir(self) -> Path:
        return self.data_dir / "uploads"

    @property
    def resolved_database_url(self) -> str:
        if self.database_url:
            return self.database_url
        return f"sqlite:///{(self.data_dir / 'sms.db').as_posix()}"

    @property
    def resolved_secret_key(self) -> str:
        if self.secret_key:
            return self.secret_key
        key_file = self.data_dir / ".secret_key"
        if key_file.exists():
            return key_file.read_text(encoding="utf-8").strip()
        self.data_dir.mkdir(parents=True, exist_ok=True)
        key = secrets.token_urlsafe(64)
        key_file.write_text(key, encoding="utf-8")
        return key


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    s.data_dir.mkdir(parents=True, exist_ok=True)
    s.upload_dir.mkdir(parents=True, exist_ok=True)
    return s
