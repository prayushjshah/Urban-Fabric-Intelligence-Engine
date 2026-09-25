"""Student 2: the expectation model — the expected form for a brief on a site.

It predicts what the teacher would have said: FSI, tallest height, mean block area and aspect,
open-space share, pedestrian share, and the three labels (dominant typology, street pattern, car
access). This is what feeds **parameter priors where we lack measurements** — never a replacement
for one (:mod:`.provenance`).

Inputs are the featurised (reading, site summary) pair (:mod:`.features`); the reading used in
training is the **rule reader's**, because that is what the engine has for certain at prediction
time, so the model does not quietly depend on the reader student being available.

Numbers whose spread is multiplicative (FSI, height, block area) are learned in log10 and returned
exponentiated, so a 10% error costs the same at FSI 0.5 as at FSI 8. Shares are learned directly and
clipped to 0-1.

Held-out error is reported against two baselines, so "the student learned something" is a claim with
a number behind it: **median** (predict the training median for everything) and, where the engine
already produces the quantity, **engine** (what the conformance run delivered).
"""

from __future__ import annotations

import json
import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from pingala_rnd.distil import DISTIL_VERSION
from pingala_rnd.distil.features import FEATURES_VERSION, N_FEATURES, feature_names, row
from pingala_rnd.distil.trees import (
    Binner,
    Booster,
    Classifier,
    Grid,
    fit_booster,
    fit_classifier,
)

STUDENT = "expectation/1.0.0"
#: numeric targets, and whether they are learned in log10
NUMERIC: dict[str, bool] = {
    "fsi": True,
    "height_max_m": True,
    "block_area_m2": True,
    "block_aspect": False,
    "open_share": False,
    "pedestrian_share": False,
}
SHARES = frozenset({"open_share", "pedestrian_share"})
LABELS = ("typology", "street_pattern", "car_access")
#: plausible output range per numeric target (a prediction outside it is clipped, never invented)
BOUNDS: dict[str, tuple[float, float]] = {
    "fsi": (0.05, 12.0),
    "height_max_m": (3.0, 400.0),
    "block_area_m2": (200.0, 200_000.0),
    "block_aspect": (1.0, 8.0),
    "open_share": (0.0, 0.95),
    "pedestrian_share": (0.0, 1.0),
}


def target_of(label: Mapping[str, Any], name: str) -> float | None:
    """The teacher's expected value for one numeric target, or ``None`` when it did not say."""
    node = label.get(name)
    if not isinstance(node, Mapping):
        return None
    value = node.get("expected")
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value)


def class_of(label: Mapping[str, Any], name: str) -> str | None:
    node = label.get(name)
    if not isinstance(node, Mapping):
        return None
    value = node.get("primary") if name == "typology" else node.get("value")
    return str(value) if value else None


# ------------------------------------------------------------------------------ the training table


@dataclass
class Table:
    """The featurised rows, the teacher's targets and the split, in one place."""

    ids: list[str] = field(default_factory=list)
    splits: list[str] = field(default_factory=list)
    x: np.ndarray = field(default_factory=lambda: np.zeros((0, N_FEATURES)))
    numeric: dict[str, np.ndarray] = field(default_factory=dict)
    labels: dict[str, list[str]] = field(default_factory=dict)

    def mask(self, split: str) -> np.ndarray:
        return np.asarray([s == split for s in self.splits], dtype=bool)


def build_table(items: Sequence[Mapping[str, Any]], labels: Mapping[str, Mapping[str, Any]],
                read: Callable[[str], Mapping[str, Any]]) -> Table:
    """Featurise every corpus item that has a teacher label. ``read`` is the brief reader used for
    the features (the rule reader in practice: what the engine has for certain)."""
    table = Table()
    rows: list[np.ndarray] = []
    numeric: dict[str, list[float]] = {name: [] for name in NUMERIC}
    label_cols: dict[str, list[str]] = {name: [] for name in LABELS}
    for item in items:
        got = labels.get(item["id"])
        if got is None:
            continue
        rows.append(row(read(item["brief"]["text"]), item.get("site")))
        table.ids.append(item["id"])
        table.splits.append(item["split"])
        for name in NUMERIC:
            value = target_of(got, name)
            numeric[name].append(math.nan if value is None else value)
        for name in LABELS:
            label_cols[name].append(class_of(got, name) or "")
    table.x = np.vstack(rows) if rows else np.zeros((0, N_FEATURES))
    table.numeric = {k: np.asarray(v, dtype=np.float64) for k, v in numeric.items()}
    table.labels = label_cols
    return table


