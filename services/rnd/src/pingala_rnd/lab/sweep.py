"""The parameter-sweep population: space-filling coverage of the intent parameters, plus
one-factor perturbations, so a surrogate sees interactions and not only realistic briefs.

Why a sweep at all: the conformance set covers what a *person* would ask for. A surrogate has to
predict the kernel's response surface, which needs coverage of the parameter space, including
combinations no brief would produce. The consultants' Day-2 plan calls for Sobol or Latin-hypercube
sampling over the ~40 intent parameters plus +/-5% and +/-10% perturbations on base designs; this
module is that, sized for one workstation (``docs/ml/flywheel-plan.md``: 10,000 runs per cycle, not
50,000).

**Three kinds of item.**

- ``space`` — a Latin hypercube (or a scrambled Halton sequence) over :data:`SWEEP_RANGES`. Each
  item is one point in the unit cube, mapped to parameter values.
- ``base`` — the scenario's own intent, unchanged. The parent of its perturbations.
- ``perturb`` — one parameter of a base design multiplied by ``1 +/- delta``. This gives
  d(metric)/d(parameter) per design, which is what the response surface is built from.

**Rules the sweep keeps.** A parameter the *user* set, the *code* set or that is locked is never
moved (the same test the optimiser applies, so a sweep can never invent a design that breaks a user
limit or a code limit). Every sampled value stays inside the UPS valid range, which is read from
the schema itself, not copied here. Height and block-size bounds are repaired after sampling so the
intent stays internally consistent. Every item carries its own seed, so the run is reproducible
from the plan alone.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from functools import cache
from pathlib import Path
from typing import Any

import numpy as np

SWEEP_VERSION = "sweep/1.0.0"
SWEEP_SEED = 20260925

#: The parameters the sweep moves, with the band it samples inside. Every band is a *design*
#: envelope inside the UPS valid range (checked by a test): sampling a 3-300 m mean height
#: uniformly would spend most of the budget on designs no site could hold.
SWEEP_RANGES: dict[str, tuple[float, float, int]] = {
    # pointer: (lo, hi, digits)
    "/massing/fsi_target": (0.3, 8.0, 2),
    "/massing/ground_coverage": (0.08, 0.80, 3),
    "/massing/height_mean": (4.0, 120.0, 1),
    "/massing/height_max": (6.0, 250.0, 1),
    "/massing/height_variance": (0.0, 40.0, 1),
    "/massing/building_depth": (8.0, 36.0, 1),
    "/blocks/size_min": (400.0, 20_000.0, 0),
    "/blocks/size_max": (800.0, 40_000.0, 0),
    "/blocks/courtyard_presence": (0.0, 1.0, 3),
    "/blocks/shape_irregularity": (0.0, 1.0, 3),
    "/blocks/parcel_frontage": (5.0, 120.0, 1),
    "/blocks/parcel_depth": (10.0, 120.0, 1),
    "/network/organicness": (0.0, 1.0, 3),
    "/network/intersection_spacing": (30.0, 300.0, 1),
    "/network/block_perimeter_max": (120.0, 1200.0, 1),
    "/network/connectivity_index": (0.2, 1.0, 3),
    "/network/dead_end_ratio": (0.0, 0.5, 3),
    "/network/row_width_by_level/local": (6.0, 30.0, 1),
    "/network/row_width_by_level/collector": (9.0, 40.0, 1),
    "/network/row_width_by_level/arterial": (12.0, 60.0, 1),
    "/network/row_width_by_level/lane": (3.0, 12.0, 1),
    "/network/row_width_by_level/pedestrian": (3.0, 12.0, 1),
    "/open_space/ratio": (0.02, 0.60, 3),
    "/open_space/tree_cover_target": (0.0, 0.60, 3),
    "/mobility/pedestrian_only_share": (0.0, 1.0, 3),
    "/mobility/one_way_ratio": (0.0, 0.8, 3),
    "/mobility/parking/ratio_per_100m2": (0.0, 2.0, 3),
    "/street_edge/setback": (0.0, 20.0, 1),
    "/street_edge/build_to_line": (0.0, 20.0, 1),
    "/street_edge/hw_ratio": (0.2, 4.0, 3),
    "/street_edge/wall_continuity": (0.0, 1.0, 3),
    "/street_edge/active_frontage_share": (0.0, 1.0, 3),
}

#: The eight levers the consultants name for one-factor perturbation, in their order.
PERTURB_POINTERS: tuple[str, ...] = (
    "/massing/height_mean",
    "/massing/fsi_target",
    "/massing/ground_coverage",
    "/street_edge/setback",
    "/network/row_width_by_level/local",
    "/blocks/size_max",
    "/blocks/parcel_depth",
    "/open_space/ratio",
)
#: Default perturbation sizes (fractions), applied as +delta and -delta.
DEFAULT_DELTAS: tuple[float, ...] = (0.05, 0.10)
#: Consecutive space-filling items that share a scenario. Preparing a site and building its intent
#: costs about as much as a kernel run, so a worker that reuses one site for a few points runs
#: several times faster; 4 keeps 1,500 distinct sites in a 6,000-point sweep, which is more site
#: variety than the whole 500-scenario conformance set has.
SITE_REUSE = 4

_FIXED_SOURCES = frozenset({"user", "code"})


# ------------------------------------------------------------------------------- the UPS ranges


@cache
def ups_ranges() -> dict[str, tuple[float, float]]:
    """(minimum, maximum) per pointer, read from the UPS design-intent JSON Schema itself."""
    from pingala_schema.validate import schema_dir

    document = json.loads(
        (schema_dir() / "design-intent.schema.json").read_text(encoding="utf-8")
    )
    out: dict[str, tuple[float, float]] = {}

    def walk(prefix: str, node: Any, depth: int) -> None:
        if not isinstance(node, dict) or depth > 3:
            return
        for branch in node.get("allOf") or []:
            walk(prefix, branch, depth)
        props = node.get("properties")
        if not isinstance(props, dict):
            return
        value = props.get("value")
        if isinstance(value, dict) and ("minimum" in value or "maximum" in value):
            lo = value.get("minimum")
            hi = value.get("maximum")
            if isinstance(lo, int | float) and isinstance(hi, int | float):
                out[prefix] = (float(lo), float(hi))
            return
        for name, child in props.items():
            walk(f"{prefix}/{name}", child, depth + 1)

    for group, node in (document.get("properties") or {}).items():
        walk(f"/{group}", node, 0)
    return out


def clip_to_ups(pointer: str, value: float) -> float:
    span = ups_ranges().get(pointer)
    if span is None:
        return value
    return min(span[1], max(span[0], value))


# ---------------------------------------------------------------------------------- the samplers


def lhs(n: int, d: int, rng: np.random.Generator) -> np.ndarray:
    """A Latin hypercube in ``[0, 1)^d``: each dimension stratified into ``n`` bins, permuted."""
    cut = (np.arange(n)[:, None] + rng.random((n, d))) / n
    for j in range(d):
        cut[:, j] = cut[rng.permutation(n), j]
    return cut


def halton(n: int, d: int, *, skip: int = 20) -> np.ndarray:
    """A Halton sequence in ``[0, 1)^d`` (low discrepancy, deterministic, no dependency)."""
    primes = _primes(d)
    out = np.empty((n, d), dtype=float)
    for j, base in enumerate(primes):
        for i in range(n):
            index, f, value = i + 1 + skip, 1.0, 0.0
            while index > 0:
                f /= base
                value += f * (index % base)
                index //= base
            out[i, j] = value
    return out


def _primes(count: int) -> list[int]:
    found: list[int] = []
    candidate = 2
    while len(found) < count:
        if all(candidate % p for p in found):
            found.append(candidate)
        candidate += 1
    return found


# ------------------------------------------------------------------------------------- the plan


def stable_seed(*parts: object) -> int:
    digest = hashlib.sha256(":".join(map(str, parts)).encode()).digest()
    return int.from_bytes(digest[:8], "little") & 0x7FFF_FFFF_FFFF_FFFF


def plan(
    scenarios: Sequence[Mapping[str, Any]],
    *,
    n_space: int = 6000,
    bases: int = 125,
    deltas: Sequence[float] = DEFAULT_DELTAS,
    method: str = "lhs",
    master_seed: int = SWEEP_SEED,
    exclude: Sequence[str] = (),
) -> list[dict[str, Any]]:
    """The sweep plan: ``n_space`` space-filling items, ``bases`` base designs and their
    perturbations. Deterministic in ``master_seed``; ``exclude`` drops benchmark scenarios."""
    if not scenarios:
        raise ValueError("no scenarios to sweep over")
    blocked = set(exclude)
    pool = [s for s in scenarios if s["id"] not in blocked]
    if not pool:
        raise ValueError("every scenario is excluded")
    pointers = sorted(SWEEP_RANGES)
    rng = np.random.default_rng(np.random.SeedSequence([master_seed, 0x5EED]))
    points = (lhs(n_space, len(pointers), rng) if method == "lhs"
              else halton(n_space, len(pointers)))
    order = rng.permutation(len(pool))
    items: list[dict[str, Any]] = []
    for i in range(n_space):
        scenario = pool[int(order[(i // SITE_REUSE) % len(pool)])]
        sid = f"W{i + 1:06d}"
        items.append({
            "id": sid,
            "kind": "space",
            "method": method,
            "scenario_id": scenario["id"],
            "seed": stable_seed(master_seed, sid),
            "u": {p: round(float(points[i, j]), 6) for j, p in enumerate(pointers)},
        })
    base_order = rng.permutation(len(pool))
    for b in range(bases):
        scenario = pool[int(base_order[b % len(pool)])]
        bid = f"B{b + 1:05d}"
        items.append({
            "id": bid,
            "kind": "base",
            "scenario_id": scenario["id"],
            "seed": stable_seed(master_seed, bid),
            "u": {},
        })
        for pointer in PERTURB_POINTERS:
            for delta in deltas:
                for sign in (+1.0, -1.0):
                    amount = round(sign * float(delta), 4)
                    pid = f"{bid}-{pointer.strip('/').replace('/', '.')}{amount:+g}"
                    items.append({
                        "id": pid,
                        "kind": "perturb",
                        "scenario_id": scenario["id"],
                        # the same seed as its base: only the parameter moves
                        "seed": stable_seed(master_seed, bid),
                        "base": bid,
                        "param": pointer,
                        "delta": amount,
                        "u": {},
                    })
    return items


def describe(items: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    from collections import Counter

    kinds = Counter(str(i["kind"]) for i in items)
    return {
        "version": SWEEP_VERSION,
        "count": len(items),
        "kinds": dict(kinds),
        "parameters": len(SWEEP_RANGES),
        "perturbed_parameters": list(PERTURB_POINTERS),
        "scenarios": len({str(i["scenario_id"]) for i in items}),
    }


def save(items: Sequence[Mapping[str, Any]], path: Path) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    body = "\n".join(json.dumps(i, sort_keys=True) for i in items) + "\n"
    path.write_text(body, encoding="utf-8", newline="\n")
    return hashlib.sha256(body.encode()).hexdigest()


def load(path: Path) -> list[dict[str, Any]]:
    with path.open(encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


# ------------------------------------------------------------------------- applying an item


def _node(intent: Mapping[str, Any], pointer: str) -> dict[str, Any] | None:
    node: Any = intent
    for part in pointer.strip("/").split("/"):
        if not isinstance(node, Mapping):
            return None
        node = node.get(part)
    return node if isinstance(node, dict) else None


def movable(intent: Mapping[str, Any], pointer: str) -> bool:
    """A parameter the sweep may move: numeric, unlocked, and not set by the user or the code."""
    node = _node(intent, pointer)
    if node is None or not isinstance(node.get("value"), int | float):
        return False
    if node.get("locked"):
        return False
    return (node.get("provenance") or {}).get("source") not in _FIXED_SOURCES


def apply_item(
    intent: Mapping[str, Any], item: Mapping[str, Any]
) -> tuple[dict[str, Any], dict[str, float]]:
    """The intent with the item applied, and the parameter values that changed (by pointer)."""
    import copy

    child = copy.deepcopy(dict(intent))
    changed: dict[str, float] = {}
    kind = str(item.get("kind"))
    if kind == "space":
        for pointer, u in sorted((item.get("u") or {}).items()):
            span = SWEEP_RANGES.get(pointer)
            if span is None or not movable(child, pointer):
                continue
            lo, hi, digits = span
            value = clip_to_ups(pointer, lo + (hi - lo) * float(u))
            _set(child, pointer, value, digits, changed)
    elif kind == "perturb":
        pointer = str(item["param"])
        span = SWEEP_RANGES.get(pointer)
        node = _node(child, pointer)
        if span is not None and node is not None and movable(child, pointer):
            lo, hi, digits = span
            current = float(node["value"])
            value = clip_to_ups(pointer, min(hi, max(lo, current * (1.0 + float(item["delta"])))))
            _set(child, pointer, value, digits, changed)
    repair(child, changed)
    return child, changed


def _set(intent: dict[str, Any], pointer: str, value: float, digits: int,
         changed: dict[str, float]) -> None:
    node = _node(intent, pointer)
    if node is None:
        return
    rounded = round(value, digits)
    if digits == 0:
        rounded = float(int(rounded))
    if rounded != float(node["value"]):
        node["value"] = int(rounded) if isinstance(node["value"], int) and digits == 0 else rounded
        changed[pointer] = float(rounded)


def repair(intent: dict[str, Any], changed: dict[str, float]) -> None:
    """Keep the intent internally consistent after sampling: height_min <= mean <= max, and
    block size_min <= size_max. Only parameters the sweep may move are touched."""
    for lo_ptr, hi_ptr in (("/massing/height_min", "/massing/height_mean"),
                           ("/massing/height_mean", "/massing/height_max"),
                           ("/blocks/size_min", "/blocks/size_max")):
        lo, hi = _node(intent, lo_ptr), _node(intent, hi_ptr)
        if lo is None or hi is None:
            continue
        if not isinstance(lo.get("value"), int | float) or not isinstance(hi.get("value"),
                                                                         int | float):
            continue
        if float(lo["value"]) <= float(hi["value"]):
            continue
        if movable(intent, lo_ptr):
            lo["value"] = type(lo["value"])(hi["value"])
            changed[lo_ptr] = float(hi["value"])
        elif movable(intent, hi_ptr):
            hi["value"] = type(hi["value"])(lo["value"])
            changed[hi_ptr] = float(lo["value"])


__all__ = [
    "DEFAULT_DELTAS",
    "PERTURB_POINTERS",
    "SITE_REUSE",
    "SWEEP_RANGES",
    "SWEEP_SEED",
    "SWEEP_VERSION",
    "apply_item",
    "clip_to_ups",
    "describe",
    "halton",
    "lhs",
    "load",
    "movable",
    "plan",
    "repair",
    "save",
    "stable_seed",
    "ups_ranges",
]
