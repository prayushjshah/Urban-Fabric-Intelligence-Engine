"""Error tables: per output, against a held-out split, next to the threshold the metric needs.

One number is never enough to decide whether a surrogate may be used, so every row carries four:

* the **error** (mean absolute error, or the error rate for a binary output),
* the **threshold** that output's decision needs, and whether the error is inside it,
* the **coverage** of the calibrated 90% interval — the honesty of the uncertainty, which is what
  the rejection rule actually leans on,
* the **spread of the truth** (the held-out standard deviation), so a small error on a flat target
  cannot pass itself off as skill. A model whose error is not clearly below the spread has learned
  the average and nothing else.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from pingala_surrogate.bundle import Bundle
from pingala_surrogate.failure import FailurePredictor
from pingala_surrogate.targets import FAILURE_CLASSES, TARGETS


def evaluate(bundle: Bundle, rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Held-out error per measurable output. Rows the kernel did not measure are skipped."""
    import numpy as np

    from pingala_surrogate.train import _clean, build_table

    table = build_table(rows)
    out: dict[str, Any] = {}
    for target in TARGETS:
        model = bundle.models.get(target.name)
        if model is None:
            continue
        x, y = _clean(table.x, table.targets[target.name])
        if x.shape[0] == 0:
            continue
        p = model.predict(x)
        mean = np.asarray(p.mean, dtype=np.float64)
        row: dict[str, Any] = {
            "rows": int(x.shape[0]),
            "threshold": target.threshold,
            "threshold_note": target.threshold_note,
            "truth_sd": round(float(np.std(y)), 5),
            "truth_mean": round(float(np.mean(y)), 5),
            "coverage_90": round(float(np.mean((y >= p.lo) & (y <= p.hi))), 4),
            "interval_scale": model.interval_scale,
            "mean_interval_width": round(float(np.mean(np.asarray(p.hi) - np.asarray(p.lo))), 5),
        }
        if target.kind == "binary":
            predicted = (mean >= 0.5).astype(float)
            row["error_rate"] = round(float(np.mean(predicted != y)), 5)
            row["base_rate"] = round(float(np.mean(y)), 5)
            row["brier"] = round(float(np.mean((mean - y) ** 2)), 5)
            row["usable"] = bool(row["error_rate"] <= target.threshold)
            try:
                from sklearn.metrics import roc_auc_score

                if len(np.unique(y)) == 2:
                    row["auc"] = round(float(roc_auc_score(y, mean)), 4)
            except Exception:  # a metric that cannot be computed is reported absent, not faked
                pass
        else:
            error = np.abs(mean - y)
            row["mae"] = round(float(np.mean(error)), 5)
            row["rmse"] = round(float(np.sqrt(np.mean((mean - y) ** 2))), 5)
            row["p90_error"] = round(float(np.quantile(error, 0.9)), 5)
            variance = float(np.var(y))
            row["r2"] = (
                round(1.0 - float(np.mean((mean - y) ** 2)) / variance, 4) if variance > 0 else None
            )
            row["mae_over_sd"] = (
                round(row["mae"] / row["truth_sd"], 4) if row["truth_sd"] > 0 else None
            )
            row["usable"] = bool(row["mae"] <= target.threshold)
        out[target.name] = row
    return out


def evaluate_failures(
    predictor: FailurePredictor, rows: Sequence[Mapping[str, Any]]
) -> dict[str, Any]:
    """Held-out quality per failure class, and what the 0.95 gate would actually have done."""
    import numpy as np

    from pingala_surrogate.targets import DISCARD_P
    from pingala_surrogate.train import build_table

    table = build_table(rows)
    probs = predictor.predict(table.x)
    out: dict[str, Any] = {}
    for name in FAILURE_CLASSES:
        p = probs.get(name)
        if p is None:
            out[name] = {"modelled": False, "why": predictor.skipped.get(name, "not modelled")}
            continue
        y = np.nan_to_num(table.failures[name], nan=0.0)
        gated = p > DISCARD_P
        row: dict[str, Any] = {
            "modelled": True,
            "rows": int(y.size),
            "base_rate": round(float(np.mean(y)), 5),
            "brier": round(float(np.mean((p - y) ** 2)), 5),
            "error_rate": round(float(np.mean((p >= 0.5).astype(float) != y)), 5),
            "gate": DISCARD_P,
            "gated": int(gated.sum()),
            "gated_share": round(float(np.mean(gated)), 5),
            # the only number that matters for a gate: of the ones it would discard, how many
            # did not actually fail
            "gate_wrong": int((gated & (y < 0.5)).sum()),
            "gate_precision": round(
                float((gated & (y >= 0.5)).sum() / gated.sum()) if gated.sum() else 1.0, 5
            ),
            "recall_at_gate": round(
                float((gated & (y >= 0.5)).sum() / (y >= 0.5).sum()) if (y >= 0.5).any() else 0.0, 5
            ),
        }
        try:
            from sklearn.metrics import roc_auc_score

            if len(np.unique(y)) == 2:
                row["auc"] = round(float(roc_auc_score(y, p)), 4)
        except Exception:
            pass
        out[name] = row
    return out