# ------------------------------------------------------------------------------ the model


@dataclass
class ExpectationModel:
    """The trained student: one booster per number, one one-vs-rest classifier per label."""

    binner: Binner = field(default_factory=Binner)
    numeric: dict[str, Booster] = field(default_factory=dict)
    labels: dict[str, Classifier] = field(default_factory=dict)
    teacher_model: str = ""
    teacher_prompt: str = ""
    features: list[str] = field(default_factory=feature_names)
    trained_on: int = 0

    def predict_one(self, signals: Mapping[str, Any],
                    site: Mapping[str, Any] | None = None) -> dict[str, Any]:
        return self.predict([(signals, site)])[0]

    def predict(self, pairs: Sequence[tuple[Mapping[str, Any], Mapping[str, Any] | None]]
                ) -> list[dict[str, Any]]:
        if not pairs:
            return []
        x = np.vstack([row(s, site) for s, site in pairs])
        xb = self.binner.apply(x)
        out: list[dict[str, Any]] = [{} for _ in pairs]
        for name, booster in self.numeric.items():
            raw = booster.predict(xb)
            values = np.power(10.0, raw) if NUMERIC.get(name) else raw
            lo, hi = BOUNDS[name]
            values = np.clip(values, lo, hi)
            for i, value in enumerate(values):
                out[i][name] = round(float(value), 4)
        for name, clf in self.labels.items():
            for i, value in enumerate(clf.predict(xb)):
                out[i][name] = value
        return out

    def to_json(self) -> dict[str, Any]:
        return {
            "version": DISTIL_VERSION, "student": STUDENT, "features_version": FEATURES_VERSION,
            "features": self.features, "trained_on": self.trained_on,
            "teacher_model": self.teacher_model, "teacher_prompt": self.teacher_prompt,
            "binner": {"edges": self.binner.edges},
            "numeric": {k: v.to_json() for k, v in self.numeric.items()},
            "labels": {k: v.to_json() for k, v in self.labels.items()},
        }

    @classmethod
    def from_json(cls, doc: Mapping[str, Any]) -> ExpectationModel:
        got = list(doc.get("features") or [])
        if got and got != feature_names():
            raise ValueError(
                "this model was trained on a different feature list: retrain it "
                f"({len(got)} columns saved, {N_FEATURES} now)")
        return cls(
            binner=Binner(list((doc.get("binner") or {}).get("edges") or [])),
            numeric={k: Booster.from_json(v) for k, v in (doc.get("numeric") or {}).items()},
            labels={k: Classifier.from_json(v) for k, v in (doc.get("labels") or {}).items()},
            teacher_model=str(doc.get("teacher_model") or ""),
            teacher_prompt=str(doc.get("teacher_prompt") or ""),
            features=got or feature_names(),
            trained_on=int(doc.get("trained_on") or 0),
        )

    def provenance(self) -> dict[str, Any]:
        from pingala_rnd.distil.provenance import stamp

        return stamp(STUDENT, self.teacher_model or "unknown", self.teacher_prompt or "unknown")


#: one training row in TUNE_EVERY is kept back to choose the number of trees
TUNE_EVERY = 5


def tuning_mask(ids: Sequence[str], train_mask: np.ndarray) -> np.ndarray:
    """A deterministic slice **of the training split** kept back to choose the tree count.

    Early stopping has to score rows the trees were not fitted on, and it must not be the held-out
    split: choosing the number of trees on the held-out rows would let them shape the model, which
    is exactly the leak the held-out split exists to prevent. So the tuning rows come out of the
    training half, picked by a stable hash of the item id (nothing random, nothing per-run).
    """
    from pingala_rnd.conformance.build import stable_seed
    from pingala_rnd.distil import DISTIL_SEED

    picked = np.asarray([stable_seed(DISTIL_SEED, "tune", i) % TUNE_EVERY == 0 for i in ids],
                        dtype=bool)
    return picked & train_mask


