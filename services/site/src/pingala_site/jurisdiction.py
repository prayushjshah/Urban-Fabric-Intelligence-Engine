"""Jurisdiction auto-suggest (T109) from the site centroid.

These outlines are deliberately COARSE (hand-traced to about 5-10 km) and only drive a suggestion
the designer confirms; they are never used to apply a code silently (Constitution V, VI).

- Greater Mumbai (DCPR 2034): Colaba to Dahisar / Mulund, west coast to Thane Creek (excludes Navi
  Mumbai, Thane, Mira-Bhayandar as far as the coarse outline allows).
- Gujarat (GDCR): the state outline including Kutch and Saurashtra.
- Rest of Maharashtra (UDCPR 2020).
- Anywhere else: the generic pack (the designer's own limits; no local code applied).

DCPR area type (Table 12) suggestion: the Island City ends at Mahim Creek / Sion, taken as latitude
19.04 N, and east of the Island City (lon > 72.875: Wadala-Trombay / M ward) counts as suburbs.

Statutory coverage (``COVERAGE`` / ``resolve``): which of these outlines Pingala can actually
check a design against. ``suggest`` names the region's code (the Data Hub validators use it);
``resolve`` says whether Pingala has that code's rules. Only packs with rule files are available
(today DCPR 2034 for Greater Mumbai); UDCPR and GDCR are listed as planned. A site anywhere else,
or in a planned area, resolves to ``none``: designs still generate with generic limits, and
nothing is claimed about local rules. The outlines are Pingala's own hand-traced approximations,
not external boundary data (see docs/data-sources.md, "Statutory coverage outlines").
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from functools import cache
from typing import Any, Final, Literal

from shapely.geometry import Point, Polygon
from shapely.prepared import PreparedGeometry, prep

# (lon, lat) rings, coarse — see module docstring.
GREATER_MUMBAI: tuple[tuple[float, float], ...] = (
    (72.76, 18.88),
    (72.86, 18.88),
    (72.87, 18.96),
    (72.96, 18.99),
    (72.97, 19.04),
    (72.955, 19.08),
    (72.97, 19.15),
    (72.985, 19.175),
    (72.95, 19.20),
    (72.89, 19.28),
    (72.80, 19.28),
    (72.76, 19.20),
)

GUJARAT: tuple[tuple[float, float], ...] = (
    (68.1, 23.6),
    (68.4, 22.2),
    (70.3, 20.7),
    (72.75, 20.1),
    (73.45, 20.5),
    (73.9, 21.1),
    (74.1, 21.6),
    (74.45, 22.3),
    (74.3, 23.3),
    (73.4, 24.5),
    (71.0, 24.7),
    (68.7, 24.3),
)

MAHARASHTRA: tuple[tuple[float, float], ...] = (
    (72.65, 19.9),
    (72.75, 20.1),
    (73.45, 20.5),
    (73.9, 21.1),
    (74.1, 21.6),
    (75.0, 21.7),
    (76.0, 21.4),
    (77.4, 21.8),
    (78.4, 21.6),
    (79.3, 21.7),
    (80.5, 21.5),
    (80.9, 20.5),
    (80.5, 19.0),
    (80.0, 18.4),
    (78.3, 19.9),
    (77.5, 18.6),
    (77.6, 17.6),
    (76.4, 17.4),
    (75.6, 16.8),
    (74.4, 16.5),
    (74.2, 15.7),
    (73.7, 15.7),
    (73.3, 16.7),
    (72.9, 18.0),
    (72.7, 19.0),
)

ISLAND_CITY_NORTH_LAT = 19.04
ISLAND_CITY_EAST_LON = 72.875


@dataclass(frozen=True)
class Suggestion:
    code_pack: str
    reason: str
    area_type: str | None = None
    area_type_reason: str | None = None


@cache
def _shape(ring: tuple[tuple[float, float], ...]) -> PreparedGeometry:
    return prep(Polygon(ring))


def suggest(lon: float, lat: float) -> Suggestion:
    point = Point(lon, lat)
    if _shape(GREATER_MUMBAI).contains(point):
        island = lat < ISLAND_CITY_NORTH_LAT and lon < ISLAND_CITY_EAST_LON
        return Suggestion(
            code_pack="dcpr",
            reason="The site looks to be in Greater Mumbai, so DCPR 2034 applies.",
            area_type="island_city" if island else "suburbs",
            area_type_reason=(
                "South of Mahim Creek and Sion, so it looks like the Island City."
                if island
                else "North or east of Mahim Creek and Sion, so it looks like the Suburbs."
            ),
        )
    if _shape(GUJARAT).contains(point):
        return Suggestion("gdcr", "The site looks to be in Gujarat, so GDCR applies.")
    if _shape(MAHARASHTRA).contains(point):
        return Suggestion("udcpr", "The site looks to be in Maharashtra, so UDCPR 2020 applies.")
    return Suggestion(
        "generic",
        "We don't have local building rules for this location yet. Enter your own FSI, height "
        "and setback limits; no local code will be applied.",
    )


# ---------------------------------------------------------------------------------------------
# Statutory coverage registry

CoverageStatus = Literal["available", "planned"]

#: Pack id recorded when no statutory rules cover the site (``generic`` limits are used instead).
NONE: Final = "none"

NOT_COVERED_MESSAGE: Final = (
    "Statutory guidelines for this location aren't in Pingala yet, so designs aren't checked "
    "against local rules."
)


@dataclass(frozen=True)
class Coverage:
    """A code pack and the area it governs."""

    code_pack: str
    title: str
    region: str
    status: CoverageStatus
    outline: tuple[tuple[float, float], ...]


#: Most specific first: Greater Mumbai lies inside the Maharashtra outline.
COVERAGE: tuple[Coverage, ...] = (
    Coverage("dcpr", "Mumbai DCPR 2034", "Greater Mumbai", "available", GREATER_MUMBAI),
    Coverage(
        "udcpr",
        "Maharashtra UDCPR 2020",
        "Maharashtra outside Greater Mumbai",
        "planned",
        MAHARASHTRA,
    ),
    Coverage("gdcr", "Gujarat GDCR", "Gujarat", "planned", GUJARAT),
)


@dataclass(frozen=True)
class Jurisdiction:
    """Statutory rules resolved for a location: ``code_pack`` is a pack id or ``"none"``."""

    code_pack: str
    covered: bool
    region: str | None
    message: str
    planned: Coverage | None = None

    def to_api(self) -> dict[str, Any]:
        planned = self.planned
        return {
            "code_pack": self.code_pack,
            "covered": self.covered,
            "region": self.region,
            "message": self.message,
            "planned": None
            if planned is None
            else {
                "code_pack": planned.code_pack,
                "title": planned.title,
                "region": planned.region,
                "status": "planned",
            },
        }


def resolve(lon: float, lat: float, available: Iterable[str] | None = None) -> Jurisdiction:
    """Statutory coverage at a point. ``available`` (pack ids that really have rules, from the
    catalogue) overrides the registry status, so a pack is never claimed without its rules."""
    usable_ids = set(available) if available is not None else None
    point = Point(lon, lat)
    for entry in COVERAGE:
        if not _shape(entry.outline).contains(point):
            continue
        usable = (
            entry.code_pack in usable_ids if usable_ids is not None else entry.status == "available"
        )
        if usable:
            return Jurisdiction(
                entry.code_pack,
                True,
                entry.region,
                f"The site looks to be in {entry.region}, so {entry.title} applies.",
            )
        return Jurisdiction(NONE, False, entry.region, NOT_COVERED_MESSAGE, planned=entry)
    return Jurisdiction(NONE, False, None, NOT_COVERED_MESSAGE)
