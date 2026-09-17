"""Code-pack catalogue (T108) over ``libs/codepacks``, plus the always-available generic pack
(T106).

Only packs that have rule files are offered, so the designer is never shown a code the engine
cannot apply. ``generic`` has no rules: it applies the designer's own limits only and says so.
"""

from __future__ import annotations

import logging
from typing import Any, Final

from pingala_codepacks import pack_inputs, packs
from pingala_codepacks.evaluator import PackError, manifest
from pingala_common.errors import PingalaError

from pingala_site.problems import invalid

log = logging.getLogger("pingala.site.catalogue")

#: Pack ids the UPS schema (SiteContext.code_pack.id, Provenance.code_ref.pack) accepts.
SCHEMA_PACK_IDS: Final = ("dcpr", "udcpr", "gdcr", "generic")
GENERIC_ID: Final = "generic"
GENERIC_LABEL: Final = "No local code applied"

GENERIC: Final[dict[str, Any]] = {
    "id": GENERIC_ID,
    "title": "Generic limits (no local code applied)",
    "version": "1.0.0",
    "jurisdiction": "Anywhere without a supported local code",
    "label": GENERIC_LABEL,
    "description": "Only the FSI, height, coverage, setback and parking limits you enter are used.",
    "required_inputs": [],
    "inputs": [],
}

#: Inputs the site processor fills in itself when the designer hasn't given them.
SITE_DERIVED: Final[dict[str, str]] = {
    "plot_width_m": "Measured from the site boundary (short side of its bounding rectangle).",
    "plot_depth_m": "Measured from the site boundary (long side of its bounding rectangle).",
    "plot_area_m2": "Measured from the confirmed site boundary.",
    "road_width_m": "Taken from the widest adjacent road you added.",
}


def describe_inputs(pack: str) -> list[dict[str, Any]]:
    described = []
    for name, spec in pack_inputs(pack).items():
        item: dict[str, Any] = {"name": name, "description": spec.get("description", name)}
        for key in ("type", "enum", "labels"):
            if key in spec:
                item[key] = spec[key]
        if name in SITE_DERIVED:
            item["derived_from_site"] = SITE_DERIVED[name]
        described.append(item)
    return described


def pack_summary(pack: str) -> dict[str, Any]:
    if pack == GENERIC_ID:
        return dict(GENERIC)
    info = manifest(pack)
    inputs = describe_inputs(pack)
    summary: dict[str, Any] = {
        "id": pack,
        "title": str(info.get("title", pack.upper())),
        "version": str(info.get("version", "unversioned")),
        "jurisdiction": str(info.get("jurisdiction", "")),
        "required_inputs": [i["name"] for i in inputs],
        "inputs": inputs,
    }
    if info.get("authority"):
        summary["authority"] = str(info["authority"])
    disclaimer = (info.get("source") or {}).get("disclaimer")
    if disclaimer:
        summary["disclaimer"] = " ".join(str(disclaimer).split())
    return summary


def available() -> list[dict[str, Any]]:
    listed = []
    for pack in packs():
        if pack not in SCHEMA_PACK_IDS or pack == GENERIC_ID:
            continue
        try:
            listed.append(pack_summary(pack))
        except (PackError, OSError, ValueError) as exc:  # a pack being edited must not hide others
            log.warning("code pack %s skipped: %s", pack, exc)
    listed.append(dict(GENERIC))
    return listed


def require_pack(pack: str) -> dict[str, Any]:
    """The summary of an applicable pack, or a plain-language ``VALIDATION_FAILED``."""
    options = available()
    for summary in options:
        if summary["id"] == pack:
            return summary
    names = "; ".join(f"{o['title']} ({o['id']})" for o in options)
    if pack in SCHEMA_PACK_IDS:
        message = (
            f"The {pack.upper()} rules aren't available yet. Choose one of: {names}. With the "
            "generic option you enter your own limits."
        )
    else:
        message = f"We don't have building rules called '{pack}'. Choose one of: {names}."
    raise invalid(message)


def load_error(pack: str, exc: Exception) -> PingalaError:
    return PingalaError(
        "INTERNAL",
        f"The {pack.upper()} rules couldn't be loaded right now. Try again shortly, or use the "
        "generic option with your own limits.",
        retryable=True,
        detail=str(exc)[:300],
    )
