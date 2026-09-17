"""Which stages a collection runs, in which order, with which plain labels (FR-012).

Fast layers come first so a designer sees streets, buildings and land use within about two
minutes. Heavy stages (feature 002 US5) register themselves in :data:`HEAVY_PLAN` /
``StageSet.add`` without changing the queue.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from pingala_common.config import Settings

from pingala_datahub.stages.base import Stage


@dataclass(frozen=True)
class PlannedStage:
    layer: str
    source_id: str
    label: str  # "Getting streets"
    ready_label: str  # "Streets ready"
    source_name: str  # plain source name for messages

    def to_entry(self) -> dict[str, Any]:
        return {
            "layer": self.layer,
            "source_id": self.source_id,
            "label": self.label,
            "status": "queued",
            "started_at": None,
            "finished_at": None,
            "message": "",
            "cells_done": [],
            "cells_failed": [],
            "source_version": None,
            "idempotency_key": None,
            "new_datasets": 0,
        }


OSM = "OpenStreetMap"
FAST_PLAN: tuple[PlannedStage, ...] = (
    PlannedStage("streets", "osm_overpass", "Getting streets", "Streets ready", OSM),
    PlannedStage("buildings", "osm_overpass", "Getting buildings", "Buildings ready", OSM),
    PlannedStage("land_use", "osm_overpass", "Getting land use", "Land use ready", OSM),
    PlannedStage(
        "open_space", "osm_overpass", "Getting parks and open space", "Open space ready", OSM
    ),
    PlannedStage("trees", "osm_overpass", "Getting trees", "Trees ready", OSM),
    PlannedStage("pois", "osm_overpass", "Getting places", "Places ready", OSM),
    PlannedStage("transit", "osm_overpass", "Getting transit stops", "Transit stops ready", OSM),
    # Overture is read in parallel from the start; its stage runs last so OSM layers land first.
    PlannedStage(
        "buildings",
        "overture_buildings",
        "Getting more buildings",
        "More buildings ready",
        "Overture Maps",
    ),
)
#: Layers the designer needs before designing (SC-001).
CORE_LAYERS: tuple[str, ...] = ("streets", "buildings", "land_use")
FAST_LAYERS: tuple[str, ...] = tuple(dict.fromkeys(p.layer for p in FAST_PLAN))
#: Heavy stages are appended by the US5 stream; empty until then.
HEAVY_PLAN: tuple[PlannedStage, ...] = ()

LAYER_NAMES = {
    "streets": "Streets",
    "buildings": "Buildings",
    "land_use": "Land use",
    "open_space": "Parks and open space",
    "trees": "Trees",
    "pois": "Places",
    "transit": "Transit stops",
    "heights": "Building heights",
    "terrain": "Terrain",
    "greenery": "Greenery",
    "climate": "Climate",
    "population": "Population",
    "imagery_measurements": "Street measurements",
    "land_rates": "Land rates",
    "plan_zones": "Plan zones",
}


def planned(layer: str, source_id: str) -> PlannedStage | None:
    return next(
        (p for p in (*FAST_PLAN, *HEAVY_PLAN) if p.layer == layer and p.source_id == source_id),
        None,
    )


class StageSet:
    """Stage instances available on this server, keyed by (layer, source_id)."""

    def __init__(self, stages: Iterable[Stage] = ()) -> None:
        self._stages: dict[tuple[str, str], Stage] = {}
        for stage in stages:
            self.add(stage)

    def add(self, stage: Stage) -> None:
        self._stages[(stage.layer, stage.source_id)] = stage

    def get(self, layer: str, source_id: str) -> Stage | None:
        return self._stages.get((layer, source_id))

    def __contains__(self, key: tuple[str, str]) -> bool:
        return key in self._stages


def default_stage_set(settings: Settings) -> StageSet:
    """Network stages: OSM via Overpass (polite, cached) and Overture via DuckDB."""
    from pingala_datahub.stages.osm import OSM_STAGE_CLASSES, OsmCellCache, default_client_factory
    from pingala_datahub.stages.overture import OvertureBuildingsStage

    cache = OsmCellCache(
        default_client_factory(settings), max_request_km2=settings.ingest_max_request_km2
    )
    stages: list[Stage] = [cls(cache) for cls in OSM_STAGE_CLASSES]
    stages.append(OvertureBuildingsStage(settings.overture_release))
    return StageSet(stages)


def recorded_stage_set(
    overpass_payload: dict[str, Any],
    overture_features: list[dict[str, Any]] | None = None,
    *,
    overture_release: str = "2026-08-19.0",
) -> StageSet:
    """Offline stages serving recorded responses (tests, contract suites, demos)."""
    from pingala_datahub.stages.osm import (
        OSM_STAGE_CLASSES,
        OsmCellCache,
        recorded_client_factory,
    )
    from pingala_datahub.stages.overture import OvertureBuildingsStage

    cache = OsmCellCache(recorded_client_factory(overpass_payload))
    stages: list[Stage] = [cls(cache) for cls in OSM_STAGE_CLASSES]
    features = list(overture_features or [])

    def reader(bbox: tuple[float, float, float, float], release: str) -> list[dict[str, Any]]:
        return features

    stages.append(OvertureBuildingsStage(overture_release, reader=reader))
    return StageSet(stages)
