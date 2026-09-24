"""Where the corpus rows come from: a deterministic sampling plan over the intent parameters.

Three families, because a surrogate is needed in three places at once:

1. ``gene_lhs`` — a Latin hypercube over the **optimiser's own genes**
   (:data:`pingala_generator.optimiser.GENES`). This is the space the search actually walks, so
   the surrogate must be accurate there above all.
2. ``wide_sobol`` — a scrambled Sobol sequence over a **wider knob set** (:data:`WIDE_KNOBS`),
   roughly 22 parameters including ones the optimiser does not move: street widths, setbacks,
   use shares, connectivity, tree cover. Without these the surrogate would only know a slice of
   the kernel and would be wrong the moment a designer edits something by hand.
3. ``perturb`` — one knob at a time at ±5% and ±10% around the intent as briefed, which gives
   Δmetric/Δparameter per design: the response surface the consultants asked for.

Plus ``briefed``: the intent exactly as the brief was read, one row per scenario, the anchor.

Every sample is a pure function of ``(scenario_id, master seed, family, index)``, so the same plan
is produced on every machine and a crashed shard resumes identically.
"""

from __future__ import annotations

import copy
import hashlib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

Family = Literal["briefed", "gene_lhs", "wide_sobol", "perturb"]
_FIXED_SOURCES = frozenset({"user", "code"})


@dataclass(frozen=True)
class Knob:
    """One intent parameter a sample moves. ``factor`` multiplies, ``shift`` adds."""

    path: str
    mode: Literal["factor", "shift"]
    low: float
    high: float
    lo: float
    hi: float
    digits: int = 3


#: The wider knob set: the optimiser's genes plus the parameters a designer edits by hand.
WIDE_KNOBS: tuple[Knob, ...] = (
    Knob("/blocks/size_max", "factor", 0.6, 1.6, 200, 40_000, 0),
    Knob("/blocks/size_min", "factor", 0.6, 1.6, 200, 40_000, 0),
    Knob("/blocks/shape_irregularity", "shift", -0.25, 0.25, 0.0, 1.0),
    Knob("/blocks/parcel_frontage", "factor", 0.7, 1.4, 4, 200, 1),
    Knob("/blocks/parcel_depth", "factor", 0.7, 1.4, 6, 120, 1),
    Knob("/blocks/courtyard_presence", "shift", -0.35, 0.35, 0.0, 1.0),
    Knob("/massing/fsi_target", "factor", 0.6, 1.8, 0.1, 12.0, 2),
    Knob("/massing/ground_coverage", "factor", 0.7, 1.35, 0.05, 0.95),
    Knob("/massing/height_mean", "factor", 0.65, 1.5, 3, 300, 1),
    Knob("/massing/height_max", "factor", 0.7, 1.6, 3, 300, 1),
    Knob("/massing/height_variance", "factor", 0.5, 2.0, 0.0, 60.0, 1),
    Knob("/massing/building_depth", "factor", 0.7, 1.4, 6, 40, 1),
    Knob("/network/organicness", "shift", -0.4, 0.4, 0.0, 1.0),
    Knob("/network/connectivity_index", "shift", -0.3, 0.3, 0.05, 1.0),
    Knob("/network/intersection_spacing", "factor", 0.6, 1.6, 20, 400, 1),
    Knob("/network/block_perimeter_max", "factor", 0.7, 1.5, 80, 1600, 1),
    Knob("/network/row_width_by_level/local", "factor", 0.7, 1.5, 3, 60, 1),
    Knob("/network/row_width_by_level/lane", "factor", 0.7, 1.5, 3, 40, 1),
    Knob("/open_space/ratio", "factor", 0.5, 1.8, 0.0, 0.6),
    Knob("/open_space/tree_cover_target", "factor", 0.5, 2.0, 0.0, 0.8),
    Knob("/street_edge/setback", "factor", 0.5, 2.0, 0.0, 30.0, 1),
    Knob("/street_edge/wall_continuity", "shift", -0.3, 0.3, 0.0, 1.0),
    Knob("/uses/shares/commercial", "shift", -0.15, 0.25, 0.0, 1.0),
)

