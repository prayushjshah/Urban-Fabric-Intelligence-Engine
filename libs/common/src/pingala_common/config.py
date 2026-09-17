"""Settings loader (T007).

Reads environment variables and an optional ``.env`` file (see ``.env.example`` at the repo root).
Every service calls :func:`get_settings`; tests build ``Settings(...)`` directly or call
:func:`reset_settings` after changing the environment.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

#: Modules that ship a mock and can be switched with ``PINGALA_MOCKS``.
MODULES: tuple[str, ...] = (
    "ingest",
    "fabric",
    "perception",
    "knowledge",
    "intent",
    "site",
    "generator",
)

Environment = Literal["dev", "test", "staging", "production"]

DEFAULT_DATABASE_URL = "sqlite+aiosqlite:///data/cache/pingala-dev.db"


class UnsafeConfiguration(RuntimeError):
    """Raised when a setting combination must never run (e.g. dev auth in production)."""


class Settings(BaseSettings):
    """All runtime configuration. Field names map to upper-case environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    pingala_env: Environment = "dev"
    #: ``all`` | ``none`` | comma list of module names (see :data:`MODULES`).
    pingala_mocks: str = "all"

    database_url: str = DEFAULT_DATABASE_URL

    storage_backend: Literal["local", "s3"] = "local"
    storage_root: Path = Path("data/cache/objects")
    s3_endpoint: str | None = None
    s3_bucket: str = "pingala"
    s3_access_key: str | None = None
    s3_secret_key: SecretStr | None = None

    temporal_address: str | None = None
    temporal_namespace: str = "default"
    redis_url: str | None = None

    oidc_issuer: str | None = None
    oidc_client_id: str | None = None
    oidc_client_secret: SecretStr | None = None
    oidc_audience: str | None = None
    oidc_jwks_url: str | None = None

    dev_auth: bool = False
    dev_auth_secret: SecretStr = SecretStr("pingala-dev-only-secret-change-me-0123456789")
    dev_token_ttl_s: int = 12 * 3600

    cors_origins: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["http://localhost:5173", "http://127.0.0.1:5173"]
    )

    #: Base URLs of real module services, used when the module is not mocked.
    ingest_url: str | None = None
    fabric_url: str | None = None
    perception_url: str | None = None
    knowledge_url: str | None = None
    intent_url: str | None = None
    site_url: str | None = None
    generator_url: str | None = None

    #: Self-hosted intent model (OpenAI-compatible server on this machine or a private network).
    #: Empty = rule-based brief reading only. No external AI APIs are ever used.
    local_llm_url: str | None = None
    local_llm_model: str = "gemma-4-12b-it-pingala"
    local_llm_timeout_s: float = 60.0

    #: Seconds each mock generation stage takes; 0 in tests.
    mock_stage_delay_s: float = 0.4

    otel_service_name: str = "pingala"
    otel_console_export: bool = False

    @field_validator("pingala_mocks", mode="before")
    @classmethod
    def _normalise_mocks(cls, value: object) -> str:
        text = str(value or "").strip().lower()
        if text in ("", "none", "false", "0"):
            return "none"
        if text in ("all", "true", "1"):
            return "all"
        names = [n.strip() for n in text.split(",") if n.strip()]
        unknown = sorted(set(names) - set(MODULES))
        if unknown:
            raise ValueError(
                f"PINGALA_MOCKS has unknown module(s) {', '.join(unknown)}; "
                f"use 'all', 'none' or a comma list of: {', '.join(MODULES)}"
            )
        return ",".join(n for n in MODULES if n in names)

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_origins(cls, value: object) -> object:
        if isinstance(value, str):
            return [o.strip() for o in value.split(",") if o.strip()]
        return value

    @property
    def mocked_modules(self) -> frozenset[str]:
        if self.pingala_mocks == "all":
            return frozenset(MODULES)
        if self.pingala_mocks == "none":
            return frozenset()
        return frozenset(self.pingala_mocks.split(","))

    def uses_mock(self, module: str) -> bool:
        if module not in MODULES:
            raise KeyError(f"Unknown module: {module}")
        return module in self.mocked_modules

    def module_url(self, module: str) -> str | None:
        url: str | None = getattr(self, f"{module}_url")
        return url

    @property
    def is_production(self) -> bool:
        return self.pingala_env == "production"

    @property
    def dev_auth_enabled(self) -> bool:
        """Dev tokens are honoured only outside production, whatever ``DEV_AUTH`` says."""
        return self.dev_auth and not self.is_production

    def assert_safe(self) -> None:
        """Refuse configurations that must never run. Call at service start-up."""
        if self.is_production and self.dev_auth:
            raise UnsafeConfiguration(
                "DEV_AUTH=true is not allowed when PINGALA_ENV=production. "
                "Remove DEV_AUTH and configure OIDC_ISSUER instead."
            )
        inprocess = [m for m in MODULES if self.module_url(m) == "inprocess"]
        if self.is_production and inprocess:
            raise UnsafeConfiguration(
                "In-process modules are for local preview only. Give each module a service URL: "
                + ", ".join(inprocess)
            )
        if self.is_production and self.mocked_modules:
            raise UnsafeConfiguration(
                "PINGALA_MOCKS must be 'none' when PINGALA_ENV=production. "
                f"Mocked modules: {', '.join(sorted(self.mocked_modules))}."
            )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


def reset_settings() -> None:
    """Forget the cached settings (tests, CLI option overrides)."""
    get_settings.cache_clear()
