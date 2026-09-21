"""Height context extractor on a synthetic Data Hub copy (never the D:/ data)."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from pingala_typology.height_context import (
    LIVE_DB,
    extract,
    lonlat_to_utm,
    snapshot_json,
    utm_to_lonlat,
    utm_zone,
)
from shapely.geometry import LineString, box, mapping
from shapely.geometry.base import BaseGeometry

LON0, LAT0, STEP = 4.87, 52.36, 0.005
CENTRE = (4.88, 52.37)
ZONE = utm_zone(*CENTRE)
X0, Y0 = (float(v[0]) for v in lonlat_to_utm(np.array([CENTRE[0]]), np.array([CENTRE[1]]), *ZONE))


def _cell(i: int, j: int) -> str:
    return f"g5:{i}:{j}"


def _to_lonlat(g: BaseGeometry) -> dict[str, Any]:
    """Local metres around CENTRE -> GeoJSON in degrees."""
    import shapely

    def f(c: np.ndarray) -> np.ndarray:
        lon, lat = utm_to_lonlat(c[:, 0] + X0, c[:, 1] + Y0, *ZONE)
        return np.column_stack([lon, lat])

    return mapping(shapely.transform(g, f))


class FakeHub:
    """A 4 x 4 grid of cells; the place is the middle 2 x 2 (about 680 m x 1,110 m)."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.c = sqlite3.connect(path)
        self.c.executescript(
            """
            CREATE TABLE areas (id TEXT, name TEXT, cells TEXT, meta TEXT);
            CREATE TABLE cells (key TEXT, bbox TEXT, utm_epsg INTEGER);
            CREATE TABLE source_datasets (id TEXT, cell_key TEXT, layer TEXT, source_id TEXT,
                licence TEXT, terms_url TEXT, attribution TEXT, collected_at TEXT);
            CREATE TABLE items (id INTEGER PRIMARY KEY, source_dataset_id TEXT, cell_key TEXT,
                layer TEXT, external_ref TEXT, geometry TEXT, attributes TEXT);
            """
        )
        for i in range(4):
            for j in range(4):
                bb = [
                    LON0 + i * STEP,
                    LAT0 + j * STEP,
                    LON0 + (i + 1) * STEP,
                    LAT0 + (j + 1) * STEP,
                ]
                self.c.execute(
                    "INSERT INTO cells VALUES (?,?,?)", (_cell(i, j), json.dumps(bb), 32631)
                )
        own = [_cell(i, j) for i in (1, 2) for j in (1, 2)]
        self.c.execute(
            "INSERT INTO areas VALUES (?,?,?,?)",
            ("A1", "Amsterdam - Test", json.dumps(own), json.dumps({"region": "europe"})),
        )
        self.c.execute(
            "INSERT INTO areas VALUES (?,?,?,?)",
            ("A2", "Elsewhere - far", json.dumps([_cell(3, 3)]), None),
        )
        self.n = 0

    def _cell_of(self, lonlat: tuple[float, float]) -> str:
        i = int((lonlat[0] - LON0) // STEP)
        j = int((lonlat[1] - LAT0) // STEP)
        return _cell(min(max(i, 0), 3), min(max(j, 0), 3))

    def add(self, layer: str, source: str, g: BaseGeometry, attrs: dict[str, Any]) -> None:
        gj = _to_lonlat(g)
        c = g.centroid
        lon, lat = utm_to_lonlat(np.array([c.x + X0]), np.array([c.y + Y0]), *ZONE)
        cell = self._cell_of((float(lon[0]), float(lat[0])))
        sid = f"{cell}/{layer}/{source}"
        if not self.c.execute("SELECT 1 FROM source_datasets WHERE id=?", (sid,)).fetchone():
            self.c.execute(
                "INSERT INTO source_datasets VALUES (?,?,?,?,?,?,?,?)",
                (sid, cell, layer, source, "CC BY 4.0", "https://x", "test", "2026-09-18 06:00"),
            )
        self.n += 1
        self.c.execute(
            "INSERT INTO items (source_dataset_id, cell_key, layer, external_ref, geometry,"
            " attributes) VALUES (?,?,?,?,?,?)",
            (sid, cell, layer, f"ref:{self.n:05d}", json.dumps(gj), json.dumps(attrs)),
        )

    def building(self, x: float, y: float, h: float, size: float = 10.0) -> None:
        self.add(
            "heights",
            "nl_3dbag",
            box(x, y, x + size, y + size),
            {"height_m": h, "height_estimated": False, "official": True},
        )

    def close(self) -> Path:
        self.c.commit()
        self.c.close()
        return self.path


@pytest.fixture
def water_db(tmp_path: Path) -> Path:
    hub = FakeHub(tmp_path / "water.db")
    hub.add("open_space", "osm_overpass", box(-250, -200, -200, 200), {"kind": "natural=water"})
    for k in range(12):
        y = -190 + 15 * k
        hub.building(-190, y, 9.0)  # 10 m from the water
        hub.building(0, y, 18.0)  # 200 m from the water
    return hub.close()


@pytest.fixture
def street_db(tmp_path: Path) -> Path:
    hub = FakeHub(tmp_path / "street.db")
    hub.add(
        "streets",
        "osm_overpass",
        LineString([(0, -400), (0, 400)]),
        {"class": "residential", "width_m": 8.0},
    )
    hub.add(
        "streets", "osm_overpass", LineString([(-300, -390), (300, -390)]), {"class": "footway"}
    )
    for k in range(20):
        y = -150 + 15 * k
        hub.building(-20, y, 20.0)  # faces at x = -10
        hub.building(10, y, 20.0)  # faces at x = +10: 20 m face to face
    return hub.close()


def test_projection_round_trip() -> None:
    lon = np.array([4.88, 3.0, -73.99, 151.2])
    lat = np.array([52.37, 0.0, 40.73, -33.87])
    for i in range(len(lon)):
        z = utm_zone(float(lon[i]), float(lat[i]))
        x, y = lonlat_to_utm(lon[i : i + 1], lat[i : i + 1], *z)
        lo, la = utm_to_lonlat(x, y, *z)
        assert abs(lo[0] - lon[i]) < 1e-8 and abs(la[0] - lat[i]) < 1e-8
    x, y = lonlat_to_utm(np.array([3.0]), np.array([0.0]), 31, False)
    assert abs(x[0] - 500000.0) < 1e-6 and abs(y[0]) < 1e-6
    # reference values from PROJ (EPSG:4326 -> EPSG:32631 / EPSG:32618)
    x, y = lonlat_to_utm(np.array([4.8932]), np.array([52.3731]), 31, False)
    assert abs(x[0] - 628879.983) < 0.01 and abs(y[0] - 5804223.429) < 0.01
    x, y = lonlat_to_utm(np.array([-73.99]), np.array([40.73]), 18, False)
    assert abs(x[0] - 585288.892) < 0.01 and abs(y[0] - 4509275.732) < 0.01


def test_water_gradient(water_db: Path) -> None:
    snap = extract(water_db, built_at="2026-01-01T00:00:00Z")
    water = snap["features"]["water"]["groups"]
    assert set(water) == {"all", "region:europe", "city:Amsterdam"}
    g = water["all"]
    assert g["n_places"] == 1 and g["places"] == ["Amsterdam - Test"]
    assert g["ratio"][0] == pytest.approx(0.5)
    assert g["ratio"][4] == pytest.approx(1.0)
    assert g["ratio"][1] is None
    assert g["height_m"][0] == pytest.approx(9.0)
    assert g["step_floors_per_50m"] > 0
    assert g["n_buildings"] == 24
    assert snap["features"]["park"]["groups"] == {}
    assert snap["places"][0]["measured_buildings"] == 24
    assert {s["layer"] for s in snap["sources"]} >= {"heights", "open_space"}
    # every area is indexed, the one without a region as "unknown"
    assert len(snap["place_index"]) == 2
    assert any(p[2] == "Elsewhere" and p[3] == "unknown" for p in snap["place_index"])


def test_street_height_to_width(street_db: Path) -> None:
    snap = extract(street_db, built_at="2026-01-01T00:00:00Z")
    groups = snap["street"]["groups"]
    local = groups["all"]["local"]
    assert local["n"] == 40 and local["n_places"] == 1
    assert local["q"][1] == pytest.approx(1.0, abs=0.01)
    assert local["setback_q"][1] == pytest.approx(10.0, abs=0.01)
    assert groups["all"]["all"]["n"] == 40
    assert "region:europe" in groups and "city:Amsterdam" in groups
    assert "lane" not in groups["all"]


def test_live_database_refused() -> None:
    with pytest.raises(ValueError, match="live"):
        extract(LIVE_DB)


def test_deterministic(water_db: Path, street_db: Path) -> None:
    for db in (water_db, street_db):
        a = snapshot_json(extract(db, built_at="2026-01-01T00:00:00Z"))
        b = snapshot_json(extract(db, built_at="2026-01-01T00:00:00Z"))
        assert a == b
        assert a.endswith("}\n")
