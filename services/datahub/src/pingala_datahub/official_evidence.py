"""Official open-data evidence for the validation window (reference cities).

When an area has official heights (NYC building footprints, 3DBAG, Berlin LoD2 heights, IGN BD
TOPO) or official zoning (NYC PLUTO, URA Master Plan, Development Plans), each reviewed item gets
the matching official values as extra evidence sources: a building shows the official height and
floors of the footprint it overlaps; a land-use polygon shows the official zones inside it.

Read-only and deterministic: nothing is changed or estimated here. Height *disagreements* are
raised separately as quality flags (:mod:`pingala_datahub.quality.heights`).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from shapely.geometry import shape
from shapely.strtree import STRtree
from sqlalchemy import select
from sqlalchemy.orm import Session

from pingala_datahub.models import Item, SourceDataset
from pingala_datahub.stages._official_common import OFFICIAL_SOURCES

MATCH_IOU = 0.3
ZONE_MIN_SHARE = 0.2  # a zone polygon counts when it covers >= 20 % of the land-use polygon
MAX_ZONES = 3
EXTRA_NAMES = {"dp_maps": "Development plan"}
SKIP_HEIGHT_SOURCES = ("ghsl",)  # 100 m estimates, shown through the disagreement flag only


def _latest(session: Session, cell_key: str, layer: str, source_id: str) -> SourceDataset | None:
    return (
        session.execute(
            select(SourceDataset)
            .where(
                SourceDataset.cell_key == cell_key,
                SourceDataset.layer == layer,
                SourceDataset.source_id == source_id,
            )
            .order_by(SourceDataset.collected_at.desc(), SourceDataset.id.desc())
            .limit(1)
        )
        .scalars()
        .first()
    )


Official = tuple[str, str, Any, dict[str, Any], str]  # source, licence, geometry, attrs, ref


def _official_items(session: Session, cells: Iterable[str], layer: str) -> list[Official]:
    """(source_id, licence, shapely geometry, attributes, ref) of official items in the cells.
    A zone clipped into several cells appears once per cell (same ref)."""
    out: list[Official] = []
    for cell_key in sorted(set(cells)):
        sources = sorted(
            set(
                session.execute(
                    select(SourceDataset.source_id).where(
                        SourceDataset.cell_key == cell_key, SourceDataset.layer == layer
                    )
                ).scalars()
            )
        )
        for source_id in sources:
            if layer == "heights" and source_id in SKIP_HEIGHT_SOURCES:
                continue
            ds = _latest(session, cell_key, layer, source_id)
            if ds is None or ds.missing:
                continue
            for item in session.execute(
                select(Item).where(Item.source_dataset_id == ds.id).order_by(Item.external_ref)
            ).scalars():
                if not item.geometry:
                    continue
                try:
                    geom = shape(item.geometry)
                except (ValueError, TypeError, AttributeError):
                    continue
                if geom.is_empty:
                    continue
                out.append(
                    (source_id, ds.licence, geom, dict(item.attributes or {}), item.external_ref)
                )
    return out


def _name(source_id: str) -> str:
    return OFFICIAL_SOURCES.get(source_id) or EXTRA_NAMES.get(source_id) or source_id


def _fmt(value: float) -> str:
    return f"{value:g}"


def height_text(attrs: Mapping[str, Any]) -> str | None:
    parts = []
    if attrs.get("height_m"):
        how = "estimated by the source" if attrs.get("height_estimated") else "measured"
        parts.append(f"{_fmt(float(attrs['height_m']))} m {how}")
    if attrs.get("floors"):
        suffix = " (estimated)" if attrs.get("floors_estimated") else ""
        parts.append(f"{int(attrs['floors'])} floors{suffix}")
    if attrs.get("year_built"):
        parts.append(f"built {attrs['year_built']}")
    return ", ".join(parts) or None


def zone_text(attrs: Mapping[str, Any]) -> str:
    code = str(attrs.get("zone_code") or attrs.get("reservation_code") or "zone")
    name = attrs.get("zone_name")
    label = f"{code} ({name})" if name and str(name).lower() != code.lower() else code
    if attrs.get("far_max_residential") is not None or attrs.get("far_max_commercial") is not None:
        fars = [
            f"{kind} {_fmt(float(attrs[key]))}"
            for kind, key in (
                ("residential", "far_max_residential"),
                ("commercial", "far_max_commercial"),
                ("community facility", "far_max_community_facility"),
            )
            if attrs.get(key) is not None
        ]
        label += f", max FAR {', '.join(fars)}"
    elif attrs.get("gpr"):
        label += f", GPR {attrs['gpr']}"
    return label


def _iou(a: Any, b: Any) -> float:
    try:
        union = a.union(b).area
        return float(a.intersection(b).area / union) if union > 0 else 0.0
    except Exception:  # invalid geometry from a source: no match rather than a crash
        return 0.0


def building_evidence(
    groups: Sequence[tuple[str, dict[str, Any] | None]],
    official: Sequence[Official],
) -> dict[str, list[dict[str, str]]]:
    """``groups``: (ref, GeoJSON geometry). Best matching official footprint per source."""
    candidates = [o for o in official if o[3].get("height_m") or o[3].get("floors")]
    if not candidates:
        return {}
    tree = STRtree([c[2] for c in candidates])
    out: dict[str, list[dict[str, str]]] = {}
    for ref, geometry in groups:
        if not geometry:
            continue
        geom = shape(geometry)
        if geom.is_empty:
            continue
        if not geom.is_valid:
            geom = geom.buffer(0)
        centroid = geom.centroid
        best: dict[str, tuple[float, int]] = {}
        for index in tree.query(geom):
            source_id, _, other, _, _ = candidates[int(index)]
            iou = _iou(geom, other)
            contains = other.contains(centroid) or geom.contains(other.centroid)
            if iou < MATCH_IOU and not contains:
                continue
            score = max(iou, 0.01)
            if score > best.get(source_id, (-1.0, 0))[0]:
                best[source_id] = (score, int(index))
        entries = []
        for source_id in sorted(best):
            _, index = best[source_id]
            text = height_text(candidates[index][3])
            if text:
                entries.append(
                    {"source": _name(source_id), "value": text, "licence": candidates[index][1]}
                )
        if entries:
            out[ref] = entries
    return out


def zone_evidence(
    groups: Sequence[tuple[str, dict[str, Any] | None]],
    official: Sequence[Official],
) -> dict[str, list[dict[str, str]]]:
    """Official zones inside each land-use polygon (points within, or polygons covering >= 20 %)."""
    if not official:
        return {}
    tree = STRtree([o[2] for o in official])
    out: dict[str, list[dict[str, str]]] = {}
    for ref, geometry in groups:
        if not geometry:
            continue
        geom = shape(geometry)
        if geom.is_empty or geom.area <= 0:
            continue
        if not geom.is_valid:
            geom = geom.buffer(0)
        by_source: dict[str, dict[str, tuple[str, set[str]]]] = {}
        for index in sorted(int(i) for i in tree.query(geom)):
            source_id, licence, zone, attrs, zone_ref = official[index]
            if zone.geom_type == "Point":
                if not geom.contains(zone):
                    continue
            else:
                try:
                    share = geom.intersection(zone).area / geom.area
                except Exception:
                    continue
                if share < ZONE_MIN_SHARE:
                    continue
            text = zone_text(attrs)
            texts_seen = by_source.setdefault(source_id, {})
            texts_seen.setdefault(text, (licence, set()))[1].add(zone_ref)
        entries = []
        for source_id in sorted(by_source):
            texts = sorted(by_source[source_id].items(), key=lambda kv: (-len(kv[1][1]), kv[0]))
            unit = "lots" if source_id == "nyc_pluto" else "parts"
            shown = [
                f"{text} ({len(refs)} {unit})" if len(refs) > 1 else text
                for text, (_, refs) in texts[:MAX_ZONES]
            ]
            more = len(texts) - MAX_ZONES
            value = "; ".join(shown) + (f"; and {more} more" if more > 0 else "")
            entries.append({"source": _name(source_id), "value": value, "licence": texts[0][1][0]})
        if entries:
            out[ref] = entries
    return out


def official_evidence(
    session: Session,
    cells: Iterable[str],
    layer: str,
    groups: Sequence[tuple[str, dict[str, Any] | None]],
) -> dict[str, list[dict[str, str]]]:
    """Extra evidence sources per item ref for the ``buildings`` and ``land_use`` review layers."""
    keys = list(cells)
    if layer == "buildings":
        return building_evidence(groups, _official_items(session, keys, "heights"))
    if layer == "land_use":
        return zone_evidence(groups, _official_items(session, keys, "plan_zones"))
    return {}
