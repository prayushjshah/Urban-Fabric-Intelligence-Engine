"""Drawing-unit detection by extents (research R8: m / ft / mm / cm, confirmed by the user).

Only used for CAD drawings that declare no unit. Metres always win when the site already fits the
supported 0.5-50 ha range; otherwise the first unit (feet, then millimetres, then centimetres) that
brings the area into range is suggested. The guess is reported as a ``unit_converted`` repair so the
designer confirms it (and can override ``units`` in the confirm step).
"""

from __future__ import annotations

from pingala_site.problems import MAX_HA, MIN_HA
from pingala_site.readers.base import UNIT_FACTORS

GUESS_ORDER: tuple[str, ...] = ("m", "ft", "mm", "cm")


def fits(area_m2: float) -> bool:
    return MIN_HA <= area_m2 / 10_000 <= MAX_HA


def guess_unit(raw_area: float) -> str | None:
    """The unit that makes ``raw_area`` (drawing units²) a supported site size, or ``None``."""
    for unit in GUESS_ORDER:
        if fits(raw_area * UNIT_FACTORS[unit] ** 2):
            return unit
    return None
