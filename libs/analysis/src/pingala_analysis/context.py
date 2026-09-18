"""AnalysisContext: the single geometry view every analysis runs on.

The same context is built from an ingested CitySample (M2) and from a generated DesignVariant (M7
re-analysis), so a variant is scored by exactly the code that fingerprinted its precedents
(constitution III, "honest character match").

All geometry is Shapely, in a projected CRS with metre units.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from functools import cached_property
from typing import Any

import shapely
from shapely.geometry import LineString, MultiPolygon, Polygon, box, shape
from shapely.geometry.base import BaseGeometry

DEFAULT_STOREY_HEIGHT_M = 3.2


@dataclass(frozen=True, slots=True)
class Street:
    geometry: LineString
    width_m: float
    width_estimated: bool = False
    street_class: str | None = None
    id: str | None = None


@dataclass(frozen=True, slots=True)
class Building:
    """One building. ``height_m`` is the height above ground (DCPR Reg. 2(73)); for a tower on a
    podium it includes the podium, whose height is ``base_m``, while ``floors`` counts only the
    floors above the base (UPS 1.3.0, RFC-0007). ``structure`` is ``building`` or ``podium``."""

    footprint: Polygon
    height_m: float
    height_estimated: bool = False
    floors: int | None = None
    use: str | None = None
    id: str | None = None
    structure: str = "building"
    base_m: float = 0.0

    @property
    def is_podium(self) -> bool:
        return self.structure == "podium"

    @property
    def counts_in_fsi(self) -> bool:
        """Parking podiums earn no FSI (DCPR Reg. 31(1)(iii), RFC-0007)."""
        return not self.is_podium

    @property
    def floors_estimated(self) -> bool:
        """Floors are estimated when not recorded (derived from height / storey height)."""
        return self.floors is None

    def floor_count(self, storey_height_m: float = DEFAULT_STOREY_HEIGHT_M) -> int:
        """Recorded ``floors`` when present; otherwise the height above the base / storey height."""
        if self.floors is not None:
            return self.floors
        return max(1, round(max(0.0, self.height_m - self.base_m) / storey_height_m))


@dataclass(frozen=True)
class AnalysisContext:
    """Layers of one subject (sample tile or variant site) in a projected CRS."""

    subject_id: str
    tile: Polygon | MultiPolygon
    crs: str
    streets: Sequence[Street] = field(default_factory=tuple)
    blocks: Sequence[Polygon] = field(default_factory=tuple)
    parcels: Sequence[Polygon] = field(default_factory=tuple)
    buildings: Sequence[Building] = field(default_factory=tuple)
    open_space: Sequence[Polygon] = field(default_factory=tuple)
    #: Share (0-1) of block geometry derived from estimated inputs (e.g. street widths modelled from
    #: OSM tags). Generated variants have exact blocks (0).
    blocks_estimated_share: float = 0.0

    def __post_init__(self) -> None:
        if not self.crs.startswith("EPSG:"):
            raise ValueError(f"crs must be 'EPSG:<code>', got {self.crs!r}")
        if self.crs == "EPSG:4326":
            raise ValueError("AnalysisContext needs a projected (metre) CRS, not EPSG:4326")
        if self.tile.is_empty or self.tile.area <= 0:
            raise ValueError("tile must be a non-empty polygon")
        if not 0.0 <= self.blocks_estimated_share <= 1.0:
            raise ValueError("blocks_estimated_share must be in [0, 1]")

    # --- derived, cached -----------------------------------------------------------------------

    @cached_property
    def tile_area_m2(self) -> float:
        return float(self.tile.area)

    @cached_property
    def clipped_streets(self) -> tuple[Street, ...]:
        """Streets clipped to the tile (with a 1 cm tolerance for lines lying on the boundary)."""
        clip = self.tile.buffer(0.01)
        out: list[Street] = []
        for s in self.streets:
            g = s.geometry if clip.contains(s.geometry) else s.geometry.intersection(clip)
            for part in _lines(g):
                out.append(Street(part, s.width_m, s.width_estimated, s.street_class, s.id))
        return tuple(out)

    # --- constructors --------------------------------------------------------------------------

    @classmethod
    def from_design_variant(
        cls, variant: Mapping[str, Any], site_context: Mapping[str, Any] | None = None
    ) -> AnalysisContext:
        """Build a context from a UPS DesignVariant (and optionally its SiteContext).

        Without a SiteContext the tile falls back to the bounding box of all variant geometry.
        Generated geometry is not estimated: heights/floors/widths come from the kernel.
        """
        streets = [
            Street(
                geometry=_as_line(shape(e["geometry"])),
                width_m=float(e["row_width_m"]),
                width_estimated=False,
                street_class=e.get("class"),
                id=e.get("id"),
            )
            for e in variant["network"]["edges"]
        ]
        blocks = [_as_polygon(shape(b["geometry"])) for b in variant["blocks"]]
        parcels = [_as_polygon(shape(p["geometry"])) for p in variant["parcels"]]
        buildings = [
            Building(
                footprint=_as_polygon(shape(b["footprint"])),
                height_m=float(b["height_m"]),
                height_estimated=False,
                floors=int(b["floors"]),
                use=b.get("use"),
                id=b.get("id"),
                structure=str(b.get("structure", "building")),
                base_m=float(b.get("base_m", 0.0)),
            )
            for b in variant["buildings"]
        ]
        open_space = [_as_polygon(shape(o["geometry"])) for o in variant["open_spaces"]]

        if site_context is not None:
            tile = _as_areal(shape(site_context["boundary"]))
            crs = str(site_context["crs"])
        else:
            geoms: list[BaseGeometry] = [s.geometry for s in streets]
            geoms += blocks + parcels + [b.footprint for b in buildings] + open_space
            if not geoms:
                raise ValueError("variant has no geometry and no site_context was given")
            tile = box(*shapely.GeometryCollection(geoms).bounds)
            crs = "EPSG:32643"
        return cls(
            subject_id=str(variant["id"]),
            tile=tile,
            crs=crs,
            streets=tuple(streets),
            blocks=tuple(blocks),
            parcels=tuple(parcels),
            buildings=tuple(buildings),
            open_space=tuple(open_space),
        )


def _lines(g: BaseGeometry) -> Iterable[LineString]:
    if g.is_empty:
        return
    if isinstance(g, LineString):
        if g.length > 0:
            yield g
        return
    for part in getattr(g, "geoms", ()):
        yield from _lines(part)


def _as_line(g: BaseGeometry) -> LineString:
    if not isinstance(g, LineString):
        raise TypeError(f"expected LineString, got {g.geom_type}")
    return g


def _as_polygon(g: BaseGeometry) -> Polygon:
    if not isinstance(g, Polygon):
        raise TypeError(f"expected Polygon, got {g.geom_type}")
    return g


def _as_areal(g: BaseGeometry) -> Polygon | MultiPolygon:
    if not isinstance(g, Polygon | MultiPolygon):
        raise TypeError(f"expected Polygon or MultiPolygon, got {g.geom_type}")
    return g