def train(table: Table, *, teacher_model: str = "", teacher_prompt: str = "",
          rounds: int = 150, rate: float = 0.08, max_depth: int = 3,
          min_leaf: int = 8) -> tuple[ExpectationModel, dict[str, Any]]:
    """Fit the student on the **training** split only.

    The held-out split is never read here, not even to stop early: the tree count is chosen on a
    tuning slice carved out of the training rows (:func:`tuning_mask`).
    """
    train_mask, held_mask = table.mask("train"), table.mask("heldout")
    if not train_mask.any():
        raise ValueError("no training rows")
    tune_mask = tuning_mask(table.ids, train_mask)
    fit_mask = train_mask & ~tune_mask
    if not fit_mask.any():
        fit_mask, tune_mask = train_mask, np.zeros_like(train_mask)
    binner = Binner.fit(table.x[fit_mask])
    model = ExpectationModel(binner=binner, teacher_model=teacher_model,
                             teacher_prompt=teacher_prompt,
                             trained_on=int(fit_mask.sum()))
    info: dict[str, Any] = {
        "rows": {"train": int(train_mask.sum()), "fit": int(fit_mask.sum()),
                 "tuning": int(tune_mask.sum()), "heldout": int(held_mask.sum())},
        "numeric": {}, "labels": {},
    }
    for name, in_log in NUMERIC.items():
        y_all = table.numeric[name]
        seen = np.isfinite(y_all) & fit_mask
        if int(seen.sum()) < 40:
            info["numeric"][name] = {"skipped": "fewer than 40 labelled rows",
                                     "rows": int(seen.sum())}
            continue
        y = np.log10(np.clip(y_all[seen], 1e-6, None)) if in_log else y_all[seen]
        sub = Grid.of(binner.apply(table.x[seen]), binner.n_bins)
        valid = None
        vs = np.isfinite(y_all) & tune_mask
        if int(vs.sum()) >= 20:
            vy = np.log10(np.clip(y_all[vs], 1e-6, None)) if in_log else y_all[vs]
            valid = (binner.apply(table.x[vs]), vy)
        booster, one = fit_booster(sub, y, rounds=rounds, rate=rate, max_depth=max_depth,
                                   min_leaf=min_leaf, valid=valid)
        model.numeric[name] = booster
        info["numeric"][name] = {**one, "rows": int(seen.sum())}
    for name in LABELS:
        col = np.asarray(table.labels[name])
        seen = (col != "") & fit_mask
        if int(seen.sum()) < 40 or len(set(col[seen])) < 2:
            info["labels"][name] = {"skipped": "too few labelled rows or one class only",
                                    "rows": int(seen.sum())}
            continue
        sub = Grid.of(binner.apply(table.x[seen]), binner.n_bins)
        valid = None
        vs = (col != "") & tune_mask
        if int(vs.sum()) >= 20:
            valid = (binner.apply(table.x[vs]), list(col[vs]))
        clf, one = fit_classifier(sub, list(col[seen]), rounds=rounds, rate=rate,
                                 max_depth=max_depth, min_leaf=min_leaf, valid=valid)
        model.labels[name] = clf
        info["labels"][name] = {**one, "rows": int(seen.sum())}
    return model, info


# ------------------------------------------------------------------------------ measuring


def _median_baseline(y: np.ndarray, in_log: bool) -> float:
    values = y[np.isfinite(y)]
    if values.size == 0:
        return math.nan
    if in_log:
        return float(10 ** np.median(np.log10(np.clip(values, 1e-6, None))))
    return float(np.median(values))


