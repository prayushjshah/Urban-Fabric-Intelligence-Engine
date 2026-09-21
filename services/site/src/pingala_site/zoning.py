"""The land-use zone a code pack needs, from data (W2a, RFC-0015).

DCPR 2034 Table A (side / rear open spaces), Table 18A (front) and Table 12 (FSI) need the site's
land-use ``zone``. The web journey never asked for it, so every design carried five unchecked
rules. The zone is now suggested from evidence, in this order, and always says where it came
from (``SiteContext.code_pack.zone_basis``):

1. **data**: the land use mapped in and around the site (the Data Hub's ``land_use`` layer,
   OpenStreetMap ``landuse=*`` in the context band), area-weighted; the zone with the largest share
   of the mapped zoning land use wins, when that land covers at least :data:`MIN_MAPPED_M2`;
2. **brief**: where no land use is mapped, the brief's uses (the rule reader's ``uses``): commercial
   only -> commercial, industrial only -> industrial, anything with homes or a mix -> residential
   (DCPR's residential zone permits mixed use);
3. otherwise no zone: the rules that need it stay "not checked" (never guessed silently).

The designer can always change it in the site rules chip (``user``). The mapped land use is a
proxy for the statutory Development Plan zone, and the note says so.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any, Final

from pingala_common.errors import PingalaError
from shapely.geometry import shape
from shapely.geometry.base import BaseGeometry
from shapely.ops import transform

#: OpenStreetMap ``landuse`` values -> the code's zone (values not listed are not zoning evidence:
#: parks, schools, places of worship ... exist in every zone)
LAND_USE_ZONES: Final[dict[str, str]] = {
    "residential": "residential",
    "commercial": "commercial",
    "retail": "commercial",
    "industrial": "industrial",
}
#: least mapped zoning land (m2) before the land use counts as evidence
MIN_MAPPED_M2: Final = 2_000.0
ZONE_LABELS: Final[dict[str, str]] = {
    "residential": "Residential",
    "commercial": "Commercial",
    "industrial": "Industrial",
}


@dataclass(frozen=True)
class LandUse:
    """Zoning land use mapped in the context band: zone -> area (m2), and the sources."""

    areas: dict[str, float] = field(default_factory=dict)
    sources: tuple[str, ...] = ()
    band_m: float = 300.0

    @property
    def mapped_m2(self) -> float:
        return sum(self.areas.values())

    def shares(self) -> dict[str, float]:
        total = self.mapped_m2
        if total <= 0:
            return {}
        return {z: round(a / total, 3) for z, a in sorted(self.areas.items()) if a > 0}


def _kind(props: dict[str, Any]) -> str:
    kind = str(props.get("kind") or "").strip().lower()
    return kind.split("=", 1)[1] if kind.startswith("landuse=") else kind


def land_use(
    features: Iterable[tuple[dict[str, Any], str | None]],
    boundary: BaseGeometry,
    crs: str,
    band_m: float,
) -> LandUse:
    """Area of each zone's land use within ``band_m`` of the site (the site itself included), from
    the resolved ``land_use`` layer (GeoJSON features in WGS 84)."""
    from pingala_site import georef

    move = georef.point_transformer("EPSG:4326", crs)

    def to_site(x: float, y: float, z: float | None = None) -> tuple[float, float]:
        out: tuple[float, float] = move(x, y)
        return out

    band = boundary.buffer(band_m)
    areas: dict[str, float] = {}
    sources: set[str] = set()
    seen: set[str] = set()
    for feature, version in features:
        props = feature.get("properties") or {}
        zone = LAND_USE_ZONES.get(_kind(props))
        geom = feature.get("geometry") or {}
        ref = str(props.get("external_ref") or feature.get("id") or "")
        if zone is None or geom.get("type") not in ("Polygon", "MultiPolygon") or ref in seen:
            continue
        if ref:
            seen.add(ref)
        try:
            poly = transform(to_site, shape(geom))
            if not poly.is_valid:
                poly = poly.buffer(0)
            area = float(poly.intersection(band).area)
        except (ValueError, TypeError, PingalaError):  # a feature outside the CRS
            continue
        if area <= 0:
            continue
        areas[zone] = areas.get(zone, 0.0) + area
        src = str(props.get("source_id") or "datahub").lower()
        sources.add(src)
        if version:
            sources.add(f"version:{version}")
    return LandUse(areas, tuple(sorted(sources)), band_m)


@dataclass(frozen=True)
class ZoneSuggestion:
    zone: str
    basis: dict[str, Any]

    def reason(self) -> str:
        return str(self.basis["note"])


def zone_from_brief(uses: Sequence[str], allowed: Sequence[str]) -> str | None:
    """The zone the brief's uses point to (None when the brief says nothing about uses)."""
    got = set(uses)
    if not got:
        return None
    if got <= {"commercial"} and "commercial" in allowed:
        return "commercial"
    if got <= {"industrial"} and "industrial" in allowed:
        return "industrial"
    return "residential" if "residential" in allowed else None


def suggest_zone(
    allowed: Sequence[str],
    evidence: LandUse | None,
    brief_uses: Sequence[str] = (),
) -> ZoneSuggestion | None:
    """The zone to apply, with its basis (module doc); None when there is no evidence."""
    shares = evidence.shares() if evidence is not None else {}
    shares = {z: s for z, s in shares.items() if z in allowed}
    if evidence is not None and shares and evidence.mapped_m2 >= MIN_MAPPED_M2:
        zone = max(shares, key=lambda z: (shares[z], z == "residential", z))
        parts = ", ".join(
            f"{ZONE_LABELS.get(z, z)} {round(s * 100)}%"
            for z, s in sorted(shares.items(), key=lambda kv: -kv[1])
        )
        note = (
            f"{ZONE_LABELS.get(zone, zone)}: the land use mapped within {evidence.band_m:.0f} m of "
            f"the site is {parts} (OpenStreetMap via the Data Hub). Mapped land use stands in "
            "for the Development Plan zone; change it here if the plan says otherwise."
        )
        brief = zone_from_brief(brief_uses, allowed)
        if brief is not None and brief != zone:
            note += f" The brief's uses point to {ZONE_LABELS.get(brief, brief).lower()}."
        basis: dict[str, Any] = {"source": "data", "note": note, "shares": shares}
        datasets = [s for s in evidence.sources if _dataset_id(s)]
        if datasets:
            basis["datasets"] = datasets[:20]
        return ZoneSuggestion(zone, basis)
    brief = zone_from_brief(brief_uses, allowed)
    if brief is not None:
        uses = ", ".join(sorted(set(brief_uses)))
        note = (
            f"{ZONE_LABELS.get(brief, brief)}: no land use is mapped around the site, so the "
            f"brief's uses ({uses}) set the zone. Change it here if the Development Plan says "
            "otherwise."
        )
        return ZoneSuggestion(brief, {"source": "brief", "note": note})
    return None


def _dataset_id(value: str) -> bool:
    import re

    return re.fullmatch(r"[A-Za-z0-9_.:-]{1,128}", value) is not None


def user_basis(zone: str) -> dict[str, Any]:
    return {
        "source": "user",
        "note": f"{ZONE_LABELS.get(zone, zone.replace('_', ' ').capitalize())}: chosen by the "
        "designer.",
    }


__all__ = [
    "LAND_USE_ZONES",
    "LandUse",
    "ZoneSuggestion",
    "land_use",
    "suggest_zone",
    "user_basis",
    "zone_from_brief",
]
