"""Named, frozen run sets: an id list you can run twice and compare, addressable by name.

A *run set* is a hashed list of scenario ids with a run order. It exists so a before/after is real:
the same scenarios, in the same order, on two engines. Two properties make it useful.

- **Balanced at every prefix.** :func:`stratified_order` interleaves the ids over (tier, split,
  mode) *in proportion to each stratum's size*, so a run stopped at a deadline — or read while it is
  still going — is a balanced sample of the set, not its first N scenarios and not an over-sample of
  its rare strata. (A plain round-robin would do the latter: taking one Comply scenario per round
  from a set that is 16% Comply drives the share to 45%.)
- **A superset of the history.** ``must_include`` pins the scenarios whose numbers already exist
  (the original 500), so a re-measurement stays comparable with everything measured before.

`core-1500` is the set the owner re-measures on: the exact 500 plus 1,000 more drawn in stratified
order. At 8 workers a pass takes about five hours, so it can be run on today's engine and again
after the improvement branches merge.

A run set is a *selection*, never a scenario: it holds ids and a hash of those ids. Changing the
scenario set changes the hash, and :func:`load` refuses a file whose hash no longer matches.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

RUNSET_VERSION = "runset/1.0.0"
#: The scenarios whose numbers already exist and must stay in any re-measurement set.
HISTORY_PREFIX = 500


def strata(
    scenarios: Sequence[Mapping[str, Any]], ids: Sequence[str]
) -> dict[tuple[str, str, str], list[str]]:
    """``ids`` grouped by (tier, split, mode), in the order they were given."""
    by_id = {str(s["id"]): s for s in scenarios}
    groups: dict[tuple[str, str, str], list[str]] = defaultdict(list)
    for sid in ids:
        s = by_id.get(str(sid))
        if s is None:
            continue
        groups[(str(s["tier"]), str(s["split"]), str(s["mode"]))].append(str(sid))
    return dict(groups)


def stratified_order(
    scenarios: Sequence[Mapping[str, Any]], ids: Sequence[str]
) -> list[str]:
    """``ids`` interleaved in proportion to each stratum's size: balanced at every prefix.

    Each id gets the position ``(rank within its stratum + 0.5) / stratum size`` and the ids are
    sorted by it. A stratum holding a tenth of the set therefore contributes about a tenth of every
    prefix, which a round-robin would not do."""
    groups = strata(scenarios, ids)
    placed: list[tuple[float, tuple[str, str, str], str]] = []
    for key in sorted(groups):
        bucket = groups[key]
        size = len(bucket)
        for rank, sid in enumerate(bucket):
            placed.append(((rank + 0.5) / size, key, sid))
    placed.sort()
    return [sid for _, _, sid in placed]


def history_ids(scenarios: Sequence[Mapping[str, Any]], count: int = HISTORY_PREFIX) -> list[str]:
    """The ids of the scenarios that carry history: the first ``count`` of the set, in order."""
    return [str(s["id"]) for s in scenarios[:count]]


def freeze(
    scenarios: Sequence[Mapping[str, Any]],
    *,
    name: str,
    size: int,
    must_include: Sequence[str] | None = None,
) -> dict[str, Any]:
    """A frozen run set of ``size`` ids: ``must_include`` first, then stratified order."""
    if size <= 0:
        raise ValueError("a run set needs at least one scenario")
    if size > len(scenarios):
        raise ValueError(f"{size} scenarios asked for, {len(scenarios)} in the set")
    pinned = list(dict.fromkeys(must_include if must_include is not None
                                else history_ids(scenarios)))
    known = {str(s["id"]) for s in scenarios}
    missing = [i for i in pinned if i not in known]
    if missing:
        raise ValueError(f"must_include names scenarios that are not in the set: {missing[:5]}")
    if len(pinned) > size:
        raise ValueError(f"must_include holds {len(pinned)} ids, more than the size {size}")
    whole = stratified_order(scenarios, [str(s["id"]) for s in scenarios])
    chosen = list(pinned)
    for sid in whole:
        if len(chosen) >= size:
            break
        if sid not in set(chosen):
            chosen.append(sid)
    order = stratified_order(scenarios, chosen)
    payload: dict[str, Any] = {
        "version": RUNSET_VERSION,
        "name": name,
        "size": len(order),
        "pinned": len(pinned),
        "scenario_ids": sorted(order),
        "run_order": order,
    }
    payload["hash"] = runset_hash(payload)
    payload["describe"] = describe(payload, scenarios)
    return payload


def runset_hash(payload: Mapping[str, Any]) -> str:
    """A hash of the selection: the name and the sorted ids, not the file."""
    body = json.dumps({"version": payload.get("version"), "name": payload.get("name"),
                       "scenario_ids": sorted(payload.get("scenario_ids") or [])}, sort_keys=True)
    return hashlib.sha256(body.encode()).hexdigest()


def describe(
    payload: Mapping[str, Any], scenarios: Sequence[Mapping[str, Any]] | None = None
) -> dict[str, Any]:
    ids = list(payload.get("scenario_ids") or [])
    out: dict[str, Any] = {"name": payload.get("name"), "size": len(ids),
                           "pinned": payload.get("pinned"), "hash": payload.get("hash")}
    if scenarios is None:
        return out
    by_id = {str(s["id"]): s for s in scenarios}
    chosen = [by_id[i] for i in ids if i in by_id]
    out["tiers"] = dict(Counter(str(s["tier"]) for s in chosen))
    out["splits"] = dict(Counter(str(s["split"]) for s in chosen))
    out["modes"] = dict(Counter(str(s["mode"]) for s in chosen))
    out["cities"] = len({str(s["city"]) for s in chosen})
    out["heldout_share"] = round(
        sum(1 for s in chosen if s["split"] == "heldout") / max(1, len(chosen)), 4
    )
    out["includes_history"] = all(i in set(ids) for i in history_ids(scenarios))
    return out


def verify(payload: Mapping[str, Any]) -> bool:
    return str(payload.get("hash")) == runset_hash(payload)


def save(payload: Mapping[str, Any], path: Path) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=1, sort_keys=True) + "\n", encoding="utf-8",
                    newline="\n")
    return str(payload.get("hash") or "")


def load(path: Path) -> dict[str, Any]:
    payload = dict(json.loads(Path(path).read_text(encoding="utf-8")))
    if not verify(payload):
        raise ValueError(f"{path}: the run set's hash does not match its ids")
    return payload


def path_for(root: Path, name: str) -> Path:
    return Path(root) / "runsets" / f"{name}.json"


__all__ = [
    "HISTORY_PREFIX",
    "RUNSET_VERSION",
    "describe",
    "freeze",
    "history_ids",
    "load",
    "path_for",
    "runset_hash",
    "save",
    "strata",
    "stratified_order",
    "verify",
]
