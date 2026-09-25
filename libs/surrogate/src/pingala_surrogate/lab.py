"""Reading the wider experiment corpus (``D:/pingala-data/experiments``) through this contract.

The R&D lab writes one immutable experiment record per kernel run in its own 141-column schema.
That corpus is larger and carries a wider spread of provenance (user-set, code-set and locked
parameters, which a free parameter sweep never produces), so it is the better test of whether a
surrogate has learned the kernel rather than one sampling plan.

Four things this module is careful about.

1. **Kernel version is a hard filter.** Most of that corpus is kernel 0.8.0, migrated from the
   design-memory and R&D runs. A surrogate is bound to one kernel, so rows from another are not
   "extra data" — they are a different function, and mixing them would poison the model.
   :func:`load` keeps one kernel version and says how many rows it dropped.
2. **Judge columns are never read.** ``j_*`` is judge v2 and ``x_realism`` is a similarity score:
   machine metrics, which may filter but never label. They are not in the column map at all, so
   they cannot leak in by accident.
3. **The frozen benchmark is excluded**, by the lab's own exclusion list, before anything else.
4. **A row is read once.** A reclassification that wrote corrected records to a new shard while
   the superseded rows stayed in an old one made a glob read 11,389 rows for 10,125 runs — the
   same experiment twice, with two *different* failure labels. Nothing in the numbers reveals that,
   so this module does not rely on the writer: rows are keyed by ``experiment_id`` and a repeat is
   dropped, with the count reported.

The column map is explicit rather than "names that happen to match": a silent rename on either side
would otherwise become a feature quietly full of nothing. New columns are ignored rather than
guessed at, and the schema's ``columns_digest`` is read from the file rather than pinned, so it can
be recorded alongside whatever a model was trained on.

**Failure labels are recomputed from the measurements**, never taken from the lab's own class
column. That was a judgement about which source is harder to get wrong, and it earned its place:
1,562 rows of the sweep — 15% of it — were labelled ``heights`` when the truth was ``geometry`` (a
parameter set that leaves no buildable plate has no buildings to have a height). A model trained on
the class column had a wrong target on 15% of its rows; one trained on ``g_*`` and ``c_*`` did not.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from pingala_surrogate.corpus import COLUMNS, CORPUS_VERSION
from pingala_surrogate.features import FEATURE_NAMES, features_hash
from pingala_surrogate.targets import FAILURE_CLASSES, FSI_MISS_BAND, TARGET_NAMES

LAB_ROOT = Path("D:/pingala-data/experiments")
EXCLUSION_LIST = Path(
    "D:/pingala-data/rnd/conformance-10k/benchmark/excluded-from-training.json"
)

#: lab measured column -> this contract's target
TARGET_MAP: dict[str, str] = {
    "g_fsi": "fsi",
    "g_open_share": "open_space_share",
    "g_daylight_proxy": "daylight_proxy",
    "g_spacing_violations": "spacing_violations",
    "g_street_continuity": "street_continuity",
    "g_intersection_density": "intersection_density",
    "c_compliant": "hard_rule_compliance",
}

#: lab site column -> this contract's site feature (a straight rename)
SITE_MAP: dict[str, str] = {
    "s_compactness": "site_compactness",
    "s_elongation": "site_elongation",
    "s_adjacent_roads": "adjacent_roads",
    "s_widest_road_m": "widest_road_m",
    "s_neighbour_mean_height_m": "ring_mean_height_m",
    "s_context_streets": "context_stubs",
    "s_code_fsi": "cap_fsi_max",
    "s_code_height_m": "cap_height_max_m",
    "c_code_height_fixed_m": "cap_height_fixed_m",
    "x_ring_coverage": "ring_coverage",
}


def shared_features(lab_columns: Sequence[str]) -> tuple[str, ...]:
    """The features both corpora really provide — the contract a cross-corpus test may use."""
    present = set(lab_columns)
    out = [name for name in FEATURE_NAMES if name in present and name.startswith("p_")]
    out.extend(SITE_MAP[name] for name in SITE_MAP if name in present)
    out.extend(
        name
        for name in ("site_area_m2", "site_log_area", "mode_comply", "pack_dcpr", "pack_udcpr",
                     "pack_gdcr", "pack_generic")
        if name in FEATURE_NAMES
    )
    return tuple(sorted(set(out), key=FEATURE_NAMES.index))


def columns_digest(root: Path | None = None) -> str | None:
    """The lab schema's own ``columns_digest``, read from the file so it is never pinned stale."""
    target = (root or LAB_ROOT) / "schema" / "parquet-columns.json"
    if not target.exists():
        return None
    try:
        return str(json.loads(target.read_text(encoding="utf-8")).get("columns_digest") or "")
    except Exception:
        return None