# --------------------------------------------------------------------------------------- markdown


def _row(cells: Sequence[Any]) -> str:
    return "| " + " | ".join("" if c is None else str(c) for c in cells) + " |"


def error_table(metrics: Mapping[str, Any]) -> str:
    """The per-output error table as markdown."""
    head = [
        "output",
        "held-out rows",
        "error",
        "threshold",
        "inside?",
        "truth sd",
        "error / sd",
        "R²",
        "90% coverage",
    ]
    lines = [_row(head), _row(["---"] * len(head))]
    for target in TARGETS:
        row = metrics.get(target.name)
        if not row:
            lines.append(
                _row([f"`{target.name}`", "—", "not fitted", target.threshold, "—", "—", "—", "—",
                      "—"])
            )
            continue
        error = row.get("mae", row.get("error_rate"))
        lines.append(
            _row(
                [
                    f"`{target.name}`",
                    row["rows"],
                    f"{error:.4f}" if error is not None else "—",
                    f"{target.threshold:g}",
                    "yes" if row.get("usable") else "**no**",
                    f"{row['truth_sd']:.4f}",
                    row.get("mae_over_sd", "—"),
                    row.get("r2", "—"),
                    f"{row['coverage_90']:.3f}",
                ]
            )
        )
    return "\n".join(lines)


def failure_table(metrics: Mapping[str, Any]) -> str:
    """The failure-predictor table as markdown."""
    head = [
        "class",
        "hard?",
        "rows",
        "base rate",
        "AUC",
        "Brier",
        "gated at 0.95",
        "of those, really failed",
        "recall at gate",
    ]
    lines = [_row(head), _row(["---"] * len(head))]
    from pingala_surrogate.targets import HARD_CLASSES

    for name in FAILURE_CLASSES:
        row = metrics.get(name) or {}
        hard = "hard" if name in HARD_CLASSES else "soft"
        if not row.get("modelled"):
            lines.append(_row([f"`{name}`", hard, "—", "—", "—", "—", "not modelled",
                               row.get("why", ""), "—"]))
            continue
        lines.append(
            _row(
                [
                    f"`{name}`",
                    hard,
                    row["rows"],
                    f"{row['base_rate']:.3f}",
                    row.get("auc", "—"),
                    f"{row['brier']:.4f}",
                    f"{row['gated']} ({row['gated_share']:.3%})",
                    f"{row['gate_precision']:.3f}",
                    f"{row['recall_at_gate']:.3f}",
                ]
            )
        )
    return "\n".join(lines)


def summary(bundle: Bundle, metrics: Mapping[str, Any]) -> dict[str, Any]:
    """The few numbers a gate row needs."""
    usable = [name for name, row in metrics.items() if row.get("usable")]
    return {
        "kernel_version": bundle.kernel_version,
        "dataset_hash": bundle.dataset_hash,
        "rows": {
            "train": bundle.rows_train,
            "valid": bundle.rows_valid,
            "heldout": bundle.rows_heldout,
        },
        "targets_fitted": sorted(bundle.models),
        "targets_inside_threshold": sorted(usable),
        "targets_outside_threshold": sorted(set(bundle.models) - set(usable)),
    }


__all__ = ["error_table", "evaluate", "evaluate_failures", "failure_table", "summary"]
