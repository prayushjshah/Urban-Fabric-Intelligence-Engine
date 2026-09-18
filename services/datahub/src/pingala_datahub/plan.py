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
#: Heavy stages that run in the queue. Official open data of the reference cities (NYC,
#: Netherlands, Berlin, France, Singapore) comes first: real heights, floors and zoning. Each entry
#: only joins a request whose area intersects the source's coverage (:func:`plan_for_cells`), and
#: sources paused in the licence register are left out.
OFFICIAL_PLAN: tuple[PlannedStage, ...] = (
    PlannedStage(
        "heights",
        "nyc_building_footprints",
        "Getting official building heights",
        "Official building heights ready",
        "NYC Open Data building footprints",
    ),
    PlannedStage(
        "plan_zones",
        "nyc_pluto",
        "Getting official zoning",
        "Official zoning ready",
        "NYC Open Data PLUTO",
    ),
    PlannedStage(
        "heights",
        "nl_3dbag",
        "Getting official building heights",
        "Official building heights ready",
        "3DBAG",
    ),
    PlannedStage(
        "heights",
        "berlin_building_heights",
        "Getting official building heights",
        "Official building heights ready",
        "Berlin building heights",
    ),
    PlannedStage(
        "heights",
        "fr_ign_bdtopo",
        "Getting official building heights",
        "Official building heights ready",
        "IGN BD TOPO",
    ),
    PlannedStage(
        "plan_zones",
        "sg_ura_mp19",
        "Getting official zoning",
        "Official zoning ready",
        "URA Master Plan 2019",
    ),
)
HEAVY_PLAN: tuple[PlannedStage, ...] = OFFICIAL_PLAN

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


def _coverage(source_id: str) -> Any:
    from pingala_datahub.stages._official_common import official_stage_classes

    for cls in official_stage_classes():
        if cls.source_id == source_id:
            return cls.coverage
    return None


def applies(planned_stage: PlannedStage, cells: Iterable[str]) -> bool:
    """Does a heavy stage apply to an area? Official sources only where they publish data (a
    cheap bounding-box check, no network); other heavy stages everywhere."""
    coverage = _coverage(planned_stage.source_id)
    return True if coverage is None else bool(coverage.covers_any(cells))


def plan_for_cells(cells: Iterable[str], register: Any = None) -> list[PlannedStage]:
    """Default plan of a new request: every fast stage, then the heavy stages that apply to these
    cells and whose source isn't paused in the licence register."""
    keys = list(cells)
    heavy = [
        p
        for p in HEAVY_PLAN
        if applies(p, keys) and not _paused(register, p.source_id)
    ]
    return [*FAST_PLAN, *heavy]


def top_up(entries: list[dict[str, Any]], cells: Iterable[str], register: Any = None) -> int:
    """Add applicable heavy stages missing from an existing request's stage list (requests queued
    before those stages existed). Returns how many were added."""
    have = {(e["layer"], e["source_id"]) for e in entries}
    keys = list(cells)
    added = 0
    for p in plan_for_cells(keys, register)[len(FAST_PLAN) :]:
        if (p.layer, p.source_id) not in have:
            entries.append(p.to_entry())
            have.add((p.layer, p.source_id))
            added += 1
    return added


def _paused(register: Any, source_id: str) -> bool:
    if register is None:
        return False
    entry = register.get(source_id)
    return entry is None or entry.status == "paused"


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
    """Network stages: OSM via Overpass (polite, cached), Overture via DuckDB and the official
    open-data stages of the reference cities (each only runs where its source has coverage)."""
    from pingala_datahub.stages.osm import OSM_STAGE_CLASSES, OsmCellCache, default_client_factory
    from pingala_datahub.stages.overture import OvertureBuildingsStage

    cache = OsmCellCache(
        default_client_factory(settings), max_request_km2=settings.ingest_max_request_km2
    )
    stages: list[Stage] = [cls(cache) for cls in OSM_STAGE_CLASSES]
    stages.append(OvertureBuildingsStage(settings.overture_release))
    stages.extend(official_stages())
    return StageSet(stages)


def official_stages() -> list[Stage]:
    """Official open-data stages (no network until a covered cell is collected)."""
    from pingala_datahub.stages._official_common import official_stage_classes

    return [cls() for cls in official_stage_classes()]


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
