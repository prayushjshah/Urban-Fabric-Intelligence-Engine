"""Test helpers shared by Data Hub tests and callers' tests (signed headers, recorded fixtures)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from pingala_common.config import Settings

from pingala_datahub.actor import Actor, sign_actor

REPO = Path(__file__).resolve().parents[4]
OVERPASS_FIXTURE = REPO / "services" / "ingest" / "tests" / "fixtures" / "overpass_grid.json"
OVERTURE_FIXTURE = REPO / "services" / "datahub" / "tests" / "fixtures" / "overture_buildings.json"
#: Bbox of the synthetic Overpass grid (Pune coordinates; the data is synthetic, not OSM data).
GRID_BBOX = (73.805361, 18.5187757, 73.8081839, 18.5215045)
ORG = "org-studio-a"


def overpass_payload() -> dict[str, Any]:
    data: dict[str, Any] = json.loads(OVERPASS_FIXTURE.read_text("utf-8"))
    return data


def overture_features() -> list[dict[str, Any]]:
    features: list[dict[str, Any]] = json.loads(OVERTURE_FIXTURE.read_text("utf-8"))["features"]
    return features


def service_headers(settings: Settings, org_id: str = ORG, service: str = "site") -> dict[str, str]:
    actor = Actor(kind="service", id=f"service:{service}", org_id=org_id, service=service)
    return sign_actor(actor, settings.service_secret())


def user_headers(
    settings: Settings,
    capabilities: tuple[str, ...] = (),
    org_id: str = ORG,
    user_id: str = "user-1",
) -> dict[str, str]:
    actor = Actor(kind="user", id=user_id, org_id=org_id, capabilities=frozenset(capabilities))
    return sign_actor(actor, settings.service_secret())
