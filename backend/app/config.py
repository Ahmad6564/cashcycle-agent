"""Application settings (pydantic-settings).

All configuration comes from the environment; see `.env.example` at the repo
root. Secrets are never committed (hard rule: §15 of the blueprint).
"""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # --- App -------------------------------------------------------------
    app_name: str = "CashCycle Agent"
    app_env: Literal["dev", "test", "prod"] = "dev"
    debug: bool = True
    api_prefix: str = "/api"
    cors_origins: str = "http://localhost:3000"

    # --- Datastores ------------------------------------------------------
    database_url: str = (
        "postgresql+psycopg://cashcycle:cashcycle@localhost:5432/cashcycle"
    )
    redis_url: str = "redis://localhost:6379/0"

    # --- LLM -------------------------------------------------------------
    llm_provider: Literal["anthropic", "none"] = "anthropic"
    anthropic_api_key: str = ""
    llm_model: str = "claude-sonnet-4-5"
    llm_temperature_draft: float = 0.4
    llm_temperature_extract: float = 0.0
    llm_max_tokens_message: int = 800
    llm_max_tokens_brief: int = 2000

    # --- Email (Mailpit in dev) -----------------------------------------
    smtp_host: str = "mailpit"
    smtp_port: int = 1025
    smtp_from: str = "accounts@alnoor-interiors.example"
    mailpit_ui_url: str = "http://localhost:8025"

    # --- Auth ------------------------------------------------------------
    jwt_secret: str = "dev-only-change-me"
    jwt_algorithm: str = "HS256"
    jwt_expiry_minutes: int = 720

    # --- Behaviour flags -------------------------------------------------
    schematron_fallback: bool = False
    seed_random_seed: int = 42
    data_dir: str = "/data"
    default_timezone: str = "Asia/Dubai"
    default_currency: str = "AED"

    # --- Observability ---------------------------------------------------
    log_level: str = Field(default="INFO")

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    """Cached settings accessor (import this, not the class)."""
    return Settings()
