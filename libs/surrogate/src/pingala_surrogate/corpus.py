"""The training corpus: one immutable row per kernel run, in Parquet shards.

A row is the experiment record reduced to what a surrogate may see: the feature contract
(:mod:`pingala_surrogate.features`), the measurable outputs the kernel produced
(:mod:`pingala_surrogate.targets`), the failure classes, the wall time, and the provenance that
makes it reproducible — scenario, seed, kernel version, feature-contract hash.

Shards live one per scenario (``<root>/<label>/<scenario_id>.parquet``), so a crash costs one
scenario and a resume is "the file is there". The reader merges shards and, when the wider
experiment corpus exists at ``D:/pingala-data/experiments/``, adapts its rows through
:func:`adapt_experiment_rows` — column names it does not recognise are ignored rather than guessed.

**Splits.** ``split`` comes from the scenario set, not from a random row draw: every row of one
scenario (and therefore of one site and one brief) is on the same side. A random row split would
put near-duplicate perturbations of the same design on both sides and report an error far below
the truth. The frozen benchmark is never a source (:data:`FORBIDDEN_SOURCES`).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

from pingala_surrogate.features import FEATURE_NAMES, features_hash
from pingala_surrogate.targets import FAILURE_CLASSES, TARGET_NAMES

CORPUS_VERSION = "surrogate-corpus/1.0.0"

#: Row sources a corpus may never draw from (never train on the frozen benchmark).
FORBIDDEN_SOURCES: tuple[str, ...] = (
    "benchmarks/briefs-300",
    "benchmarks/golden-sites",
    "benchmarks/context-sites",
    "benchmarks/hand-measured-20",
    "benchmarks/codepack-20",
)

ID_COLUMNS: tuple[str, ...] = (
    "run_id",
    "scenario_id",
    "site_id",
    "split",
    "sample_kind",
    "sample_index",
    "seed",
    "label",
    "status",
    "error",
    "kernel_version",
    "corpus_version",
    "features_hash",
    "content_hash",
    "fsi_goal",
    "wall_time_s",
)
FAILURE_COLUMNS: tuple[str, ...] = tuple(f"f_{name}" for name in FAILURE_CLASSES)
COLUMNS: tuple[str, ...] = (*ID_COLUMNS, *FEATURE_NAMES, *TARGET_NAMES, *FAILURE_COLUMNS)

_TEXT = frozenset(
    {
        "run_id",
        "scenario_id",
        "site_id",
        "split",
        "sample_kind",
        "label",
        "status",
        "error",
        "kernel_version",
        "corpus_version",
        "features_hash",
        "content_hash",
    }
)


def run_id(scenario_id: str, sample_kind: str, sample_index: int, seed: int) -> str:
    raw = f"{scenario_id}:{sample_kind}:{sample_index}:{seed}"
    return hashlib.sha256(raw.encode()).hexdigest()[:24]


def row(
    *,
    scenario_id: str,
    site_id: str,
    split: str,
    sample_kind: str,
    sample_index: int,
    seed: int,
    label: str,
    kernel_version: str,
    features: Mapping[str, float | None],
    targets: Mapping[str, float | None] | None = None,
    failures: Mapping[str, float] | None = None,
    status: str = "done",
    error: str | None = None,
    content_hash: str | None = None,
    fsi_goal: float | None = None,
    wall_time_s: float | None = None,
) -> dict[str, Any]:
    """One corpus row, every column present (``None`` where a number does not exist)."""
    out: dict[str, Any] = dict.fromkeys(COLUMNS)
    out.update(
        run_id=run_id(scenario_id, sample_kind, sample_index, seed),
        scenario_id=scenario_id,
        site_id=site_id,
        split=split,
        sample_kind=sample_kind,
        sample_index=int(sample_index),
        seed=int(seed),
        label=label,
        status=status,
        error=error,
        kernel_version=kernel_version,
        corpus_version=CORPUS_VERSION,
        features_hash=features_hash(),
        content_hash=content_hash,
        fsi_goal=fsi_goal,
        wall_time_s=wall_time_s,
    )
    for name in FEATURE_NAMES:
        out[name] = features.get(name)
    for name in TARGET_NAMES:
        out[name] = (targets or {}).get(name)
    for name in FAILURE_CLASSES:
        value = (failures or {}).get(name)
        out[f"f_{name}"] = None if value is None else float(value)
    return out


def _schema() -> Any:
    import pyarrow as pa

    return pa.schema(
        [
            pa.field(name, pa.string() if name in _TEXT else pa.float64())
            if name not in ("sample_index", "seed")
            else pa.field(name, pa.int64())
            for name in COLUMNS
        ]
    )


def write_shard(rows: Sequence[Mapping[str, Any]], path: Path) -> Path:
    """Write one scenario's rows atomically (temp file then replace, so a crash leaves no half)."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    path.parent.mkdir(parents=True, exist_ok=True)
    table = pa.Table.from_pylist([{name: r.get(name) for name in COLUMNS} for r in rows],
                                 schema=_schema())
    tmp = path.with_suffix(".parquet.tmp")
    pq.write_table(table, tmp, compression="zstd")
    tmp.replace(path)
    return path


