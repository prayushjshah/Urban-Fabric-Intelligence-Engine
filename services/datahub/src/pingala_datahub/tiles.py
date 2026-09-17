"""Review map data (T035): GeoJSON per reviewable layer and the satellite overlay.

- ``layer_geojson``: a FeatureCollection of the layer's review items (resolved values, flag
  counts, decision state) so the validation window can draw the area without third-party tiles.
  Validators only (it is not a bulk export route: it serves one area under review, FR-003).
- ``imagery``: the Sentinel-2 true-colour overlay (10 m) when one has been rendered for the area's
  cells from open data and cached next to the ``sentinel2`` stage's measurements
  (``<DATA_ROOT>/raw/sentinel2/<cell>/truecolour-*.png`` with a ``.json`` sidecar holding
  ``{bounds, scene_id, scene_date}``). The greenery stage keeps derived measurements only, so
  when no render exists the answer is ``url: null`` with a plain reason. No external imagery or
  tiles are ever proxied (research D3).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from pingala_common.errors import PingalaError
from sqlalchemy.orm import Session

from pingala_datahub.actor import Actor
from pingala_datahub.review import layer_views, load_version

SENTINEL_DIR = "sentinel2"


def layer_geojson(session: Session, actor: Actor, area_version_id: str, layer: str) -> dict:
    _, area = load_version(session, actor, area_version_id)
    features = []
    for view in layer_views(session, area, layer):
        if not view.get("geometry"):
            continue
        value = view["value"]
        features.append(
            {
                "type": "Feature",
                "id": view["id"],
                "geometry": view["geometry"],
                "properties": {
                    "label": view["label"],
                    "layer": layer,
                    "value": value["value"],
                    "unit": value["unit"],
                    "estimated": value["estimated"],
                    "flags": len(view["flags"]),
                    "severity": min(
                        (f["severity"] for f in view["flags"]),
                        key=("high", "warn", "info").index,
                        default=None,
                    ),
                    "decision": (view["resolution"] or {}).get("action"),
                },
            }
        )
    return {"type": "FeatureCollection", "features": features}


def _renders(cache_dir: Path, cell_key: str) -> list[Path]:
    folder = cache_dir / SENTINEL_DIR / cell_key.replace(":", "_")
    if not folder.is_dir():
        return []
    return sorted(folder.glob("truecolour-*.png"))


def imagery(
    session: Session, actor: Actor, area_version_id: str, cache_dir: Path, base_path: str
) -> dict[str, Any]:
    """``{kind, tiles:[{cell_key, url, bounds, scene_id, scene_date}], url, reason,
    attribution}``."""
    _, area = load_version(session, actor, area_version_id)
    tiles = []
    for cell_key in sorted(area.cells):
        renders = _renders(cache_dir, cell_key)
        if not renders:
            continue
        png = renders[-1]
        sidecar = png.with_suffix(".json")
        meta = json.loads(sidecar.read_text("utf-8")) if sidecar.exists() else {}
        tiles.append(
            {
                "cell_key": cell_key,
                "url": f"{base_path}/{cell_key}/{png.name}",
                "bounds": meta.get("bounds"),
                "scene_id": meta.get("scene_id"),
                "scene_date": meta.get("scene_date"),
            }
        )
    if not tiles:
        return {
            "kind": "sentinel2_true_colour",
            "url": None,
            "tiles": [],
            "reason": (
                "No 10 m satellite image has been prepared for this area yet. Use the map and "
                "street knowledge for now."
            ),
            "attribution": None,
        }
    years = sorted({str(t["scene_date"] or "")[:4] for t in tiles if t.get("scene_date")})
    return {
        "kind": "sentinel2_true_colour",
        "url": tiles[0]["url"] if len(tiles) == 1 else None,
        "tiles": tiles,
        "reason": None,
        "attribution": f"Contains modified Copernicus Sentinel data {', '.join(years)}".strip(),
    }


def imagery_file(
    session: Session, actor: Actor, area_version_id: str, cache_dir: Path, cell_key: str, name: str
) -> Path:
    _, area = load_version(session, actor, area_version_id)
    if cell_key not in area.cells or "/" in name or "\\" in name:
        raise PingalaError("NOT_FOUND", "That image isn't available.")
    for path in _renders(cache_dir, cell_key):
        if path.name == name:
            return path
    raise PingalaError("NOT_FOUND", "That image isn't available.")