#: The parameters the ±5% / ±10% perturbation family walks, in order.
PERTURB_PATHS: tuple[str, ...] = (
    "/massing/height_mean",
    "/massing/fsi_target",
    "/massing/ground_coverage",
    "/street_edge/setback",
    "/network/row_width_by_level/local",
    "/blocks/size_max",
    "/blocks/parcel_depth",
    "/open_space/ratio",
)
PERTURB_STEPS: tuple[float, ...] = (0.95, 1.05, 0.90, 1.10)

KNOB_BY_PATH = {k.path: k for k in WIDE_KNOBS}


@dataclass(frozen=True)
class Sample:
    """One planned kernel run: which family, which knob settings, which seed."""

    family: Family
    index: int
    seed: int
    #: ``gene_lhs``: gene -> u in [0,1]. ``wide_sobol``: knob path -> u.
    #: ``perturb``: path -> factor.
    settings: dict[str, float]

    def key(self) -> str:
        raw = f"{self.family}:{self.index}:{self.seed}:{sorted(self.settings.items())}"
        return hashlib.sha256(raw.encode()).hexdigest()[:16]


#: Seeds stay inside signed 64-bit, because a corpus row is stored in Parquet as an int64.
SEED_SPACE = 2**62


def scenario_seed(scenario_id: str, master_seed: int) -> int:
    raw = f"{master_seed}:{scenario_id}".encode()
    return int.from_bytes(hashlib.sha256(raw).digest()[:8], "big") % SEED_SPACE


def plan(
    scenario_id: str,
    gene_names: Sequence[str],
    *,
    master_seed: int = 0x5A19,
    n_gene: int = 10,
    n_wide: int = 10,
    n_perturb: int | None = None,
) -> list[Sample]:
    """The full plan for one scenario: briefed, gene hypercube, wide Sobol, perturbations."""
    import warnings

    import numpy as np
    from scipy.stats import qmc

    base = scenario_seed(scenario_id, master_seed)
    rng_seed = base % (2**32)
    out: list[Sample] = [Sample("briefed", 0, base, {})]
    if gene_names and n_gene > 0:
        lhs = qmc.LatinHypercube(d=len(gene_names), seed=rng_seed).random(n_gene)
        for i, point in enumerate(lhs):
            out.append(
                Sample(
                    "gene_lhs",
                    i,
                    (base + 1 + i) % SEED_SPACE,
                    {name: round(float(u), 6) for name, u in zip(gene_names, point, strict=True)},
                )
            )
    if n_wide > 0:
        engine = qmc.Sobol(d=len(WIDE_KNOBS), scramble=True, seed=rng_seed ^ 0x9E37)
        # a non-power-of-2 draw is fine here: we want coverage, not Sobol balance
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)
            sobol = engine.random(n_wide)
        for i, point in enumerate(sobol):
            out.append(
                Sample(
                    "wide_sobol",
                    i,
                    (base + 1000 + i) % SEED_SPACE,
                    {
                        knob.path: round(float(u), 6)
                        for knob, u in zip(WIDE_KNOBS, point, strict=True)
                    },
                )
            )
    pairs = [(path, step) for path in PERTURB_PATHS for step in PERTURB_STEPS]
    if n_perturb is not None:
        order = np.random.default_rng(rng_seed ^ 0x1234).permutation(len(pairs))[:n_perturb]
        pairs = [pairs[int(i)] for i in sorted(order)]
    for i, (path, step) in enumerate(pairs):
        out.append(Sample("perturb", i, (base + 2000 + i) % SEED_SPACE, {path: step}))
    return out


# --------------------------------------------------------------------------------- applying knobs


def _node(intent: Mapping[str, Any], path: str) -> dict[str, Any] | None:
    node: Any = intent
    for part in path.strip("/").split("/"):
        if not isinstance(node, Mapping):
            return None
        node = node.get(part)
    return node if isinstance(node, dict) else None


