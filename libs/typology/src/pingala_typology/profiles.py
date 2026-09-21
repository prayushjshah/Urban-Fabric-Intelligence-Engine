"""Typology profiles: distributions per typology x (all | climate group | region), with cards.

Which rows count:

- vector blocks (Data Hub areas): not slivers, at least 2 buildings; truncated ``edge`` blocks
  count for every block metric except block size (``block_area_m2`` uses whole blocks only);
- plots: plots of those blocks with a building, not touching the area edge (``cut_m`` = 0) and not
  land-locked; plot label = the plot's own typology;
- OpenGen blocks: kept apart in ``coarse_opengen`` (coverage, block size, footprint size, gaps,
  continuity) and never mixed into setbacks;
- CEPT case studies: kept apart in ``cept`` (published ranges, ids, cities).

A group is written when it has at least ``MIN_BLOCKS`` vector blocks or ``MIN_PLOTS`` plots (the
``all`` group always, when anything exists). Numbers are median and IQR (25th-75th percentile).
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Iterable, Mapping
from typing import Any, Final

import numpy as np

from pingala_typology import cept as cept_mod
from pingala_typology.classify import LABELS
from pingala_typology.extract import EXTRACTION_VERSION

MIN_BLOCKS: Final = 3
MIN_PLOTS: Final = 10
CARD_MAX_TOKENS: Final = 60
PROFILE_TYPOLOGIES: Final = tuple(t for t in LABELS if t != "open_or_undeveloped")

PLOT_METRICS: Final = {
    "setback_front_m": "setback_front_m",
    "setback_side_m": "setback_side_min_m",
    "setback_side_wide_m": "setback_side_max_m",
    "setback_rear_m": "setback_rear_m",
    "gap_m": "gap_to_neighbour_m",
    "coverage": "coverage",
    "plot_area_m2": "area_m2",
    "frontage_m": "frontage_m",
    "plot_depth_m": "depth_m",
    "building_depth_m": "building_depth_m",
    "building_width_m": "building_width_m",
    "height_m": "height_m",
    "floors": "floors",
    "far": "far",
    "far_official": "far_official",
}
BLOCK_METRICS: Final = {
    "block_coverage": "coverage",
    "block_far": "far",
    "frontage_continuity": "frontage_continuity",
    "block_gap_m": "gap_median_m",
    "interior_open_share": "interior_open_share",
    "courtyard_share": "courtyard_share",
    "footprint_m2": "footprint_median_m2",
    "block_height_m": "height_median_m",
    "height_cv": "height_cv",
}
COARSE_METRICS: Final = {
    "coverage": "coverage",
    "block_area_m2": "area_m2",
    "footprint_m2": "footprint_median_m2",
    "gap_m": "gap_median_m",
    "frontage_continuity": "frontage_continuity",
    "height_m": "height_median_m",
}


def estimate_tokens(text: str) -> int:
    return math.ceil(len(text) / 4)


def dist(values: Iterable[Any]) -> dict[str, float | int] | None:
    v = [float(x) for x in values if x is not None and not (isinstance(x, float) and math.isnan(x))]
    if not v:
        return None
    q = np.percentile(np.asarray(v), [25, 50, 75])
    digits = 3 if max(abs(x) for x in v) <= 2 else 2
    return {
        "median": round(float(q[1]), digits),
        "q25": round(float(q[0]), digits),
        "q75": round(float(q[2]), digits),
        "n": len(v),
    }


def _groups(row: Mapping[str, Any]) -> list[tuple[str, str]]:
    out = [("all", "all")]
    if row.get("climate_group") and row["climate_group"] != "unknown":
        out.append(("climate", str(row["climate_group"])))
    if row.get("region"):
        out.append(("region", str(row["region"])))
    return out


def block_counts(row: Mapping[str, Any]) -> bool:
    return (not row.get("sliver")) and (row.get("building_count") or 0) >= 2


def plot_counts(row: Mapping[str, Any], good_blocks: set[str]) -> bool:
    return (
        row["block_id"] in good_blocks
        and (row.get("building_count") or 0) > 0
        and not row.get("cut_m")
        and not row.get("landlocked")
    )


def _fmt(v: float | None, pct: bool = False, digits: int = 1) -> str | None:
    if v is None:
        return None
    if pct:
        return f"{round(100 * v)}%"
    return f"{v:.{digits}f}".rstrip("0").rstrip(".") if digits else f"{round(v)}"


def card(profile: Mapping[str, Any]) -> str:
    """<= 60-token line for prompts: medians only, most design-relevant first."""
    m = profile["metrics"]
    b = profile["block_metrics"]

    def med(src: Mapping[str, Any], key: str) -> float | None:
        d = src.get(key)
        return d["median"] if d else None

    group = profile["group"]
    where = "" if group["kind"] == "all" else f" [{group['value']}]"
    n = f"n={profile['n_blocks']}b/{profile['n_plots']}p"
    parts = []
    sb = [med(m, k) for k in ("setback_front_m", "setback_side_m", "setback_rear_m")]
    if any(x is not None for x in sb):
        parts.append("setback F/S/R " + "/".join(_fmt(x) or "?" for x in sb) + "m")
    for label, src, key, pct, dg in (
        ("gap", m, "gap_m", False, 1),
        ("cov", m, "coverage", True, 0),
        ("plot", m, "plot_area_m2", False, 0),
        ("depth", m, "building_depth_m", False, 0),
        ("h", m, "height_m", False, 0),
        ("FAR", m, "far", False, 1),
        ("wall", b, "frontage_continuity", True, 0),
    ):
        v = med(src, key)
        if v is not None:
            text = _fmt(v, pct, dg)
            parts.append(
                f"{label} {text}{'m' if label in ('gap', 'depth', 'h') else ''}"
                f"{'m2' if label == 'plot' else ''}"
            )
    court = profile.get("courtyard_share")
    if court is not None:
        parts.append(f"court {round(100 * court)}%")
    if not parts and profile.get("coarse_opengen"):
        c = profile["coarse_opengen"]
        cov = med(c, "coverage")
        gap = med(c, "gap_m")
        parts.append(
            "coarse: "
            + ", ".join(
                x
                for x in (
                    f"cov {_fmt(cov, True)}" if cov is not None else None,
                    f"gap {_fmt(gap)}m" if gap is not None else None,
                )
                if x
            )
        )
    if not parts and profile.get("cept"):
        parts.append(f"CEPT cases {profile['cept']['n']}")
    text = f"{LABELS[profile['typology']]}{where} {n}: " + ", ".join(parts)
    while estimate_tokens(text) > CARD_MAX_TOKENS and parts:
        parts.pop()
        text = f"{LABELS[profile['typology']]}{where} {n}: " + ", ".join(parts)
    return text


def build_profiles(
    blocks: list[Mapping[str, Any]],
    plots: list[Mapping[str, Any]],
    opengen: list[Mapping[str, Any]] | None = None,
    cept: list[Mapping[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Profiles sorted by id; deterministic for the same rows."""
    opengen = opengen or []
    cept = cept or []
    good = [b for b in blocks if block_counts(b)]
    good_ids = {b["block_id"] for b in good}
    by_key_b: dict[tuple[str, str, str], list[Mapping[str, Any]]] = {}
    for b in good:
        for g in _groups(b):
            by_key_b.setdefault((b["typology"], *g), []).append(b)
    by_key_p: dict[tuple[str, str, str], list[Mapping[str, Any]]] = {}
    for p in plots:
        if plot_counts(p, good_ids):
            for g in _groups(p):
                by_key_p.setdefault((p["typology"], *g), []).append(p)
    by_key_o: dict[tuple[str, str, str], list[Mapping[str, Any]]] = {}
    for o in opengen:
        if (o.get("building_count") or 0) >= 2:
            for g in _groups(o):
                by_key_o.setdefault((o["typology"], *g), []).append(o)
    by_key_c: dict[tuple[str, str, str], list[Mapping[str, Any]]] = {}
    for c in cept:
        if not c.get("typology"):
            continue  # CEPT 'other': kept in the dataset, not profiled
        for g in _groups(c):
            by_key_c.setdefault((c["typology"], *g), []).append(c)

    keys = sorted(set(by_key_b) | set(by_key_p) | set(by_key_o) | set(by_key_c))
    out = []
    for key in keys:
        typ, kind, value = key
        if typ not in PROFILE_TYPOLOGIES:
            continue
        bl = by_key_b.get(key, [])
        pl = by_key_p.get(key, [])
        og = by_key_o.get(key, [])
        cp = by_key_c.get(key, [])
        enough = len(bl) >= MIN_BLOCKS or len(pl) >= MIN_PLOTS
        if kind != "all" and not enough and len(og) < MIN_BLOCKS * 10 and len(cp) < 2:
            continue
        metrics = {k: d for k, col in PLOT_METRICS.items() if (d := dist(p.get(col) for p in pl))}
        bmetrics = {k: d for k, col in BLOCK_METRICS.items() if (d := dist(b.get(col) for b in bl))}
        whole = dist(b.get("area_m2") for b in bl if not b.get("edge"))
        if whole:
            bmetrics["block_area_m2"] = whole
        courtyard = (
            round(sum(1 for b in bl if (b.get("courtyard_count") or 0) > 0) / len(bl), 3)
            if bl
            else None
        )
        official = sum(1 for p in pl if str(p.get("plot_origin", "")).startswith("official"))
        examples = [
            b["block_id"]
            for b in sorted(
                bl, key=lambda b: (-(b.get("typology_confidence") or 0), b["block_id"])
            )[:3]
        ]
        profile: dict[str, Any] = {
            "id": f"typ:{typ}:{kind}" + ("" if kind == "all" else f":{value}"),
            "typology": typ,
            "label": LABELS[typ],
            "group": {"kind": kind, "value": value},
            "n_blocks": len(bl),
            "n_plots": len(pl),
            "n_areas": len({b["area_key"] for b in bl}),
            "cities": sorted({str(b["city"]) for b in bl})[:12],
            "metrics": metrics,
            "block_metrics": bmetrics,
            "courtyard_share": courtyard,
            "plots_official": official,
            "plots_inferred": len(pl) - official,
            "source_mix": {
                "datahub_blocks": len(bl),
                "official_lot_plots": official,
                "inferred_plots": len(pl) - official,
                "opengen_blocks": len(og),
                "cept_cases": len(cp),
            },
            "data_status_mix": dict(
                sorted(Counter(str(r.get("data_status")) for r in [*bl, *og, *cp]).items())
            ),
            "treated_as_validated": any(r.get("treated_as_validated") for r in [*bl, *og]),
            "licence_refs": sorted(
                {ref for r in [*bl, *og, *cp] for ref in (r.get("licence_refs") or [])}
            ),
            "examples": examples,
            "extraction_version": EXTRACTION_VERSION,
        }
        if og:
            coarse = {
                k: d for k, col in COARSE_METRICS.items() if (d := dist(o.get(col) for o in og))
            }
            coarse["n_blocks"] = len(og)
            coarse["cities"] = sorted({str(o["city"]) for o in og})
            coarse["precision"] = "coarse"
            profile["coarse_opengen"] = coarse
        if cp:
            ranges = {}
            for field in cept_mod.RANGE_FIELDS:
                vals = [c[field] for c in cp if isinstance(c.get(field), list)]
                if vals:
                    ranges[field] = [min(v[0] for v in vals), max(v[1] for v in vals)]
            profile["cept"] = {
                "n": len(cp),
                "ids": [c["id"] for c in cp][:10],
                "cities": sorted({str(c["city"]) for c in cp}),
                "ranges": ranges,
            }
        profile["card"] = card(profile)
        out.append(profile)
    return sorted(out, key=lambda p: p["id"])


