"""Fit the ranking's **default** weight units to the teacher's preference pairs.

Bradley-Terry (logistic on the pair difference), which is the right size for this data: seven
numbers plus one, on the objective scores the engine already computes. No deep model, nothing
searched against the held-out split.

**What is fitted, and what is not.** The engine's weight of an objective is
``units / total units``, where ``units = default + one per ask of the brief``
(:func:`pingala_generator.scoring.ranking.brief_weights`). Only the **default** part is fitted: the
number the engine reaches for when the brief is silent. The brief's asks keep their current force,
because the fitted defaults are normalised to **mean 1** — the same total default mass as today's
one-unit-each. A brief that states a density, a height or a character therefore still moves the
weights exactly as much as it does now, and a fitted default can never override a stated value, a
safety floor or a code limit in Comply: those are hard checks and the compliance gate, which sit
*before* the weighted score in ``rank_key``.

**The model.** For two options of one study, with objective scores ``s`` and the brief's ask units
``a``::

    logit P(A > B) = beta * sum_k (d_k + a_k) * (s_A[k] - s_B[k])

The brief's ask units ``a`` are given, not fitted, so they enter as a per-pair offset. The free
parameters are the seven default units ``d`` and one temperature ``beta``, and the fit is a plain
deterministic **projected** gradient descent with backtracking: after every step ``d`` is projected
back onto "mean 1, inside the unit band", which is what keeps the total default mass — and so the
force of the brief's asks — exactly where it is today. No randomness and no subsampling: the same
pairs give byte-identical weights.

Ridge toward today's equal defaults (``(d_k - 1)^2``) keeps the weights interpretable and stops one
objective running away on a thin slice of pairs. Its strength is chosen on a **tuning slice carved
out of the training pairs** by a stable hash of the scenario id — never on the held-out split.

Each scenario's pairs are weighted ``1 / (its pairs)`` so a scenario with more decisive pairs does
not count for more than one with fewer.
"""

from __future__ import annotations

import hashlib
import json
import math
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np

from pingala_rnd.rank import RANK_VERSION

WEIGHTS_VERSION = "rank-weights/1.0.0"
#: the objective order the weights are reported in (the engine's own ``ranking.ORDER``)
ORDER: tuple[str, ...] = ("yield", "character_match", "walkability", "open_space", "realism",
                          "light", "context_fit")
#: a fitted default unit stays inside this band: no objective is switched off (a ranking that
#: ignores an objective entirely cannot explain itself, and collapses the option set)
UNIT_MIN, UNIT_MAX = 0.25, 3.0
#: ridge strengths tried; the tuning slice picks one (ties -> the larger, i.e. the more
#: conservative, closer to today's equal weights)
LAMBDAS: tuple[float, ...] = (0.003, 0.01, 0.03, 0.1, 0.3, 1.0)
#: share of the training scenarios held back to choose the ridge strength
TUNING_SHARE = 0.2
#: which pairs to fit on, also chosen on the tuning slice: every decisive pair, or only the pairs
#: that involve an option the teacher ranks best in its set — the ones that decide what is *shown*
#: rather than the order of the also-rans
PAIR_SETS: tuple[str, ...] = ("all", "best_vs_rest")
MAX_ITERS = 4000
TOL = 1e-10


def _hash01(*parts: str) -> float:
    """A stable 0-1 number from strings (no randomness, no seed state)."""
    digest = hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()[:8]
    return int(digest, 16) / 0xFFFFFFFF


def tuning_ids(ids: Sequence[str], share: float = TUNING_SHARE) -> set[str]:
    """The tuning slice of the training scenarios (a stable hash, never the held-out split)."""
    return {sid for sid in ids if _hash01("rank-tuning", sid) < share}


# ------------------------------------------------------------------------------ design matrix


