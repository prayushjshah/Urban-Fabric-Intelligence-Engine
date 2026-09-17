"""Site-processor settings (environment variables, optional ``.env``)."""

from __future__ import annotations

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class SiteSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", case_sensitive=False)

    #: Path to the ODA File Converter executable (commercial ODA membership, research R8).
    oda_converter_path: Path | None = None
    oda_timeout_s: float = 120.0
    #: Largest boundary file accepted, in bytes.
    max_upload_bytes: int = 20 * 1024 * 1024


def get_site_settings() -> SiteSettings:
    return SiteSettings()
