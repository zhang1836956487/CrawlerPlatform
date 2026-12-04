"""Application configuration via Pydantic Settings."""

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Typed runtime settings loaded from environment variables or .env."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: str = Field(default="development")
    log_level: str = Field(default="INFO")
    log_format: str = Field(default="json")

    database_url: str = Field(
        default="postgresql+psycopg://crawler:change_me_in_production@localhost:5432/crawler_platform"
    )
    redis_url: str = Field(default="redis://localhost:6379/0")

    crawler_user_agent: str = Field(
        default=(
            "CrawlerPlatformBot/2.0 "
            "(+https://github.com/zhang1836956487/CrawlerPlatform; polite research crawler)"
        )
    )
    crawler_download_delay: float = Field(default=2.0, ge=0.5)
    crawler_concurrent_requests_per_domain: int = Field(default=2, ge=1, le=8)
    crawler_max_retries: int = Field(default=3, ge=0, le=10)
    worker_id: str = Field(default="worker-local")

    api_host: str = Field(default="0.0.0.0")
    api_port: int = Field(default=8000, ge=1, le=65535)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached settings singleton."""
    return Settings()