def movable(intent: Mapping[str, Any], path: str) -> bool:
    """A parameter a sample may move: a number, not locked, not set by the user or by code."""
    node = _node(intent, path)
    if node is None or isinstance(node.get("value"), bool):
        return False
    if not isinstance(node.get("value"), int | float) or node.get("locked"):
        return False
    return (node.get("provenance") or {}).get("source") not in _FIXED_SOURCES


def _amount(knob: Knob, u: float) -> float:
    centre = 1.0 if knob.mode == "factor" else 0.0
    if u <= 0.5:
        return knob.low + (centre - knob.low) * (u / 0.5)
    return centre + (knob.high - centre) * ((u - 0.5) / 0.5)


def apply_knobs(intent: dict[str, Any], settings: Mapping[str, float]) -> dict[str, Any]:
    """The intent with :data:`WIDE_KNOBS` moved by ``path -> u``; order kept, locks respected."""
    child = copy.deepcopy(intent)
    for path in sorted(settings):
        knob = KNOB_BY_PATH.get(path)
        node = _node(child, path)
        if knob is None or node is None or not movable(child, path):
            continue
        amount = _amount(knob, settings[path])
        current = float(node["value"])
        new = current * amount if knob.mode == "factor" else current + amount
        node["value"] = _round(min(knob.hi, max(knob.lo, new)), knob.digits)
    _keep_order(child)
    return child


def apply_perturbation(intent: dict[str, Any], settings: Mapping[str, float]) -> dict[str, Any]:
    """The intent with one parameter multiplied by a factor (±5% / ±10%), orderings kept."""
    child = copy.deepcopy(intent)
    for path, factor in sorted(settings.items()):
        node = _node(child, path)
        if node is None or not movable(child, path):
            continue
        knob = KNOB_BY_PATH.get(path)
        lo, hi, digits = (knob.lo, knob.hi, knob.digits) if knob else (0.0, 1e9, 3)
        node["value"] = _round(min(hi, max(lo, float(node["value"]) * factor)), digits)
    _keep_order(child)
    return child


def _round(value: float, digits: int) -> float:
    out = round(value, digits)
    return float(int(out)) if digits == 0 else out


def _keep_order(intent: dict[str, Any]) -> None:
    """Keep what the kernel assumes: sizes and heights in order, shares summing to one."""
    lo, hi = _node(intent, "/blocks/size_min"), _node(intent, "/blocks/size_max")
    if lo and hi and float(lo["value"]) > float(hi["value"]):
        lo["value"] = hi["value"]
    hmin, hmean, hmax = (
        _node(intent, "/massing/height_min"),
        _node(intent, "/massing/height_mean"),
        _node(intent, "/massing/height_max"),
    )
    if hmin and hmean and float(hmin["value"]) > float(hmean["value"]):
        hmin["value"] = hmean["value"]
    if hmax and hmean and float(hmax["value"]) < float(hmean["value"]):
        hmax["value"] = hmean["value"]
    _renormalise(intent, "/uses/shares", ("residential", "commercial", "civic"))
    _renormalise(intent, "/mobility/parking/type_mix", ("on_street", "podium", "basement"))


def _renormalise(intent: dict[str, Any], group: str, names: Sequence[str]) -> None:
    nodes = {name: _node(intent, f"{group}/{name}") for name in names}
    live = {k: v for k, v in nodes.items() if v is not None}
    total = sum(float(v["value"]) for v in live.values())
    if not live or total <= 0:
        return
    for name, node in live.items():
        if movable(intent, f"{group}/{name}"):
            node["value"] = round(float(node["value"]) / total, 3)


__all__ = [
    "KNOB_BY_PATH",
    "PERTURB_PATHS",
    "PERTURB_STEPS",
    "WIDE_KNOBS",
    "Knob",
    "Sample",
    "apply_knobs",
    "apply_perturbation",
    "movable",
    "plan",
    "scenario_seed",
]
