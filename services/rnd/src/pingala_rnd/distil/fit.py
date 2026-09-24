"""Fitting the engine's own free parameters to the teacher's expectations.

The owner's framing applied to the engine itself: *change your weights so your model generates the
same results as the frontier model*. The engine has a table of hand-picked last-resort numbers
(``builder.NO_DATA``) and a few hand-picked quantile choices (``estimate.CUE_QUANTILE``). Nobody
measured those; they were guessed. This module fits them to what the teacher expects, on the
**training** split only, and writes them as distilled priors
(:mod:`pingala_intent.distilled.priors`).

**Only a gap is fitted.** Every rule below is restricted to the training rows where the brief says
nothing about the quantity — a prior is what to believe when the designer did not say and nothing
was measured. A row whose brief states the value is excluded, because on that row the answer is the
brief's, not the teacher's.

**Every rule is stated, not tuned.** Each parameter is fitted by one written rule (the median, a
quantile, the commonest label), never by searching for the value that happens to score best on the
conformance checks. A search would be overfitting dressed as fitting: the held-out split is the
judge, and it only judges honestly if nothing looked at it.

The effect is then measured with the conformance harness, on the **held-out** split::

    pingala rnd conformance iterate --label distil-1 --baseline final --split heldout

Hard checks must not regress below 99.9%: a prior that breaks what the brief stated is not an
improvement, it is a bug, and the harness is what says so.
"""

from __future__ import annotations

import math
import statistics
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from pingala_intent.distilled.priors import Priors

from pingala_rnd.distil.expectation import class_of, target_of

FITTER = "fit/1.0.0"

#: the engine's free parameters this module fits, and the teacher label each one answers to
FITTED = (
    "open_space_ratio",
    "pedestrian_only_share",
    "car_access_level",
    "fsi_target",
    "height_max",
    "height_mean",
    "size_min",
    "size_max",
    "organicness",
)
#: the fewest labelled rows a prior needs; below this the engine keeps its own number
MIN_ROWS = 40


def _median(values: Sequence[float]) -> float | None:
    got = [v for v in values if isinstance(v, int | float) and math.isfinite(v)]
    return float(statistics.median(got)) if got else None


def _quantile(values: Sequence[float], q: float) -> float | None:
    got = sorted(v for v in values if isinstance(v, int | float) and math.isfinite(v))
    if not got:
        return None
    if len(got) == 1:
        return float(got[0])
    pos = q * (len(got) - 1)
    lo = math.floor(pos)
    hi = min(lo + 1, len(got) - 1)
    return float(got[lo] + (got[hi] - got[lo]) * (pos - lo))


def _commonest(values: Sequence[str]) -> str | None:
    got = [v for v in values if v]
    if not got:
        return None
    return max(sorted(set(got)), key=got.count)


def silent_about(item: Mapping[str, Any], *keys: str) -> bool:
    """Whether the brief says nothing about any of ``keys`` (the grammar's own ground truth)."""
    stated = (item.get("brief") or {}).get("stated") or {}
    return not any(stated.get(k) is not None for k in keys)


def percentile_rank(values: Sequence[float], value: float) -> float | None:
    """Where ``value`` sits in ``values``, as a share 0-1: how a quantile choice is carried over."""
    got = sorted(v for v in values if isinstance(v, int | float) and math.isfinite(v))
    if not got:
        return None
    below = sum(1 for v in got if v < value)
    same = sum(1 for v in got if v == value)
    return round(min(1.0, max(0.0, (below + same / 2) / len(got))), 3)


# ------------------------------------------------------------------------------ the rules


class Rule:
    """One free parameter, the teacher label it answers to, and the written rule that fits it."""

    def __init__(self, key: str, label: str, how: str,
                 fit: Callable[[list[Any]], Any], silent_keys: tuple[str, ...] = ()) -> None:
        self.key = key
        self.label = label
        self.how = how
        self.fit = fit
        self.silent_keys = silent_keys


def _height_mean(values: list[Any]) -> Any:
    """The mean height as a share of the tallest, from the engine's own ratio of the two."""
    from pingala_intent.builder import NO_DATA

    tallest = _median(values)
    if tallest is None:
        return None
    ratio = float(NO_DATA["height_mean"]) / float(NO_DATA["height_max"])
    return round(tallest * ratio, 2)


