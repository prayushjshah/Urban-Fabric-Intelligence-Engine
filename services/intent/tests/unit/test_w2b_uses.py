"""W2b: use shares, active frontage and park catchment in the intent come from data (the fixture
library's use statistics and the methods dataset), steered by the brief, never from presets."""

from __future__ import annotations

from typing import Any

import pytest
from pingala_intent import app
from pingala_intent.builder import Builder, data_context
from pingala_intent.estimate import NOT_CONSIDERED
from pingala_intent.layer_stats import LayerStats
from pingala_intent.signals import read_brief_rules
from pingala_intent.use_stats import sample_use_stats
from pingala_schema import iter_errors
from pingala_schema.factories import fid

MUMBAI_SITE: dict[str, Any] = {
    "crs": "EPSG:32643",
    "boundary": {
        "type": "Polygon",
        "coordinates": [
            [[272600, 2115300], [272950, 2115300], [272950, 2115650], [272600, 2115300]]
        ],
    },
    "code_pack": {"id": "dcpr", "version": "2034"},
}
MEDIEVAL = "A medieval European city with a modern twist that supports car traffic"
COURTYARD = (
    "Low-rise courtyard housing, three floors maximum, narrow shaded lanes, pedestrian only, "
    "markets on every corner"
)
TOWERS = "Slender residential towers of 20 to 30 storeys standing in a large central park"


def build(brief: str, layers: LayerStats | None = None) -> dict[str, Any]:
    signals = read_brief_rules(brief)
    store = app.knowledge_store()
    chosen = app.retrieve(store, brief, signals)
    data = data_context(
        chosen, signals, store=store, brief_text=brief, site_context=MUMBAI_SITE, layers=layers
    )
    intent = Builder(chosen, signals, None, data=data, brief_text=brief).build(
        project_id=fid("p"), brief_id=fid(f"brief:{brief}"), site_context_id=fid("s"),
        model_id="rules:test",
    )
    assert [e.message for e in iter_errors("DesignIntent", intent)] == []
    return intent


def test_uses_and_active_frontage_come_from_use_statistics() -> None:
    intent = build(MEDIEVAL)
    uses = intent["uses"]
    for key in ("commercial", "civic"):
        prov = uses["shares"][key]["provenance"]
        assert prov["source"] == "data", key
        kinds = {d["kind"] for d in prov["data_ref"]["datasets"]}
        assert kinds <= {"precedent", "use_stats"}
    total = sum(uses["shares"][k]["value"] for k in ("residential", "commercial", "civic"))
    assert total == pytest.approx(1.0, abs=0.02)
    active = intent["street_edge"]["active_frontage_share"]
    assert active["provenance"]["source"] == "data" and 0 < active["value"] < 1
    assert active["provenance"]["data_ref"]["n"] >= 30  # buildings behind the share
    assert "mapped shops" in active["provenance"]["note"]
    assert uses["active_frontage"]  # per street class
    assert all(p["provenance"]["source"] == "data" for p in uses["active_frontage"].values())


def test_brief_steers_the_uses() -> None:
    court = build(COURTYARD)["uses"]
    corner = court["corner_active"]
    assert corner["value"] == 1.0 and corner["provenance"]["source"] == "user"  # every corner
    assert court["shares"]["commercial"]["provenance"]["source"] == "user"  # markets
    towers = build(TOWERS)
    assert towers["uses"]["shares"]["commercial"]["value"] == 0.0  # "residential towers"
    assert towers["uses"]["shares"]["commercial"]["provenance"]["source"] == "user"


def test_without_use_statistics_uses_say_not_considered() -> None:
    intent = build(MEDIEVAL, layers=LayerStats())
    prov = intent["uses"]["shares"]["commercial"]["provenance"]
    assert prov["source"] == "default" and prov["note"].startswith(NOT_CONSIDERED)
    active = intent["street_edge"]["active_frontage_share"]["provenance"]
    assert active["source"] == "default" and active["note"].startswith(NOT_CONSIDERED)


def test_park_catchment_from_the_methods_dataset() -> None:
    plain = build(MEDIEVAL)["open_space"]["catchment_m"]
    assert plain["provenance"]["source"] == "data"
    refs = [d["id"] for d in plain["provenance"]["data_ref"]["datasets"]]
    assert "methods:os.grid-setcover" in refs and all(d.startswith("methods:") for d in refs)
    assert 200 <= plain["value"] <= 400
    walk = build(COURTYARD)["open_space"]["catchment_m"]  # pedestrian only: people first
    assert walk["provenance"]["source"] == "user" and walk["value"] < plain["value"]


def _square(x: float, y: float, s: float) -> list[list[float]]:
    return [[x, y], [x + s, y], [x + s, y + s], [x, y + s], [x, y]]


def _line(cls: str, coords: list[list[float]]) -> dict[str, Any]:
    return {"class": cls, "geometry": {"type": "LineString", "coordinates": coords}}


def _building(use: str, floors: int, x: float, y: float, s: float) -> dict[str, Any]:
    return {
        "use": use,
        "floors": floors,
        "geometry": {"type": "Polygon", "coordinates": [_square(x, y, s)]},
    }


def _poi(kind: str, x: float, y: float) -> dict[str, Any]:
    return {"kind": kind, "geometry": {"type": "Point", "coordinates": [x, y]}}


def test_sample_use_statistics_read_tags_pois_and_streets() -> None:
    layers = {
        "area_ha": 1.0,
        "streets": [
            _line("secondary", [[0, 0], [50, 0], [100, 0]]),
            _line("residential", [[50, 0], [50, 100]]),
            _line("residential", [[50, 0], [50, -100]]),
        ],
        "buildings": [
            # a shop under homes at the junction, a school, a plain house on the side street
            _building("apartments", 4, 55, 5, 10),
            _building("school", 2, 0, 5, 20),
            _building("house", 2, 55, 60, 10),
        ],
        "pois": [
            _poi("shop=bakery", 60, 10),
            *(_poi("amenity=cafe", 500, 500) for _ in range(3)),
        ],
        "land_use": [],
    }
    got = sample_use_stats(layers)
    assert got["n_buildings"] == 3 and not got["poi_poor"]
    assert got["floor_m2"]["mixed"] == pytest.approx(400.0)
    assert got["floor_m2"]["civic"] == pytest.approx(800.0)
    assert got["floor_m2"]["residential"] == pytest.approx(200.0)
    assert got["corner"] == [1, 1]  # only the shop sits at the junction
    assert got["active"]["collector"][0] == 1  # the corner shop fronts the secondary street