# ------------------------------------------------------------------------------ kernel snapshot

#: plot / block metrics the geometry kernel designs with (``pingala_kernel.typology``)
KERNEL_PLOT_METRICS: Final = (
    "setback_front_m",
    "setback_side_m",
    "setback_rear_m",
    "gap_m",
    "coverage",
    "building_depth_m",
    "building_width_m",
    "height_m",
    "floors",
    "far",
    "plot_area_m2",
    "frontage_m",
    "plot_depth_m",
)
KERNEL_BLOCK_METRICS: Final = (
    "frontage_continuity",
    "courtyard_share",
    "block_coverage",
    "interior_open_share",
    "block_area_m2",
)
KERNEL_GROUPS: Final = ("all", "climate")


def kernel_snapshot(
    profiles: Iterable[Mapping[str, Any]], manifest: Mapping[str, Any] | None = None
) -> dict[str, Any]:
    """The compact, committed copy of the profiles the geometry kernel designs with.

    The kernel is pure (no I/O beyond its own package data), so it cannot read the dataset on
    disk; this snapshot carries, per typology x (``all`` | climate group), ``[q25, median, q75]``
    of the plot metrics it uses (setbacks, gaps, coverage, depths, frontage, heights, FAR) and the
    block metrics (frontage continuity, courtyard share, ...), the sample counts, and the
    dataset's provenance (build date, extraction version, data status mix, licence references).
    Deterministic: same profiles -> byte-identical JSON.
    """
    manifest = manifest or {}
    out: dict[str, dict[str, Any]] = {}
    licences: set[str] = set()
    for p in sorted(profiles, key=lambda p: p["id"]):
        kind, value = p["group"]["kind"], p["group"]["value"]
        if kind not in KERNEL_GROUPS:
            continue
        values: dict[str, Any] = {"n_blocks": p["n_blocks"], "n_plots": p["n_plots"]}
        for key in KERNEL_PLOT_METRICS:
            d = (p.get("metrics") or {}).get(key)
            if d:
                values[key] = [d["q25"], d["median"], d["q75"]]
        for key in KERNEL_BLOCK_METRICS:
            d = (p.get("block_metrics") or {}).get(key)
            if d:
                values[key] = [d["q25"], d["median"], d["q75"]]
        if p.get("courtyard_share") is not None:
            values["courtyard_block_share"] = p["courtyard_share"]
        licences |= set(p.get("licence_refs") or [])
        out.setdefault(p["typology"], {})[value] = values
    return {
        "dataset": manifest.get("dataset", "pingala-typology"),
        "extraction_version": manifest.get("extraction_version", EXTRACTION_VERSION),
        "built_at": manifest.get("built_at"),
        "data_status": manifest.get("data_status", {}),
        "licence_refs": sorted(licences),
        "note": (
            "Median and IQR ([q25, median, q75]) per block typology, for all places and per "
            "climate group; exported with `pingala typology export-kernel`."
        ),
        "profiles": {t: dict(sorted(g.items())) for t, g in sorted(out.items())},
    }


def snapshot_json(snapshot: Mapping[str, Any]) -> str:
    """Readable JSON for the snapshot: one line per ``[q25, median, q75]`` triple."""
    import json
    import re

    text = json.dumps(snapshot, indent=1)
    return (
        re.sub(
            r"\[\s+(-?[\d.e+-]+),\s+(-?[\d.e+-]+),\s+(-?[\d.e+-]+)\s+\]",
            r"[\1, \2, \3]",
            text,
        )
        + "\n"
    )
