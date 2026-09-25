"""Settings loader (T007).

Reads environment variables and an optional ``.env`` file (see ``.env.example`` at the repo root).
Every service calls :func:`get_settings`; tests build ``Settings(...)`` directly or call
:func:`reset_settings` after changing the environment.
"""

from __future__ import annotations

import re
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
    "datahub",
)

Environment = Literal["dev", "test", "staging", "production"]

DEFAULT_DATABASE_URL = "sqlite+aiosqlite:///data/cache/pingala-dev.db"


def default_data_root() -> Path:
    """Data Hub storage root: the large ``D:`` volume on the dev workstation when present."""
    d_drive = Path("D:/")
    return Path("D:/pingala-data") if d_drive.is_dir() else Path("data")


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
    #: Data Hub (feature 002): on-demand/background city data, validation, versioned library.
    #: ``inprocess`` runs it inside the calling process (preview); unset = not used.
    datahub_url: str | None = None

    #: Self-hosted intent model (OpenAI-compatible server on this machine or a private network).
    #: Empty = rule-based brief reading only. No external AI APIs are ever used.
    local_llm_url: str | None = None
    local_llm_model: str = "gemma-4-12b-it-pingala"
    local_llm_timeout_s: float = 60.0

    #: Public-data acquisition (M1). The User-Agent identifies the application to data providers;
    #: it must never contain a personal e-mail address (use a project URL instead).
    ingest_user_agent: str = "Pingala-dev/0.1 (+local development)"
    #: Overpass endpoint. Public instances are for small development tiles only; production should
    #: point at a self-hosted Overpass or use planet extracts (docs/data-sources.md).
    overpass_url: str = "https://overpass-api.de/api/interpreter"
    overpass_timeout_s: float = 90.0
    #: Minimum pause between two Overpass requests (requests are never made concurrently).
    overpass_min_interval_s: float = 2.0
    overpass_max_retries: int = 4
    #: Place search for the map site picker (``GET /v1/geocode``): a Nominatim-compatible
    #: ``/search`` endpoint. The public OSMF instance allows at most 1 request/s, needs an
    #: identifying User-Agent (``ingest_user_agent``) and caching, and forbids autocomplete
    #: (https://operations.osmfoundation.org/policies/nominatim/). Point it at a self-hosted
    #: Nominatim for production volumes; empty = place search off.
    geocoder_url: str = "https://nominatim.openstreetmap.org"
    #: Minimum pause between two upstream searches (never below 1 s for the public instance).
    geocoder_min_interval_s: float = Field(default=1.0, ge=0)
    geocoder_timeout_s: float = 10.0
    #: How long a search answer is reused (seconds) and how many answers are kept.
    geocoder_cache_ttl_s: float = 7 * 24 * 3600
    geocoder_cache_size: int = 1000
    #: Largest area of a single Overpass request; bigger tiles are split.
    ingest_max_request_km2: float = 1.0
    #: Largest tile one ``pingala ingest`` run accepts (keeps runs polite and small).
    ingest_max_tile_km2: float = 4.0
    #: Raw downloads (gitignored), analysed library (gitignored) and generated reports.
    raw_data_root: Path = Path("data/raw")
    library_dir: Path = Path("data/cache/library")
    #: Curated seed precedent library the knowledge service merges under ``library_dir``; empty =
    #: the bundled ``services/knowledge/seed/library.json`` (tests point it at a fixture).
    knowledge_seed_library: Path | None = None
    reports_dir: Path = Path("data/reports")

    #: Data Hub (feature 002). Raw datasets, library snapshots and the dev SQLite database live
    #: under ``data_root`` (``D:/pingala-data`` when that drive exists, else ``data/``).
    data_root: Path = Field(default_factory=default_data_root)
    #: Data Hub database; empty = SQLite at ``<data_root>/datahub.db``. Postgres in production.
    datahub_database_url: str | None = None
    #: Shared secret for signed actor headers between services and the Data Hub. Empty = derive
    #: from ``dev_auth_secret`` (development only).
    datahub_service_secret: SecretStr | None = None
    #: Salt of the hashed org / project / user / text references in the edit-feedback pool (never
    #: raw ids). Empty = derive from ``dev_auth_secret`` (development only; set it in production).
    edit_pool_salt: SecretStr | None = None
    #: Surrounding band collected around a site for on-demand requests (metres).
    context_band_m: float = Field(default=300.0, ge=0, le=1000)
    #: Distinct validator approvals needed before an area merges (org default; allowed 2..5).
    required_reviews: int = Field(default=2, ge=2, le=5)
    #: Run the background collection lane inside the Data Hub process (always-on queue, T051).
    #: Off by default in development; ``pingala data run --lane background`` runs it on demand.
    datahub_background_worker: bool = False
    #: Organisation that owns background queue areas added from the command line / priority file
    #: (its validators review them). Use the gateway organisation id of your validation team.
    datahub_background_org: str = "pingala-internal"
    #: After a merge or rollback, rebuild the precedent samples of the affected background areas
    #: in ``library_dir`` (validated data only; ``pingala library build`` does the same on demand).
    datahub_precedent_refresh: bool = True
    #: Mapillary developer token (heavy stage; derived measurements only). Empty = stage skipped.
    mapillary_token: SecretStr | None = None
    #: Overture Maps release read by the buildings stage (pinned; see docs/data-sources.md).
    overture_release: str = "2026-08-19.0"
    #: Per-source politeness (requests per minute) used by the Data Hub queue.
    rate_osm_per_min: float = 20.0
    rate_overture_per_min: float = 30.0
    rate_mapillary_per_min: float = 50.0
    rate_stac_per_min: float = 30.0
    rate_default_per_min: float = 10.0

    #: Internal R&D working mode (owner direction 2026-09-21): the R&D pipeline and its library /
    #: dataset builders use provisional Data Hub data as if validated. Review and audit records are
    #: never changed, and the product UI keeps its truthful status labels.
    pingala_rnd_treat_provisional_as_validated: bool = False
    #: R&D working directory (scenarios, checkpoints, models, design memory); empty =
    #: ``<data_root>/rnd``.
    pingala_rnd_root: Path | None = None
    #: Urban block typology dataset (libs/typology); empty = ``<data_root>/typology``.
    pingala_typology_dir: Path | None = None
    #: After a Data Hub merge (and, in the R&D working mode, after an area is collected), rebuild
    #: the typology dataset of the affected background areas (``pingala typology build`` on demand).
    datahub_typology_refresh: bool = True
    #: Design memory priors for the options study (``on`` | ``off``): the generator seeds part of
    #: its first population with parameters of the best past designs for a similar brief + site.
    pingala_design_memory: Literal["on", "off"] = "off"
    #: Design memory directory; empty = ``<rnd root>/memory``.
    pingala_design_memory_dir: Path | None = None

    #: Where a kernel run happens. ``subprocess``: in a long-lived child process, so a native
    #: crash (an access violation in GEOS) cannot take the API down with it; ``inprocess``: in a
    #: worker thread of the API process.
    generation_isolation: Literal["subprocess", "inprocess"] = "subprocess"
    #: How many isolated kernel workers may run at once.
    generation_workers: int = Field(default=2, ge=1, le=16)
    #: Seconds a kernel run may go without progress before it is stopped rather than left hanging.
    generation_timeout_s: float = Field(default=600.0, gt=0)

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

    @field_validator("pingala_design_memory", mode="before")
    @classmethod
    def _on_off(cls, value: object) -> str:
        text = str(value or "").strip().lower()
        return "on" if text in ("on", "true", "1", "yes") else "off"

    @field_validator("ingest_user_agent")
    @classmethod
    def _no_email_in_user_agent(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("INGEST_USER_AGENT must not be empty")
        if re.search(r"[\w.+-]+@[\w-]+\.[\w.-]+", value):
            raise ValueError(
                "INGEST_USER_AGENT must not contain an e-mail address; identify the application "
                "with a name and project URL instead"
            )
        return value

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

    @property
    def datahub_db_url(self) -> str:
        """Synchronous SQLAlchemy URL of the Data Hub database."""
        if self.datahub_database_url:
            return self.datahub_database_url
        return f"sqlite:///{(self.data_root / 'datahub.db').as_posix()}"

    @property
    def rnd_root(self) -> Path:
        """R&D working directory (``PINGALA_RND_ROOT``, else ``<data_root>/rnd``)."""
        return self.pingala_rnd_root or self.data_root / "rnd"

    @property
    def design_memory_dir(self) -> Path:
        """Design memory (``PINGALA_DESIGN_MEMORY_DIR``, else ``<rnd root>/memory``)."""
        return self.pingala_design_memory_dir or self.rnd_root / "memory"

    def service_secret(self) -> str:
        secret = self.datahub_service_secret
        if secret is not None and secret.get_secret_value():
            return secret.get_secret_value()
        return "datahub:" + self.dev_auth_secret.get_secret_value()

    def pool_salt(self) -> str:
        """Salt of the edit-feedback pool's hashed references."""
        salt = self.edit_pool_salt
        if salt is not None and salt.get_secret_value():
            return salt.get_secret_value()
        return "edit-pool:" + self.dev_auth_secret.get_secret_value()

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
