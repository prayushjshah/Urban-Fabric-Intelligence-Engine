"""The vector dataset ("design memory" on disk): parquet records + a numpy cosine index.

One row per option of every finished run (training and held-out evaluation, every round). The
product hook and the reinforcement loop read only ``split == "train"`` rows by default, so the
held-out set never leaks into a prior.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np

from pingala_rnd.memory import (
    BRIEF_FEATURES,
    CONTEXT_FEATURES,
    MEMORY_VERSION,
    PARAM_PATHS,
    DesignMemory,
)
from pingala_rnd.store import Store

CRITERIA = (
    "compliance",
    "fidelity",
    "context",
    "continuity",
    "metric_fit",
    "realism",
    "liveability",
    "diversity",
    "total",
    "gated_total",
)


def option_rows(
    store: Store, scenarios: Mapping[str, Mapping[str, Any]]
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for phase in ("train", "eval"):
        for run, record, options in store.results(phase, range(0, 100)):
            sc = scenarios.get(run["scenario_id"], {})
            brief = sc.get("brief") or {}
            area = sc.get("area") or {}
            for o in options:
                j = o["judge"]
                row: dict[str, Any] = {
                    "scenario_id": run["scenario_id"],
                    "run_key": run["run_key"],
                    "phase": phase,
                    "split": phase,
                    "round": int(run["round"]),
                    "prior_round": int(run["prior_round"]),
                    "city": sc.get("city"),
                    "typology": brief.get("typology"),
                    "language": brief.get("language"),
                    "code_pack": record.get("code_pack"),
                    "tags": json.dumps(sc.get("tags") or []),
                    "data_status": area.get("data_status"),
                    "treated_as_validated": bool(area.get("treated_as_validated")),
                    "rank": int(o["rank"]),
                    "variant_id": o["variant_id"],
                    "seed": str(o["seed"]),
                    "origin": o.get("origin"),
                    "prior_seeded": bool(o.get("prior_seeded")),
                    "passed": bool(j["passed"]),
                    "silent_gaps": int(j["silent_gaps"]),
                    "brief_vec": [float(x) for x in record["brief_vec"]],
                    "context_vec": [float(x) for x in record["context_vec"]],
                    "form_vec": [float(x) for x in o["form_vec"]],
                    "params": json.dumps(o["params"], sort_keys=True),
                    "genome": json.dumps(o["genome"], sort_keys=True),
                    "judge": json.dumps(j, sort_keys=True),
                    "scores": json.dumps(o["scores"], sort_keys=True),
                    "versions": json.dumps(record.get("versions") or {}, sort_keys=True),
                    "content_hash": o.get("content_hash"),
                }
                for c in CRITERIA:
                    value = j.get(c)
                    row[c] = float(value) if value is not None else None
                for path in PARAM_PATHS:
                    value = o["params"].get(path)
                    row["p" + path.replace("/", "_")] = float(value) if value is not None else None
                rows.append(row)
    return rows


def write(rows: Sequence[Mapping[str, Any]], directory: Path) -> dict[str, Any]:
    """``records.parquet``, ``index.npz`` (training scenarios) and ``meta.json``."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    directory.mkdir(parents=True, exist_ok=True)
    table = pa.Table.from_pylist(list(rows))
    pq.write_table(table, directory / "records.parquet", compression="zstd")
    memory = DesignMemory.from_records(list(rows))
    np.savez_compressed(
        directory / "index.npz",
        matrix=memory.matrix.astype(np.float32),
        mean=memory.mean,
        std=memory.std,
        weights=memory.weights,
        scenario_ids=np.array(memory.scenario_ids),
    )
    meta = {
        "memory_version": MEMORY_VERSION,
        "rows": len(rows),
        "training_scenarios": len(memory),
        "brief_features": list(BRIEF_FEATURES),
        "context_features": list(CONTEXT_FEATURES),
        "params": list(PARAM_PATHS),
        "criteria": list(CRITERIA),
        "note": "Rows with split=eval are the held-out evaluation runs; priors use split=train.",
    }
    (directory / "meta.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    return meta


__all__ = ["CRITERIA", "option_rows", "write"]
