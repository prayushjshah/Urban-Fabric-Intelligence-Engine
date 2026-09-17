"""Plain-language Problems raised by the site processor.

Constitution I: every message says what happened and what to do next.
"""

from __future__ import annotations

from pingala_common.errors import PingalaError

MIN_HA, MAX_HA = 0.5, 50.0

SUPPORTED_FORMATS_TEXT = "DXF, DWG, 3DM, KML or GeoJSON"


def unreadable(detail: str, hint: str = "") -> PingalaError:
    """``BOUNDARY_UNREADABLE`` with a next step the designer can take."""
    return PingalaError(
        "BOUNDARY_UNREADABLE",
        "We couldn't read a site boundary from this file. "
        + (
            hint
            or "Export the boundary as a single closed polyline (DXF) or polygon (GeoJSON/KML) "
            "and try again."
        ),
        detail=detail[:500],
    )


def invalid(message: str, detail: str | None = None) -> PingalaError:
    return PingalaError("VALIDATION_FAILED", message, detail=detail[:500] if detail else None)


def out_of_range(size_ha: float) -> PingalaError:
    if size_ha < MIN_HA:
        advice = (
            "Draw a larger boundary, or check the drawing units (a drawing in metres read as "
            "millimetres looks tiny)."
        )
    else:
        advice = (
            "Pick a sub-area of up to 50 ha (for example one phase or one district block) and "
            "upload that, or check the drawing units."
        )
    return PingalaError(
        "SITE_OUT_OF_RANGE",
        f"This site is {size_ha:,.2f} ha. Pingala works with sites between 0.5 and 50 ha. {advice}",
        detail=f"area_ha={size_ha}",
    )
