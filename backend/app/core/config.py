"""Application configuration.

Everything the system needs to run is env-driven and validated here, so that
moving from SQLite to PostgreSQL, or from Gemini to a paid provider, is a matter
of changing environment variables — never application code.
"""
from __future__ import annotations

from functools import lru_cache
from typing import List, Optional

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # ---- App ----
    app_name: str = "AI Marketing OS"
    environment: str = "development"
    debug: bool = True
    api_v1_prefix: str = "/api/v1"

    # ---- Database ----
    # Swapping to Postgres later is just: DATABASE_URL=postgresql+asyncpg://...
    database_url: str = "sqlite+aiosqlite:///./marketing_tool.db"
    # Dev convenience: create tables on startup. In prod use Alembic and set this False.
    db_auto_create: bool = True

    # ---- Security / Auth ----
    secret_key: str = "CHANGE_ME_IN_ENV_super_secret_key_for_jwt_signing"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 60
    refresh_token_expire_days: int = 30

    # ---- CORS ----
    cors_origins: List[str] = Field(default_factory=lambda: ["http://localhost:3000", "*"])

    # ---- Public exposure / abuse protection ----
    # When the app is shared over a tunnel the real visitor IP arrives in a proxy
    # header (Cloudflare's cf-connecting-ip / x-forwarded-for). Trust it so the
    # rate limiter buckets per visitor, not per proxy. Turn OFF only if the app is
    # reachable directly (no trusted proxy in front) to avoid header spoofing.
    trust_proxy_headers: bool = True
    # In-process per-IP rate limiting (no Redis). Fixed 60s windows. Generous on
    # normal traffic (the UI polls), strict on auth (brute force) and on the
    # expensive video/SEO jobs (they eat CPU/GPU).
    rate_limit_enabled: bool = True
    rate_limit_global_per_min: int = 300
    rate_limit_auth_per_min: int = 20
    rate_limit_expensive_per_min: int = 30

    # ---- AI Provider Gateway ----
    # Default to NVIDIA NIM (free, powerful open models — Llama 3.3 70B etc.) for
    # the heavy writing/video work, with Gemini as automatic fallback and Ollama
    # wired so the system can flip to fully-local anytime. Nothing is thrown away.
    default_llm_provider: str = "nvidia"  # "nvidia" | "gemini" | "ollama"
    llm_fallback_provider: Optional[str] = "gemini"

    # NVIDIA build.nvidia.com — OpenAI-compatible endpoint. Key looks like nvapi-...
    # Default = Nemotron Ultra (strong reasoning). For high-volume/fast writing you
    # can switch NVIDIA_MODEL to meta/llama-3.3-70b-instruct in .env anytime.
    nvidia_api_key: Optional[str] = None
    nvidia_model: str = "nvidia/nemotron-3-ultra-550b-a55b"
    nvidia_base_url: str = "https://integrate.api.nvidia.com/v1"

    gemini_api_key: Optional[str] = None
    gemini_model: str = "gemini-flash-latest"

    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "qwen2.5:7b"

    # ---- Stock media (Video Studio b-roll) ----
    # Free key from https://www.pexels.com/api/ — enables real footage/photos
    # behind the captions instead of a plain colour background.
    pexels_api_key: Optional[str] = None

    # ---- Storage ----
    storage_dir: str = "storage"

    # ---- Continuous SEO/GEO engine (autopilot) ----
    # The in-process scheduler runs due autopilots on this cadence. Set the flag
    # False to disable the recurring loop entirely (manual runs still work).
    seo_engine_scheduler: bool = True
    seo_engine_tick_seconds: int = 60

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")


@lru_cache
def get_settings() -> Settings:
    """Cached singleton — import this everywhere instead of reading env directly."""
    return Settings()


settings = get_settings()