def design(pairs: Sequence[Mapping[str, Any]], order: Sequence[str] = ORDER
           ) -> tuple[np.ndarray, np.ndarray, np.ndarray, list[str]]:
    """(X, offset, weight, scenario ids) of the decisive pairs, oriented so A is the winner."""
    rows, offsets, weights, ids = [], [], [], []
    per_scenario: dict[str, int] = {}
    for p in pairs:
        per_scenario[str(p["id"])] = per_scenario.get(str(p["id"]), 0) + 1
    for p in pairs:
        sign = 1.0 if p["winner"] == "a" else -1.0
        ds = p["ds"]
        asks = p.get("ask_units") or {}
        row = [sign * float(ds.get(k, 0.0)) for k in order]
        rows.append(row)
        offsets.append(sum(float(asks.get(k, 0.0)) * sign * float(ds.get(k, 0.0)) for k in order))
        weights.append(1.0 / per_scenario[str(p["id"])])
        ids.append(str(p["id"]))
    if not rows:
        return np.zeros((0, len(order))), np.zeros(0), np.zeros(0), []
    return (np.asarray(rows, dtype=float), np.asarray(offsets, dtype=float),
            np.asarray(weights, dtype=float), ids)


def project(d: np.ndarray) -> np.ndarray:
    """The nearest point with **mean 1** inside the unit band (alternating projections).

    The shift is additive, not a rescaling, so the differences between the units — which are what
    the ranking reads — survive it.
    """
    out = np.asarray(d, dtype=float)
    for _ in range(50):
        out = out + (1.0 - float(np.mean(out)))
        clipped = np.clip(out, UNIT_MIN, UNIT_MAX)
        if np.allclose(clipped, out, atol=1e-12) and abs(float(np.mean(clipped)) - 1.0) < 1e-12:
            return np.asarray(clipped, dtype=float)
        out = clipped
    return np.asarray(np.clip(out, UNIT_MIN, UNIT_MAX), dtype=float)


def _utility(theta: np.ndarray, x: np.ndarray, off: np.ndarray) -> np.ndarray:
    """``sum_k (d_k + a_k) * ds_k`` per pair; positive = ordered the teacher's way."""
    return np.asarray(x @ theta[:-1] + off, dtype=float)


def _nll(theta: np.ndarray, x: np.ndarray, off: np.ndarray, w: np.ndarray, lam: float) -> float:
    d, logb = theta[:-1], theta[-1]
    z = math.exp(min(30.0, float(logb))) * _utility(theta, x, off)
    loss = float(np.sum(w * np.logaddexp(0.0, -z)) / np.sum(w))  # -log sigmoid(z), stable
    return loss + lam * float(np.sum((d - 1.0) ** 2))


def _grad(theta: np.ndarray, x: np.ndarray, off: np.ndarray, w: np.ndarray, lam: float
          ) -> np.ndarray:
    d, logb = theta[:-1], theta[-1]
    beta = math.exp(min(30.0, float(logb)))
    u = _utility(theta, x, off)
    z = beta * u
    s = 1.0 / (1.0 + np.exp(np.clip(z, -60, 60)))  # sigma(-z)
    total = float(np.sum(w))
    gd = -beta * (x * (w * s)[:, None]).sum(axis=0) / total + 2 * lam * (d - 1.0)
    gb = -float(np.sum(w * s * z)) / total  # dz/dlog(beta) = z
    return np.append(gd, gb)


def _descend(x: np.ndarray, off: np.ndarray, w: np.ndarray, lam: float, n: int
             ) -> tuple[np.ndarray, dict[str, Any]]:
    """Deterministic projected gradient descent with backtracking (no randomness anywhere).

    The units are projected back onto "mean 1, inside the band" after every step, so the fit can
    only move *which* objective weighs more, never the total default mass — that is what keeps the
    brief's asks as strong as they are today.
    """
    theta = np.append(np.ones(n), 0.0)  # today's weights, beta = 1
    step, loss, improvement = 1.0, _nll(theta, x, off, w, lam), 0.0
    iters = 0
    while iters < MAX_ITERS:
        iters += 1
        g = _grad(theta, x, off, w, lam)
        moved = False
        for _ in range(60):
            cand = theta - step * g
            cand = np.append(project(cand[:-1]), min(30.0, float(cand[-1])))
            got = _nll(cand, x, off, w, lam)
            if got <= loss - TOL:
                theta, improvement, loss = cand, loss - got, got
                step *= 1.3
                moved = True
                break
            step *= 0.5
        if not moved or improvement < TOL:
            break
    return theta, {"iterations": iters, "loss": round(loss, 8), "step": step}


def accuracy(theta: np.ndarray, x: np.ndarray, off: np.ndarray, w: np.ndarray) -> float | None:
    """Share of pairs (scenario-weighted) the weighting orders the teacher's way."""
    if not len(x):
        return None
    return round(float(np.sum(w * (_utility(theta, x, off) > 0)) / np.sum(w)), 4)


