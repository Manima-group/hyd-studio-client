"""Runtime configuration. Every value comes from the environment; nothing here is a real secret."""

from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="HYD_", env_file=".env", extra="ignore")

    environment: Literal["development", "test", "staging", "production"] = "development"
    database_url: str = "postgresql+psycopg://hyd:hyd@localhost:5432/hyd"
    # Connections per API process. Requests beyond pool_size + max_overflow wait their turn (see core/limits.py).
    db_pool_size: int = Field(default=10, ge=1)
    db_max_overflow: int = Field(default=50, ge=0)
    redis_url: str = "redis://localhost:6379/0"
    # Pepper used to HMAC session tokens, client access tokens and codes. Must be set outside source.
    secret_key: str = Field(default="", min_length=0)

    # Cookies / HTTP
    cookie_secure: bool = True
    allowed_origins: list[str] = ["http://localhost:3000"]
    staff_session_minutes: int = 12 * 60
    staff_session_idle_minutes: int = 120
    client_session_minutes: int = 60 * 24

    # Client access
    client_code_length: int = 8
    client_max_failed_attempts: int = 5
    client_lockout_minutes: int = 15
    portal_base_url: str = "http://localhost:3000/p"

    # Storage
    storage_backend: Literal["s3", "local"] = "local"
    local_storage_dir: str = "./var/storage"
    s3_endpoint_url: str | None = None
    s3_bucket: str = "hyd-private"
    s3_region: str = "ap-south-1"
    s3_access_key: str | None = None
    s3_secret_key: str | None = None
    signed_url_seconds: int = 120
    # Separate bucket for database backups (`hyd backup-upload`). Uses the same access key.
    backup_bucket: str | None = None

    # Uploads
    upload_max_bytes: int = 15 * 1024 * 1024
    video_max_bytes: int = 60 * 1024 * 1024
    image_max_pixels: int = 40_000_000
    pdf_max_pages: int = 30
    clamav_host: str | None = None
    clamav_port: int = 3310

    # Jobs: when true, background jobs run inline (tests / single-process dev).
    jobs_inline: bool = False
    job_timeout_seconds: int = 120

    # Bill extraction: "off" = PDF text + manual entry only (strict no-ML default);
    # "legacy" = Tesseract legacy engine (--oem 0); "lstm" = local pretrained Tesseract LSTM
    # (enable only after the owner confirms it fits the no-AI policy).
    ocr_mode: Literal["off", "legacy", "lstm"] = "off"
    tesseract_cmd: str = "tesseract"

    timezone: str = "Asia/Kolkata"

    # Finding problems (docs/runbooks/debugging.md). "auto" writes JSON lines in staging and production.
    log_format: Literal["auto", "json", "text"] = "auto"
    slow_request_ms: int = 1000
    release: str = ""  # shown next to each error, so that a trace can be read against the right version of the code

    def require_secret(self) -> str:
        if len(self.secret_key) < 32:
            raise RuntimeError("HYD_SECRET_KEY must be set to at least 32 random characters")
        return self.secret_key


@lru_cache
def get_settings() -> Settings:
    return Settings()
