from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application configuration loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    app_name: str = Field(default="Persona Service")
    environment: Literal["development", "staging", "production"] = "development"
    debug: bool = False

    host: str = "0.0.0.0"
    port: int = 8001
    cors_origins: list[str] = Field(default=["http://localhost:3000"])

    database_url: str = ""
    redis_url: str = ""

    # --- Auth ---
    # When False: MVP mode — callers authenticate with X-Service-Token header
    #             and identity is supplied via X-User-Id / X-User-Roles headers.
    # When True:  Full JWT mode — Authorization: Bearer <token> verified against
    #             Identity's JWKS with Redis-backed fast revocation.
    platform_auth_enabled: bool = False
    service_api_key: str = "change-me-in-production"

    jwks_url: str = ""
    jwt_issuer: str = ""
    jwt_audience: str = "persona-service"

    # --- Cache ---
    # TTL for persona read cache entries in Redis (seconds).
    # Stale-for-a-minute display names are an acceptable trade-off for read performance.
    persona_cache_ttl: int = Field(default=60, ge=5, le=3600)

    # --- Webhooks ---
    # HMAC-SHA256 secret used by Identity to sign /webhooks/identity requests.
    # Set webhook_secret_previous during rotation so both old and new keys are accepted.
    webhook_secret: str = ""
    webhook_secret_previous: str = ""

    # --- Limits ---
    batch_max_ids: int = Field(default=100, ge=1, le=500)

    @model_validator(mode="after")
    def _validate(self) -> Settings:
        if self.environment == "production" and "*" in self.cors_origins:
            raise ValueError(
                "CORS_ORIGINS cannot be '*' in production. "
                "Set it to your actual frontend domain, e.g. https://yourapp.com"
            )
        if self.platform_auth_enabled and not self.jwks_url:
            raise ValueError(
                "JWKS_URL must be set when PLATFORM_AUTH_ENABLED=true. "
                "Point it at your Identity provider's JWKS endpoint."
            )
        return self


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return a cached application settings singleton."""
    return Settings()


settings = get_settings()