def _units(theta: np.ndarray, order: Sequence[str]) -> tuple[dict[str, float], dict[str, Any]]:
    """The fitted default units (already mean 1 and inside the band) with the fit's own numbers."""
    d = np.asarray(theta[:-1], dtype=float)
    beta = math.exp(min(30.0, float(theta[-1])))
    if not np.all(np.isfinite(d)):
        return ({k: 1.0 for k in order}, {"ok": False, "reason": "not_finite", "beta": beta})
    out = project(d)
    return ({k: round(float(out[i]), 4) for i, k in enumerate(order)},
            {"ok": True, "beta": round(beta, 6),
             # beta at the floor means the pairs said nothing a linear weighting can use: the
             # fit found no preference and the weights stay where they were
             "flat": beta < 1e-3,
             "raw": {k: round(float(d[i]), 4) for i, k in enumerate(order)},
             "clamped": sorted(k for i, k in enumerate(order)
                               if abs(float(out[i]) - UNIT_MIN) < 1e-9
                               or abs(float(out[i]) - UNIT_MAX) < 1e-9)})


# ------------------------------------------------------------------------------ re-ranking


#: today's weighting: one default unit per objective
EQUAL_UNITS: dict[str, float] = dict.fromkeys(ORDER, 1.0)


def utility(option: Mapping[str, Any], units: Mapping[str, float]) -> float:
    """The weighted overall of one option under ``units`` as the default weight units.

    Rounded exactly the way the engine rounds it: each **weight** to 4 places
    (``ranking.brief_weights``), then ``ranking.overall`` to 4 and ``scores.overall`` to 3
    (``objectives.r3``). ``rank_key`` compares that last number and falls back to the seed when two
    options tie on it, so an off-line order computed from unrounded weights disagrees with the
    engine's in about one scenario in a hundred — exactly the kind of small lie this measurement
    cannot afford."""
    applicable = [k for k in option["objectives"] if k in option["scores"]]
    ask = option.get("ask_units") or {}
    u = {k: float(units.get(k, 1.0)) + float(ask.get(k, 0.0)) for k in applicable}
    total = sum(u.values())
    if not total:
        return 0.0
    got = sum(round(u[k] / total, 4) * float(option["scores"][k]) for k in applicable)
    return round(round(got, 4), 3)


def shown(options: Sequence[Mapping[str, Any]], units: Mapping[str, float]) -> Mapping[str, Any]:
    """The option the gallery shows first: ``rank_key`` order (gate, then the weighted overall)."""
    return min(options, key=lambda o: (tuple(o["gate"]), -utility(o, units), int(o["seed"])))


def top_agreement(rows: Sequence[Mapping[str, Any]], units: Mapping[str, float]) -> float | None:
    """Share of scenarios whose shown option is one the teacher's expectations rank best."""
    hits = [1 if shown(r["options"], units).get("teacher_best") else 0
            for r in rows if r.get("options")]
    return round(sum(hits) / len(hits), 4) if hits else None


# ------------------------------------------------------------------------------ the fit