def score(model: ExpectationModel, table: Table, split: str = "heldout",
          delivered: Mapping[str, Mapping[str, Any]] | None = None) -> dict[str, Any]:
    """Held-out error per target, against two baselines.

    * **median** — predict the training median for everything. The floor: a model that does not beat
      this has learned nothing.
    * **engine** — what the engine actually delivered for that scenario (:mod:`.delivered`, from the
      shared experiment records). The one that matters: a prior is only worth having if it is closer
      to what a competent designer would do than the engine already is.

    Numbers are scored by the **median absolute log10 ratio** (``mdlr``: 0.0 = exact, 0.1 = about
    26% out) as well as the plain median absolute error, because a ratio is what a designer feels.
    Labels are scored by exact agreement.
    """
    mask = table.mask(split)
    train_mask = table.mask("train")
    out: dict[str, Any] = {"split": split, "rows": int(mask.sum()), "numeric": {}, "labels": {}}
    if not mask.any():
        return out
    engine = dict(delivered or {})
    out["engine_rows"] = sum(1 for i, cid in enumerate(table.ids) if mask[i] and cid in engine)
    predictions = None
    for name, in_log in NUMERIC.items():
        if name not in model.numeric:
            continue
        y_all = table.numeric[name]
        seen = np.isfinite(y_all) & mask
        if not seen.any():
            continue
        if predictions is None:
            xb = model.binner.apply(table.x)
            predictions = {k: (np.power(10.0, b.predict(xb)) if NUMERIC[k] else b.predict(xb))
                           for k, b in model.numeric.items()}
        got = np.clip(predictions[name][seen], *BOUNDS[name])
        want = y_all[seen]
        base = _median_baseline(y_all[np.isfinite(y_all) & train_mask], in_log)
        row: dict[str, Any] = {
            "rows": int(seen.sum()),
            "mdlr": _mdlr(got, want),
            "mdlr_median_baseline": _mdlr(np.full_like(want, base), want),
            "mae": round(float(np.median(np.abs(got - want))), 4),
            "mae_median_baseline": round(float(np.median(np.abs(base - want))), 4),
        }
        if engine:
            ids = [cid for i, cid in enumerate(table.ids) if seen[i]]
            pairs = [(g, w, engine.get(cid, {}).get(name))
                     for cid, g, w in zip(ids, got, want, strict=True)]
            usable = [(g, w, float(e)) for g, w, e in pairs
                      if isinstance(e, int | float) and not isinstance(e, bool)]
            if len(usable) >= 20:
                row["engine_rows"] = len(usable)
                row["mdlr_on_engine_rows"] = _mdlr(
                    np.array([g for g, _, _ in usable]), np.array([w for _, w, _ in usable]))
                row["mdlr_engine_baseline"] = _mdlr(
                    np.array([e for _, _, e in usable]), np.array([w for _, w, _ in usable]))
        out["numeric"][name] = row
    for name, clf in model.labels.items():
        col = np.asarray(table.labels[name])
        seen = (col != "") & mask
        if not seen.any():
            continue
        got = clf.predict(model.binner.apply(table.x[seen]))
        want = list(col[seen])
        hits = sum(1 for a, b in zip(got, want, strict=True) if a == b)
        train_col = col[(col != "") & train_mask]
        common = max(set(train_col), key=list(train_col).count) if train_col.size else ""
        row = {
            "rows": int(seen.sum()),
            "agreement": round(hits / len(want), 4),
            "commonest_baseline": round(sum(1 for b in want if b == common) / len(want), 4),
            "commonest": common,
        }
        if engine:
            ids = [cid for i, cid in enumerate(table.ids) if seen[i]]
            pairs = [(g, w, engine.get(cid, {}).get(name))
                     for cid, g, w in zip(ids, got, want, strict=True)]
            usable = [(g, w, str(e)) for g, w, e in pairs if isinstance(e, str) and e]
            if len(usable) >= 20:
                row["engine_rows"] = len(usable)
                row["agreement_on_engine_rows"] = round(
                    sum(1 for g, w, _ in usable if g == w) / len(usable), 4)
                row["engine_baseline"] = round(
                    sum(1 for _, w, e in usable if e == w) / len(usable), 4)
        out["labels"][name] = row
    return out


def _mdlr(got: np.ndarray, want: np.ndarray) -> float:
    """Median absolute log10 ratio; shares are compared additively (a ratio is meaningless at 0)."""
    ok = np.isfinite(got) & np.isfinite(want) & (want > 0) & (got > 0)
    if not ok.any():
        return math.nan
    return round(float(np.median(np.abs(np.log10(got[ok] / want[ok])))), 4)


def save(model: ExpectationModel, path: Path) -> str:
    from pingala_rnd.distil.trees import save_model

    return save_model(model.to_json(), path)


def load(path: Path) -> ExpectationModel:
    return ExpectationModel.from_json(json.loads(path.read_text(encoding="utf-8")))


__all__ = [
    "BOUNDS",
    "LABELS",
    "NUMERIC",
    "SHARES",
    "STUDENT",
    "ExpectationModel",
    "Table",
    "build_table",
    "class_of",
    "load",
    "save",
    "score",
    "target_of",
    "train",
]