def _organicness(values: list[Any]) -> Any:
    """The organicness of the street pattern the teacher expects **on average**.

    The engine writes one number where the teacher expects a distribution of patterns, so the prior
    is the expectation of that distribution: each pattern's band of street-orientation entropy has
    a midpoint, the midpoints are averaged by how often the teacher expects each pattern, and the
    result goes through the engine's own entropy -> organicness mapping. Nothing is invented: the
    bands are the harness's (``measure.street_pattern``) and the mapping is the ranking's
    (``builder._organicness``).

    Taking the commonest pattern instead would throw the mixture away, and for the widest band
    (grid spans most of the entropy range) its midpoint is close to meaningless on its own.
    """
    from pingala_intent.builder import _organicness as to_organicness

    from pingala_rnd.conformance.measure import street_pattern

    seen = [str(v) for v in values if v]
    if not seen:
        return None
    grid = [e / 1000 for e in range(1, 1001)]
    bands: dict[str, list[float]] = {}
    for e in grid:
        bands.setdefault(street_pattern(e), []).append(e)
    total = 0.0
    weight = 0.0
    for pattern in sorted(set(seen)):
        band = bands.get(pattern)
        if not band:
            continue
        share = seen.count(pattern) / len(seen)
        total += share * band[len(band) // 2]
        weight += share
    if weight <= 0:
        return None
    return round(float(to_organicness(total / weight)), 3)


RULES: tuple[Rule, ...] = (
    Rule("open_space_ratio", "open_share",
         "the median open-space share the teacher expects when the brief does not ask for one",
         _median, ("open_space_min",)),
    Rule("pedestrian_only_share", "pedestrian_share",
         "the median pedestrian-street share the teacher expects when the brief says nothing "
         "about cars or walking",
         _median, ("car_free",)),
    Rule("car_access_level", "car_access",
         "the car access the teacher expects most often when the brief does not say",
         lambda vs: _commonest([str(v) for v in vs]), ("car_free",)),
    Rule("fsi_target", "fsi",
         "the median FSI the teacher expects when the brief states no amount at all",
         _median, ("fsi", "units", "population", "bua_m2")),
    Rule("height_max", "height_max_m",
         "the median tallest height the teacher expects when the brief states no height",
         _median, ("height_max_m", "storeys_max")),
    Rule("height_mean", "height_max_m",
         "the same median tallest height, times the engine's own mean-to-tallest ratio",
         _height_mean, ("height_max_m", "storeys_max")),
    Rule("size_min", "block_area_m2",
         "the 25th percentile of the block area the teacher expects",
         lambda vs: round(float(_quantile(vs, 0.25) or 0.0)) or None),
    Rule("size_max", "block_area_m2",
         "the 75th percentile of the block area the teacher expects",
         lambda vs: round(float(_quantile(vs, 0.75) or 0.0)) or None),
    Rule("organicness", "street_pattern",
         "the organicness of the street pattern the teacher expects on average (each pattern's "
         "entropy band weighted by how often it is expected), through the engine's own mappings",
         _organicness),
)

#: brief cues whose quantile of the measured distribution is a free choice
#: (``estimate.CUE_QUANTILE``), and the teacher label that says what the cue should deliver
CUE_LABELS: dict[str, tuple[str, tuple[str, ...]]] = {
    "car-free": ("pedestrian_share", ("car_free",)),
    "pedestrian": ("pedestrian_share", ()),
    "green": ("open_share", ()),
}


def fit_cue_quantiles(items: Sequence[Mapping[str, Any]],
                      labels: Mapping[str, Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
    """The quantile each brief cue asks for, carried across from the teacher's own distribution.

    A cue's quantile says "give me the value at this point of the measured distribution". We cannot
    read the measured library here, but the teacher's expectations are a distribution of the same
    quantity, so the quantile is the **percentile rank** of the median value the teacher expects on
    the rows carrying that cue, within its expectations over every training row. That transfers the
    *choice* without borrowing the teacher's *numbers* — which is the point: the numbers must still
    come from the measured places.
    """
    out: dict[str, dict[str, Any]] = {}
    for cue, (label, _) in CUE_LABELS.items():
        everywhere: list[float] = []
        with_cue: list[float] = []
        for item in items:
            got = labels.get(item["id"])
            if got is None or item["split"] != "train":
                continue
            value = target_of(got, label)
            if value is None:
                continue
            everywhere.append(value)
            if _has_cue(item, cue):
                with_cue.append(value)
        middle = _median(with_cue)
        if middle is None or len(with_cue) < MIN_ROWS:
            out[cue] = {"skipped": f"{len(with_cue)} rows with the cue (need {MIN_ROWS})"}
            continue
        rank = percentile_rank(everywhere, middle)
        out[cue] = {"quantile": rank, "rows": len(with_cue), "of": len(everywhere),
                    "median_expected": round(middle, 4)}
    return out


def _has_cue(item: Mapping[str, Any], cue: str) -> bool:
    brief = item.get("brief") or {}
    stated = brief.get("stated") or {}
    text = str(brief.get("text") or "").lower()
    if cue == "car-free":
        return bool(stated.get("car_free")) or "car-free" in text or "car free" in text
    if cue == "pedestrian":
        return "walkab" in text or "pedestrian" in text or "on foot" in text
    if cue == "green":
        return "green" in text or "leafy" in text or "greenery" in text
    return False


# ------------------------------------------------------------------------------ the fit


def fit(items: Sequence[Mapping[str, Any]], labels: Mapping[str, Mapping[str, Any]], *,
        teacher_model: str = "", teacher_prompt: str = "",
        min_rows: int = MIN_ROWS) -> tuple[Priors, dict[str, Any]]:
    """Fit every rule on the **training** split. Returns the priors and a report of each fit."""
    by_id = {i["id"]: i for i in items}
    report: dict[str, Any] = {"fitter": FITTER, "parameters": {}, "cue_quantiles": {}}
    values: dict[str, Any] = {}
    rows: dict[str, int] = {}
    notes: dict[str, str] = {}
    for rule in RULES:
        gathered: list[Any] = []
        for cid, label in labels.items():
            item = by_id.get(cid)
            if item is None or item["split"] != "train":
                continue
            if rule.silent_keys and not silent_about(item, *rule.silent_keys):
                continue
            got = (class_of(label, rule.label) if rule.label in ("car_access", "street_pattern")
                   else target_of(label, rule.label))
            if got is not None:
                gathered.append(got)
        before = _engine_value(rule.key)
        if len(gathered) < min_rows:
            report["parameters"][rule.key] = {
                "skipped": f"{len(gathered)} labelled rows (need {min_rows})",
                "engine_keeps": before}
            continue
        fitted = rule.fit(gathered)
        if fitted is None:
            report["parameters"][rule.key] = {"skipped": "the rule had no answer",
                                              "engine_keeps": before}
            continue
        values[rule.key] = fitted
        rows[rule.key] = len(gathered)
        notes[rule.key] = f"Fitted as {rule.how}."
        report["parameters"][rule.key] = {
            "before": before, "after": fitted, "rows": len(gathered),
            "label": rule.label, "how": rule.how,
            "change": _change(before, fitted),
        }
    cues = fit_cue_quantiles(items, labels)
    report["cue_quantiles"] = cues
    for cue, got in cues.items():
        if got.get("quantile") is None:
            continue
        key = f"cue_quantile.{cue}"
        values[key] = got["quantile"]
        rows[key] = int(got["rows"])
        notes[key] = (f"Fitted as the point of the teacher's own distribution of "
                      f"{CUE_LABELS[cue][0]} that a '{cue}' brief lands on.")
    report["train_rows"] = sum(
        1 for cid in labels if (by_id.get(cid) or {}).get("split") == "train")
    report["heldout_rows_untouched"] = sum(
        1 for cid in labels if (by_id.get(cid) or {}).get("split") == "heldout")
    priors = Priors(values=values, rows=rows, notes=notes, student=FITTER,
                    teacher_model=teacher_model, teacher_prompt=teacher_prompt)
    return priors, report


def _engine_value(key: str) -> Any:
    """What the engine uses today, so a report says what actually changed."""
    from pingala_intent.builder import NO_DATA

    if key == "car_access_level":
        return "full"
    got = NO_DATA.get(key)
    return got if isinstance(got, int | float | str) else None


def _change(before: Any, after: Any) -> str:
    if isinstance(before, int | float) and isinstance(after, int | float) and before:
        return f"x{after / before:.2f}"
    return f"{before!r} -> {after!r}"


__all__ = [
    "CUE_LABELS",
    "FITTED",
    "FITTER",
    "MIN_ROWS",
    "RULES",
    "Rule",
    "fit",
    "fit_cue_quantiles",
    "percentile_rank",
    "silent_about",
]
