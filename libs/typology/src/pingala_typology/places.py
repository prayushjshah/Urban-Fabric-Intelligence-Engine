"""Where an area is: country, region, Koppen climate and the broad climate group used by profiles.

The Data Hub's own table (``pingala_datahub.precedents.CITY_INFO``) wins when it knows the city;
this module adds the Urban OpenGen / R&D cities it does not list yet (general-reference Koppen
classes, recorded as ``climate_source="typology:places"``). Unknown city -> ``unknown`` group, never a
guess.
"""

from __future__ import annotations

from typing import Final

#: city (lower case) -> (ISO country, region, Koppen). Only cities missing from the Data Hub table.
EXTRA_CITY_INFO: Final[dict[str, tuple[str, str, str]]] = {
    "abidjan": ("CI", "africa", "Am"),
    "addis ababa": ("ET", "africa", "Cwb"),
    "adelaide": ("AU", "oceania", "Csa"),
    "alexandria": ("EG", "africa", "BWh"),
    "athens": ("GR", "europe", "Csa"),
    "auckland": ("NZ", "oceania", "Cfb"),
    "belo horizonte": ("BR", "latin_america", "Cwa"),
    "bogota": ("CO", "latin_america", "Cfb"),
    "caracas": ("VE", "latin_america", "Aw"),
    "dar es salaam": ("TZ", "africa", "Aw"),
    "dhaka": ("BD", "south_asia", "Aw"),
    "jakarta": ("ID", "southeast_asia", "Am"),
    "johannesburg": ("ZA", "africa", "Cwb"),
    "karachi": ("PK", "south_asia", "BWh"),
    "lima callao": ("PE", "latin_america", "BWh"),
    "lima-callao": ("PE", "latin_america", "BWh"),
    "manila": ("PH", "southeast_asia", "Aw"),
    "osaka": ("JP", "east_asia", "Cfa"),
    "porto alegre": ("BR", "latin_america", "Cfa"),
    "sao paulo": ("BR", "latin_america", "Cfa"),
    "shanghai": ("CN", "east_asia", "Cfa"),
    "rotterdam": ("NL", "europe", "Cfb"),
}

CLIMATE_GROUPS: Final = (
    "hot_humid",
    "hot_dry",
    "subtropical_humid",
    "mediterranean",
    "temperate_oceanic",
    "cold",
    "unknown",
)


def climate_group(koppen: str | None) -> str:
    """Koppen class -> broad group: A hot_humid; BWh/BSh hot_dry; BWk/BSk, D, E cold;
    Cfa/Cw* subtropical_humid; Cs* mediterranean; Cfb/Cfc temperate_oceanic."""
    k = (koppen or "").strip()
    if not k:
        return "unknown"
    if k[0] == "A":
        return "hot_humid"
    if k[0] == "B":
        return "hot_dry" if k.endswith("h") else "cold"
    if k[0] in "DE":
        return "cold"
    if k[0] == "C":
        if k.startswith("Cs"):
            return "mediterranean"
        if k in ("Cfb", "Cfc"):
            return "temperate_oceanic"
        return "subtropical_humid"
    return "unknown"


def city_info(city: str) -> tuple[str, str, str, str] | None:
    """``(country, region, koppen, climate_source)`` for a city name, or ``None``."""
    name = city.strip().lower().replace("_", " ")
    try:
        from pingala_datahub.precedents import CITY_INFO

        if name in CITY_INFO:
            country, region, koppen = CITY_INFO[name]
            return country, region, koppen, "datahub:precedents.CITY_INFO"
    except ImportError:  # the Data Hub is optional for this package
        pass
    if name in EXTRA_CITY_INFO:
        country, region, koppen = EXTRA_CITY_INFO[name]
        return country, region, koppen, "typology:places"
    return None