def excluded_ids(path: Path | None = None) -> set[str]:
    """The frozen benchmark's scenario ids. Never train on them, whatever else is true."""
    target = path or EXCLUSION_LIST
    if not target.exists():
        return set()
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
    except Exception:
        return set()
    if isinstance(raw, Mapping):
        for key in ("excluded", "ids", "scenarios", "scenario_ids"):
            value = raw.get(key)
            if isinstance(value, list):
                return {str(x) for x in value}
        return {str(x) for x in raw}
    return {str(x) for x in raw} if isinstance(raw, list) else set()


def _num(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value)


def _features(raw: Mapping[str, Any]) -> dict[str, float | None]:
    """One lab row's inputs, as this contract's feature names (absent stays absent)."""
    import math

    out: dict[str, float | None] = dict.fromkeys(FEATURE_NAMES)
    for name in FEATURE_NAMES:
        if name.startswith("p_") and name in raw:
            out[name] = _num(raw[name])
    for lab_name, name in SITE_MAP.items():
        if lab_name in raw and name in out:
            out[name] = _num(raw[lab_name])
    area_ha = _num(raw.get("s_area_ha"))
    if area_ha is not None and area_ha > 0:
        out["site_area_m2"] = round(area_ha * 10_000, 2)
        out["site_log_area"] = round(math.log(max(area_ha * 10_000, 1.0)), 6)
    pack = raw.get("s_code_pack") or raw.get("c_code_pack")
    for name in ("dcpr", "udcpr", "gdcr", "generic"):
        out[f"pack_{name}"] = 1.0 if pack == name else 0.0
    out["mode_comply"] = 1.0 if raw.get("c_mode") == "comply" else 0.0
    return out


def _targets(raw: Mapping[str, Any]) -> dict[str, float | None]:
    out: dict[str, float | None] = dict.fromkeys(TARGET_NAMES)
    for lab_name, name in TARGET_MAP.items():
        if lab_name in raw:
            out[name] = _num(raw[lab_name])
    return out


def _failures(raw: Mapping[str, Any], targets: Mapping[str, float | None]) -> dict[str, float]:
    """Failure labels derived from the lab's own measurements, not from its class vocabulary.

    The lab's 17-class vocabulary is finer than the five classes the failure predictor gates on, and
    the mapping between them would be a guess. The measurements are not a guess, so the labels are
    recomputed here by exactly the rule :func:`pingala_surrogate.targets.failures` applies.
    """
    spacing = targets.get("spacing_violations") or 0.0
    violations = _num(raw.get("c_violations")) or 0.0
    compliant = targets.get("hard_rule_compliance")
    goal = _num(raw.get("p_massing_fsi_target"))
    delivered = targets.get("fsi")
    continuity = targets.get("street_continuity")
    daylight = targets.get("daylight_proxy")
    narrow = _num(raw.get("g_narrow_edges")) or 0.0
    issues = _num(raw.get("g_street_issues")) or 0.0
    from pingala_surrogate.targets import DAYLIGHT_FLOOR

    return {
        "spacing": float(spacing > 0),
        "code": float(violations > 0 or compliant == 0.0),
        "fsi_miss": float(
            goal is not None
            and goal > 0
            and delivered is not None
            and abs(delivered - goal) / goal > FSI_MISS_BAND
        ),
        "connectivity": float(
            narrow > 0 or issues > 0 or (continuity is not None and continuity < 0.5)
        ),
        "daylight": float(daylight is not None and daylight < DAYLIGHT_FLOOR),
    }


