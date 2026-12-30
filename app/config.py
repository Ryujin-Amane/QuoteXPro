from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    """Runtime settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    bot_token: str = Field(default="", description="Telegram BotFather token")
    database_url: str = Field(
        default="sqlite+aiosqlite:///./quotexpro_dev.db",
        description="SQLAlchemy async database URL (Neon Postgres in prod)",
    )
    render_external_url: str = Field(
        default="",
        description="Public Render URL used for in-process self-ping keepalive",
    )
    port: int = Field(default=10000, ge=1, le=65535)

    chat_cache_ttl_days: int = Field(default=7, ge=1, le=365)
    max_quote_chars: int = Field(default=3000, ge=200, le=10000)
    render_concurrency: int = Field(default=1, ge=1, le=8)
    reply_mode: Literal["parent", "command"] = Field(default="parent")

    default_font: str = Field(default="Roboto")
    default_theme: str = Field(default="telegram")
    default_output_mode: Literal["sticker", "photo", "both"] = Field(default="sticker")

    rate_limit_per_min: int = Field(default=10, ge=1, le=120)
    user_cooldown_sec: int = Field(default=5, ge=0, le=300)

    self_ping_interval_sec: int = Field(default=600, ge=60, le=840)
    prune_interval_sec: int = Field(default=3600, ge=300, le=86400)
    cache_flush_interval_sec: float = Field(default=1.0, ge=0.2, le=10.0)
    cache_flush_batch_size: int = Field(default=100, ge=1, le=500)

    # Keep Neon pool tiny & idle-friendly so compute can suspend after 5 min idle
    db_pool_size: int = Field(default=1, ge=1, le=10)
    db_max_overflow: int = Field(default=2, ge=0, le=10)
    db_pool_recycle_sec: int = Field(default=240, ge=30, le=1800)

    assets_dir: Path = Field(default=BASE_DIR / "assets")
    developer_user_id: int = Field(default=8679906883)
    log_level: str = Field(default="INFO")
    version: str = Field(default="0.1.0")

    @property
    def normalized_database_url(self) -> str:
        """Ensure postgres:// or postgresql:// URLs use asyncpg driver and asyncpg SSL params."""
        url = self.database_url.strip()
        if url.startswith("postgres://"):
            url = "postgresql+asyncpg://" + url[len("postgres://") :]
        elif url.startswith("postgresql://") and "+asyncpg" not in url:
            url = "postgresql+asyncpg://" + url[len("postgresql://") :]
        # Neon copy-paste URLs often include ?sslmode=require (libpq) or &channel_binding=require,
        # which asyncpg rejects as unknown kwargs. Convert sslmode=require -> ssl=require.
        if "+asyncpg" in url:
            url = url.replace("sslmode=require", "ssl=require")
            url = url.replace("sslmode=verify-full", "ssl=verify-full")
            url = url.replace("&channel_binding=require", "").replace("?channel_binding=require&", "?")
            url = url.removesuffix("?channel_binding=require")
        return url


def get_settings() -> Settings:
    """Create a Settings instance from the current environment."""
    return Settings()