def read_shards(directory: Path) -> list[dict[str, Any]]:
    """Every row of every shard under ``directory`` (sorted by file, then by ``run_id``)."""
    import pyarrow.parquet as pq

    rows: list[dict[str, Any]] = []
    for shard in sorted(directory.glob("*.parquet")):
        rows.extend(pq.read_table(shard).to_pylist())
    rows.sort(key=lambda r: (str(r.get("scenario_id")), str(r.get("run_id"))))
    return rows


#: how a row of the wider experiment corpus maps onto a corpus column, when the names differ
EXPERIMENT_ALIASES: dict[str, str] = {
    "experiment_id": "run_id",
    "kernel": "kernel_version",
    "wall_time": "wall_time_s",
    "fsi_achieved": "fsi",
    "open_space_ratio": "open_space_share",
    "intersections_per_km2": "intersection_density",
    "spacing": "spacing_violations",
    "compliance": "hard_rule_compliance",
    "passed": "hard_rule_compliance",
}


def adapt_experiment_rows(
    rows: Iterable[Mapping[str, Any]], *, label: str, split_of: Mapping[str, str] | None = None
) -> list[dict[str, Any]]:
    """Adapt rows of the wider experiment corpus to corpus columns.

    Only columns this contract knows are taken; an unknown column is ignored, never guessed at.
    A row missing the feature contract entirely is dropped and counted by the caller, because a
    surrogate trained on half a feature vector would learn the gaps, not the kernel.
    """
    out: list[dict[str, Any]] = []
    for raw in rows:
        flat = _flatten(raw)
        mapped: dict[str, Any] = {}
        for key, value in flat.items():
            name = EXPERIMENT_ALIASES.get(key, key)
            if name in COLUMNS:
                mapped[name] = value
        present = sum(1 for name in FEATURE_NAMES if mapped.get(name) is not None)
        if present < len(FEATURE_NAMES) // 2:
            continue
        scenario = str(mapped.get("scenario_id") or mapped.get("site_id") or "unknown")
        record = dict.fromkeys(COLUMNS)
        record.update(mapped)
        record["scenario_id"] = scenario
        record["label"] = label
        record["corpus_version"] = CORPUS_VERSION
        record["split"] = (split_of or {}).get(scenario, mapped.get("split") or "train")
        record["sample_kind"] = str(mapped.get("sample_kind") or "experiment")
        record["sample_index"] = int(mapped.get("sample_index") or 0)
        record["seed"] = int(mapped.get("seed") or 0)
        record["status"] = str(mapped.get("status") or "done")
        record["run_id"] = str(mapped.get("run_id") or run_id(scenario, "experiment", 0, 0))
        out.append(record)
    return out


def _flatten(raw: Mapping[str, Any], prefix: str = "") -> dict[str, Any]:
    """One level of nesting flattened: ``{"parameters": {"x": 1}}`` -> ``{"x": 1}``."""
    flat: dict[str, Any] = {}
    for key, value in raw.items():
        if isinstance(value, Mapping):
            flat.update(_flatten(value, prefix))
        elif isinstance(value, str | int | float) or value is None:
            flat[f"{prefix}{key}"] = value
    return flat


def dataset_hash(rows: Sequence[Mapping[str, Any]]) -> str:
    """Content hash of a training table: the rows that trained a model are named by it."""
    digest = hashlib.sha256()
    for r in sorted(rows, key=lambda x: str(x.get("run_id"))):
        digest.update(str(r.get("run_id")).encode())
    digest.update(json.dumps(sorted(COLUMNS)).encode())
    return digest.hexdigest()[:16]


__all__ = [
    "COLUMNS",
    "CORPUS_VERSION",
    "FAILURE_COLUMNS",
    "FORBIDDEN_SOURCES",
    "ID_COLUMNS",
    "adapt_experiment_rows",
    "dataset_hash",
    "read_shards",
    "row",
    "run_id",
    "write_shard",
]