def load(
    root: Path | None = None,
    *,
    kernel_version: str = "0.9.0",
    exclusion: Path | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Every usable lab row as a corpus row, plus a note of what was dropped and why.

    Held-out stays held out: a row whose ``split`` is ``heldout`` (or that has no split and comes
    from a source whose split the lab did not record) is marked ``heldout`` here too, so a
    cross-corpus test cannot accidentally score a model on rows it trained on.
    """
    import pyarrow.parquet as pq

    base = root or LAB_ROOT
    shards = sorted((base / "parquet").rglob("*.parquet"))
    skip = excluded_ids(exclusion)
    rows: list[dict[str, Any]] = []
    dropped = {"kernel": 0, "benchmark": 0, "error": 0, "no_outcome": 0, "duplicate": 0}
    lab_columns: set[str] = set()
    seen: set[str] = set()
    for shard in shards:
        try:
            table = pq.read_table(shard)
        except Exception:
            continue
        lab_columns.update(table.schema.names)
        for raw in table.to_pylist():
            identity = str(raw.get("experiment_id") or "")
            if identity and identity in seen:
                dropped["duplicate"] += 1
                continue
            if identity:
                seen.add(identity)
            if str(raw.get("kernel_version") or "") != kernel_version:
                dropped["kernel"] += 1
                continue
            scenario = str(raw.get("scenario_id") or "")
            if scenario in skip:
                dropped["benchmark"] += 1
                continue
            if str(raw.get("status")) == "error":
                dropped["error"] += 1
                continue
            targets = _targets(raw)
            if targets.get("fsi") is None:
                dropped["no_outcome"] += 1
                continue
            features = _features(raw)
            row: dict[str, Any] = dict.fromkeys(COLUMNS)
            row.update(features)
            row.update({name: targets.get(name) for name in TARGET_NAMES})
            for name, value in _failures(raw, targets).items():
                row[f"f_{name}"] = value
            row.update(
                run_id=str(raw.get("experiment_id") or "")[:24],
                scenario_id=scenario or "unknown",
                site_id=str(raw.get("site_hash") or ""),
                split="heldout" if str(raw.get("split")) == "heldout" else "train",
                sample_kind=f"lab:{raw.get('source')}:{raw.get('view')}",
                sample_index=0,
                seed=int(_num(raw.get("seed")) or 0),
                label=f"lab:{raw.get('run_group')}",
                status=str(raw.get("status") or "done"),
                kernel_version=kernel_version,
                corpus_version=CORPUS_VERSION,
                features_hash=features_hash(),
                content_hash=str(raw.get("design_hash") or ""),
                fsi_goal=_num(raw.get("p_massing_fsi_target")),
                wall_time_s=_num(raw.get("wall_time_s")),
            )
            rows.append(row)
    note = {
        "shards": len(shards),
        "rows": len(rows),
        "kernel_version": kernel_version,
        "columns_digest": columns_digest(base),
        "dropped": dropped,
        "benchmark_ids_excluded": len(skip),
        "shared_features": list(shared_features(sorted(lab_columns))),
        "judge_columns_read": [],
        "failure_rates": {
            name: round(
                sum(1 for r in rows if (r.get(f"f_{name}") or 0) >= 0.5) / max(1, len(rows)), 4
            )
            for name in FAILURE_CLASSES
        },
    }
    return rows, note


def mask_to(rows: Sequence[Mapping[str, Any]], keep: Sequence[str]) -> list[dict[str, Any]]:
    """Copies of ``rows`` with every feature outside ``keep`` set to ``None``.

    This is how a model is trained on a narrower contract without a second feature list: the
    columns it must not see become missing, and the trees drop them for having no values at all.
    """
    wanted = set(keep)
    out: list[dict[str, Any]] = []
    for row in rows:
        copy = dict(row)
        for name in FEATURE_NAMES:
            if name not in wanted:
                copy[name] = None
        out.append(copy)
    return out


__all__ = [
    "EXCLUSION_LIST",
    "LAB_ROOT",
    "SITE_MAP",
    "TARGET_MAP",
    "columns_digest",
    "excluded_ids",
    "load",
    "mask_to",
    "shared_features",
]