def fit_weights(built: Mapping[str, Any], order: Sequence[str] = ORDER,
                lambdas: Sequence[float] = LAMBDAS) -> dict[str, Any]:
    """Fit the default units on the trainable pairs of ``built`` (``rank pairs`` output)."""
    trainable = [p for p in built["pairs"] if p.get("trainable")]
    train_ids = sorted({str(p["id"]) for p in trainable})
    tune = tuning_ids(train_ids)
    inner = [p for p in trainable if str(p["id"]) not in tune]
    outer = [p for p in trainable if str(p["id"]) in tune]
    tuning_rows = [r for sid, r in (built.get("scenarios") or {}).items() if sid in tune]
    chosen: dict[str, Any] = {"lambda": None, "pairs": None, "tuning_agreement": None,
                              "tuning_accuracy": None, "tried": []}
    if inner and outer:
        for which in PAIR_SETS:
            fit_on = [p for p in inner if which == "all" or p.get("touches_best")]
            xo, oo, wo, _ = design(outer, order)
            if not fit_on:
                continue
            xi, oi, wi, _ = design(fit_on, order)
            for lam in lambdas:
                theta, _ = _descend(xi, oi, wi, lam, len(order))
                got = accuracy(theta, xo, oo, wo)
                units, _detail = _units(theta, order)
                agree = top_agreement(tuning_rows, units)
                chosen["tried"].append({"lambda": lam, "pairs": which, "tuning_agreement": agree,
                                        "tuning_accuracy": got, "units": units})
                # Two criteria, both from the tuning slice: the top-option agreement (what the
                # report shows) and then the pair accuracy, which is far finer grained — an
                # agreement over a few dozen scenarios moves in steps of a few points, so several
                # settings tie on it and the tie would otherwise always go to the most conservative
                # one, which is the same as not fitting at all. A remaining exact tie goes to the
                # later setting (the larger lambda, then the narrower pair set).
                score = (agree if agree is not None else -1.0, got if got is not None else -1.0)
                best = (chosen["tuning_agreement"]
                        if chosen["tuning_agreement"] is not None else -1.0,
                        chosen["tuning_accuracy"]
                        if chosen["tuning_accuracy"] is not None else -1.0)
                if chosen["lambda"] is None or score >= best:
                    chosen["lambda"], chosen["pairs"] = lam, which
                    chosen["tuning_agreement"], chosen["tuning_accuracy"] = agree, got
    lam = chosen["lambda"] if chosen["lambda"] is not None else LAMBDAS[len(LAMBDAS) // 2]
    which = chosen["pairs"] or "all"
    fit_pairs = [p for p in trainable if which == "all" or p.get("touches_best")]
    x, off, w, _ = design(fit_pairs, order)
    theta, run = _descend(x, off, w, lam, len(order)) if len(x) else (
        np.append(np.ones(len(order)), 0.0), {"iterations": 0, "loss": None, "step": None})
    units, detail = _units(theta, order)
    heldout = [p for p in built["pairs"]
               if p.get("kind") == "decisive" and p.get("split") == "heldout"]
    xh, oh, wh, _ = design(heldout, order)
    return {
        "version": WEIGHTS_VERSION,
        "rank": RANK_VERSION,
        "units": units,
        "provenance": {
            "source": "fitted",
            "rule": "Bradley-Terry on the teacher's preference pairs over the eight options; "
                    "default units only, mean 1, so the brief's asks keep their force",
            "pairs": len(trainable),
            "scenarios": len(train_ids),
            "ties_excluded": sum(1 for p in built["pairs"] if p.get("kind") == "tie"),
            "fit_date": time.strftime("%Y-%m-%d"),
            "teacher_prompt": built.get("teacher_prompt"),
            "teacher_model": built.get("teacher_model"),
            "pairs_version": built.get("version"),
            "dump_label": built.get("label"),
            "split": "train",
        },
        "fit": {
            "lambda": lam,
            "pairs": which,
            "fitted_on_pairs": len(fit_pairs),
            "chosen_on": "top-option agreement then pair accuracy on a tuning slice of the "
                         "training scenarios (stable hash; the held-out split is never read)",
            "tuning": chosen, "descent": run, "beta": detail.get("beta"),
            "raw_units": detail.get("raw"), "clamped": detail.get("clamped"),
            "ok": detail.get("ok", True), "reason": detail.get("reason"),
            "flat": detail.get("flat"),
            "unit_band": [UNIT_MIN, UNIT_MAX],
            "pair_accuracy_train": accuracy(theta, x, off, w),
            "pair_accuracy_heldout": accuracy(theta, xh, oh, wh),
            "heldout_pairs": len(heldout),
            "equal_weight_accuracy_train": accuracy(
                np.append(np.ones(len(order)), 0.0), x, off, w),
            "equal_weight_accuracy_heldout": accuracy(
                np.append(np.ones(len(order)), 0.0), xh, oh, wh),
        },
    }


def save_weights(fitted: Mapping[str, Any], path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(fitted, indent=1, default=str), encoding="utf-8")
    return path


__all__ = ["EQUAL_UNITS", "LAMBDAS", "ORDER", "PAIR_SETS", "TUNING_SHARE", "UNIT_MAX", "UNIT_MIN",
           "WEIGHTS_VERSION", "accuracy", "design", "fit_weights", "project", "save_weights",
           "shown", "top_agreement", "tuning_ids", "utility"]
