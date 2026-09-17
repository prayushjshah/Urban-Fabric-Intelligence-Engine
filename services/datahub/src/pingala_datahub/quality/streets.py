"""Street checks: estimated widths and implausible widths for the street class."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from pingala_datahub.quality.base import FlagSpec, item_view

#: Plausible right-of-way band (metres) per OSM highway class; outside it the width is an outlier.
WIDTH_BANDS_M: dict[str, tuple[float, float]] = {
    "motorway": (15.0, 80.0),
    "trunk": (12.0, 70.0),
    "primary": (9.0, 60.0),
    "secondary": (7.0, 45.0),
    "tertiary": (6.0, 36.0),
    "unclassified": (3.0, 24.0),
    "residential": (3.0, 24.0),
    "road": (3.0, 30.0),
    "living_street": (2.5, 15.0),
    "service": (2.5, 15.0),
    "pedestrian": (2.0, 30.0),
    "busway": (3.0, 20.0),
}
PLAIN_CLASS = {
    "motorway": "motorway",
    "trunk": "major road",
    "primary": "main road",
    "secondary": "secondary road",
    "tertiary": "local connector",
    "unclassified": "minor road",
    "residential": "residential street",
    "living_street": "shared street",
    "service": "service lane",
    "pedestrian": "pedestrian street",
    "road": "road",
}


def _fmt(value: float) -> str:
    return f"{float(value):g}"


def _how(source: str, label: str) -> str:
    if source.startswith("estimate:class_default"):
        return f"assumed from the street type ({label})"
    if "lanes" in source:
        return "worked out from the number of lanes"
    if "sidewalk" in source:
        return "measured to the mapped footpaths"
    return "partly assumed (footpaths not mapped)"


def check_streets(items: Iterable[Any]) -> list[FlagSpec]:
    flags: list[FlagSpec] = []
    for raw in items:
        item = item_view(raw)
        attrs = item["attributes"]
        width = attrs.get("width_m")
        if width is None:
            continue
        cls = str(attrs.get("class", "road")).removesuffix("_link")
        label = PLAIN_CLASS.get(cls, cls.replace("_", " "))
        name = f" ({attrs['name']})" if attrs.get("name") else ""
        band = WIDTH_BANDS_M.get(cls)
        if band is not None and not (band[0] <= float(width) <= band[1]):
            flags.append(
                FlagSpec(
                    kind="outlier",
                    severity="warn",
                    layer="streets",
                    item_ref=item["external_ref"],
                    message=(
                        f"Street width {_fmt(width)} m looks unusual for a {label}{name}; "
                        f"typical is {_fmt(band[0])}-{_fmt(band[1])} m. Check the width."
                    ),
                    evidence={
                        "width_m": width,
                        "class": cls,
                        "band_m": list(band),
                        "width_source": attrs.get("width_source"),
                    },
                )
            )
        if attrs.get("width_estimated") and attrs.get("analysis", True):
            source = str(attrs.get("width_source", ""))
            flags.append(
                FlagSpec(
                    kind="estimated",
                    severity="info",
                    layer="streets",
                    item_ref=item["external_ref"],
                    message=(
                        f"Street width {_fmt(width)} m{name} is {_how(source, label)}, "
                        "not measured."
                    ),
                    evidence={
                        "width_m": width,
                        "method": source,
                        "estimation": item.get("estimation"),
                    },
                )
            )
    return flags
