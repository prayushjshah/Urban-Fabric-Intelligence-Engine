"""Turning a corpus into a bundle: splits that do not lie, then fitting, then measuring.

The split is the part most easily got wrong. The corpus holds up to ~53 rows per scenario, many of
them ±5% perturbations of each other. Split those rows at random and almost every held-out row has
a near-twin in training: the error table then reports a model that has memorised the corpus as if
it had learned the kernel. So the split is by **scenario** — one brief, one site, one side — and
the held-out side is the scenario set's own ``heldout`` split, the same 100 scenarios the
conformance harness holds out. The validation fold used to calibrate intervals is carved out of the
training scenarios, never out of the held-out ones.

Rows whose kernel run raised are kept in the corpus but excluded from surrogate fitting (they have
no measured outputs); they are training data for the failure predictor instead.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from pingala_surrogate.bundle import Bundle
from pingala_surrogate.corpus import dataset_hash
from pingala_surrogate.failure import FailurePredictor
from pingala_surrogate.features import FEATURE_NAMES, features_hash
from pingala_surrogate.targets import FAILURE_CLASSES, TARGETS
from pingala_surrogate.trees import fit_surrogate

#: share of the *training* scenarios held back to calibrate intervals and probabilities
VALID_SHARE = 0.2


@dataclass
class Table:
    """A design matrix and its targets, with the scenario each row came from."""

    x: Any
    targets: dict[str, Any]
    failures: dict[str, Any]
    scenarios: list[str]
    rows: list[Mapping[str, Any]]

    def __len__(self) -> int:
        return len(self.rows)


def _fold(scenario_id: str, seed: int = 0x5A19) -> float:
    raw = f"{seed}:{scenario_id}".encode()
    return int.from_bytes(hashlib.sha256(raw).digest()[:4], "big") / 2**32


def split_rows(
    rows: Sequence[Mapping[str, Any]], *, valid_share: float = VALID_SHARE
) -> dict[str, list[Mapping[str, Any]]]:
    """Split corpus rows into ``train``, ``valid`` and ``heldout`` **by scenario**."""
    out: dict[str, list[Mapping[str, Any]]] = {"train": [], "valid": [], "heldout": []}
    for row in rows:
        scenario = str(row.get("scenario_id"))
        if str(row.get("split")) == "heldout":
            out["heldout"].append(row)
        elif _fold(scenario) < valid_share:
            out["valid"].append(row)
        else:
            out["train"].append(row)
    return out


def build_table(rows: Sequence[Mapping[str, Any]]) -> Table:
    """Rows -> design matrix, targets (NaN where the kernel did not measure) and failure labels."""
    import numpy as np

    from pingala_surrogate.features import matrix

    x = matrix([{name: row.get(name) for name in FEATURE_NAMES} for row in rows])
    targets = {
        t.name: np.array(
            [np.nan if row.get(t.name) is None else float(row[t.name]) for row in rows],
            dtype=np.float64,
        )
        for t in TARGETS
    }
    failures = {
        name: np.array(
            [np.nan if row.get(f"f_{name}") is None else float(row[f"f_{name}"]) for row in rows],
            dtype=np.float64,
        )
        for name in FAILURE_CLASSES
    }
    return Table(
        x=x,
        targets=targets,
        failures=failures,
        scenarios=[str(row.get("scenario_id")) for row in rows],
        rows=list(rows),
    )


def _clean(x: Any, y: Any) -> tuple[Any, Any]:
    """Drop the rows whose target the kernel did not measure (a mask, never a zero)."""
    import numpy as np

    keep = ~np.isnan(np.asarray(y, dtype=np.float64))
    return np.asarray(x)[keep], np.asarray(y, dtype=np.float64)[keep]


def train_bundle(
    rows: Sequence[Mapping[str, Any]],
    *,
    corpus_label: str,
    kernel_version: str,
    seed: int = 0,
    max_iter: int = 300,
    log: Any = None,
) -> tuple[Bundle, dict[str, list[Mapping[str, Any]]]]:
    """Fit one surrogate per measurable output and return the bundle with the splits used."""
    parts = split_rows(rows)
    tables = {name: build_table(part) for name, part in parts.items()}
    models = {}
    for target in TARGETS:
        xt, yt = _clean(tables["train"].x, tables["train"].targets[target.name])
        xv, yv = _clean(tables["valid"].x, tables["valid"].targets[target.name])
        if xt.shape[0] < 50:
            if log:
                log(f"  {target.name}: only {xt.shape[0]} measured rows — not fitted")
            continue
        if xv.shape[0] == 0:
            xv, yv = xt, yt
        models[target.name] = fit_surrogate(
            target, xt, yt, xv, yv, seed=seed, max_iter=max_iter
        )
        if log:
            log(
                f"  {target.name}: {xt.shape[0]} train rows, interval scale "
                f"{models[target.name].interval_scale:g}"
            )
    bundle = Bundle(
        kernel_version=kernel_version,
        dataset_hash=dataset_hash(rows),
        corpus_label=corpus_label,
        trained_at=datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z"),
        rows_train=len(parts["train"]),
        rows_valid=len(parts["valid"]),
        rows_heldout=len(parts["heldout"]),
        feature_hash=features_hash(),
        models=models,
    )
    return bundle, parts


def train_failure_predictor(
    parts: Mapping[str, Sequence[Mapping[str, Any]]],
    *,
    kernel_version: str,
    seed: int = 0,
    max_iter: int = 250,
    log: Any = None,
) -> FailurePredictor:
    """Fit the failure predictor on the same training scenarios (kernel errors included)."""
    import numpy as np

    train, valid = build_table(parts["train"]), build_table(parts["valid"])

    def labels(table: Table) -> dict[str, Any]:
        out = {}
        for name in FAILURE_CLASSES:
            y = table.failures[name]
            out[name] = np.nan_to_num(y, nan=0.0)
        return out

    predictor = FailurePredictor(
        kernel_version=kernel_version, feature_hash=features_hash()
    ).fit(train.x, labels(train), valid.x, labels(valid), seed=seed, max_iter=max_iter)
    if log:
        for name, why in sorted(predictor.skipped.items()):
            log(f"  failure class {name}: skipped ({why})")
        log(f"  failure classes modelled: {sorted(predictor.classes)}")
    return predictor


__all__ = [
    "VALID_SHARE",
    "Table",
    "build_table",
    "split_rows",
    "train_bundle",
    "train_failure_predictor",
]
