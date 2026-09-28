"""What the fitted weights change: agreement, the design's checks, and the diversity of shapes.

Everything here re-ranks the **stored** option sets, which is exact rather than an approximation
(see :mod:`pingala_rnd.rank`): the search never reads the weights, so the eight options are the
same and only their order moves. Every number is reported for the training and the **held-out**
split side by side, and the held-out split is the judge.

* **Top-option agreement**: the share of scenarios where the option shown first is one the
  teacher's expectations rank best — its checks passed, then how close it is
  (:func:`~pingala_rnd.rank.pairs.preference`), within :data:`~pingala_rnd.rank.pairs.MARGIN`.
  ``strict`` is the stricter version: the single best option of the set.
* **Oracle and hard checks on the design**: the harness's own checks
  (:mod:`pingala_rnd.conformance.checks`) evaluated on whichever option the weighting shows first.
  The hard rate must not fall — it covers the stated values and the safety floors.
* **Diversity**: whether the ranking collapses the option set onto one morphology. Two views:
  *within-set rank* (where the shown option sits among its own eight on each form feature — a
  ranking that always picks the lowest-FSI option has mean 0 and spread 0) and *across scenarios*
  (the entropy of the shown typology and street pattern, and the commonest share).
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from pingala_rnd.rank import RANK_VERSION
from pingala_rnd.rank.fit import EQUAL_UNITS, ORDER, shown, utility
from pingala_rnd.rank.pairs import CHECK_TOL, MARGIN

REPORT_VERSION = "rank-report/1.0.0"
#: form features whose within-set position says whether the ranking collapsed onto one shape
FORM_NUMBERS: tuple[str, ...] = ("fsi", "height_max_m", "block_area_m2", "open_share",
                                 "pedestrian_share", "coverage", "orientation_entropy",
                                 "height_mean_m", "tower_share", "court_blocks")
FORM_LABELS: tuple[str, ...] = ("typology_dominant", "street_pattern")


# ------------------------------------------------------------------------------ measures


def _rank_in_set(options: Sequence[Mapping[str, Any]], chosen: Mapping[str, Any], key: str
                 ) -> float | None:
    """Where the chosen option sits among its own set on ``key``: 0 lowest, 1 highest."""
    values = [o["form"].get(key) for o in options]
    numbers = [float(v) for v in values if isinstance(v, int | float)]
    got = chosen["form"].get(key)
    if len(numbers) < 2 or not isinstance(got, int | float):
        return None
    lo, hi = min(numbers), max(numbers)
    if hi - lo <= 0:
        return None
    return round((float(got) - lo) / (hi - lo), 4)


def _entropy(counts: Counter[str]) -> float | None:
    total = sum(counts.values())
    if total <= 0 or len(counts) <= 1:
        return 0.0 if total else None
    h = -sum((n / total) * math.log(n / total) for n in counts.values())
    return round(h / math.log(len(counts)), 4)


def _mean(xs: Sequence[float]) -> float | None:
    return round(sum(xs) / len(xs), 4) if xs else None


def _sd(xs: Sequence[float]) -> float | None:
    if len(xs) < 2:
        return None
    mean = sum(xs) / len(xs)
    return round(math.sqrt(sum((x - mean) ** 2 for x in xs) / (len(xs) - 1)), 4)


def _label_spread(counts: Counter[str]) -> dict[str, Any]:
    """How many kinds of one categorical form feature the ranking actually shows."""
    total = sum(counts.values())
    commonest = counts.most_common(1)[0] if counts else (None, 0)
    return {"entropy": _entropy(counts), "commonest": commonest[0], "kinds": len(counts),
            "commonest_share": round(commonest[1] / total, 4) if total else None}


def measure(rows: Sequence[Mapping[str, Any]], units: Mapping[str, float]) -> dict[str, Any]:
    """Agreement, checks and diversity of one weighting over a set of scenarios."""
    agree, strict, oracle_p, oracle_j, hard_p, hard_j = 0, 0, 0, 0, 0, 0
    avoidable = unavoidable = 0
    ranks: dict[str, list[float]] = {k: [] for k in FORM_NUMBERS}
    values: dict[str, list[float]] = {k: [] for k in FORM_NUMBERS}
    labels: dict[str, Counter[str]] = {k: Counter() for k in FORM_LABELS}
    places: Counter[str] = Counter()
    moved = 0
    for row in rows:
        options = row["options"]
        if not options:
            continue
        top = shown(options, units)
        agree += 1 if top.get("teacher_best") else 0
        if row.get("best_agreement") is not None and top.get("agreement") is not None:
            strict += 1 if (
                abs(float(top["checks"] or 0.0) - float(row["best_checks"] or 0.0)) < CHECK_TOL
                and abs(float(top["agreement"]) - float(row["best_agreement"])) < 1e-9
            ) else 0
        oracle_p += int(top["oracle_pass"])
        oracle_j += int(top["oracle_judged"])
        hard_p += int(top["hard_pass"])
        hard_j += int(top["hard_judged"])
        if top.get("hard_fail"):
            # a hard check the shown option fails while another option of the same set passes it:
            # the compliance gate only covers code and user *constraints*, so a design that misses
            # a stated amount can still be shown first
            avoidable += 1 if any(not o.get("hard_fail") for o in options) else 0
            unavoidable += 1 if all(o.get("hard_fail") for o in options) else 0
        moved += 1 if int(top["place"]) != 0 else 0
        places[str(top["place"])] += 1
        for k in FORM_NUMBERS:
            pos = _rank_in_set(options, top, k)
            if pos is not None:
                ranks[k].append(pos)
            got = top["form"].get(k)
            if isinstance(got, int | float):
                values[k].append(float(got))
        for k in FORM_LABELS:
            got = top["form"].get(k)
            if got:
                labels[k][str(got)] += 1
    n = len(rows)
    return {
        "scenarios": n,
        "agreement": round(agree / n, 4) if n else None,
        "agreement_strict": round(strict / n, 4) if n else None,
        "oracle": {"pass": oracle_p, "judged": oracle_j,
                   "rate": round(oracle_p / oracle_j, 4) if oracle_j else None},
        "hard": {"pass": hard_p, "judged": hard_j,
                 "rate": round(hard_p / hard_j, 4) if hard_j else None,
                 # scenarios whose shown option fails a hard check: could another option of the
                 # same set have passed it, or does every option fail?
                 "scenarios_failing_avoidably": avoidable,
                 "scenarios_failing_unavoidably": unavoidable},
        "shown_not_the_engines": round(moved / n, 4) if n else None,
        "shown_place": dict(sorted(places.items())),
        "diversity": {
            "within_set_rank": {k: {"mean": _mean(v), "sd": _sd(v), "n": len(v)}
                                for k, v in ranks.items()},
            "across_scenarios_sd": {k: _sd(v) for k, v in values.items()},
            "labels": {k: _label_spread(c) for k, c in labels.items()},
            "index": _mean([s for s in (_sd(ranks[k]) for k in FORM_NUMBERS) if s is not None]),
        },
    }


# ------------------------------------------------------------------------------ the report


def bounds(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """What the ranking could ever be worth: the best and the worst option of each set.

    This is what "the ranking is costing us" means, and it does not depend on any weighting: the
    oracle rate if the set's best-checking option were always shown, and if its worst were.
    """
    best_p, worst_p, judged, best_agree, best_checks = 0, 0, 0, [], []
    for row in rows:
        options = row["options"]
        if not options:
            continue
        best_p += max(int(o["oracle_pass"]) for o in options)
        worst_p += min(int(o["oracle_pass"]) for o in options)
        judged += max(int(o["oracle_judged"]) for o in options)
        agrees = [o["agreement"] for o in options if o["agreement"] is not None]
        if agrees:
            best_agree.append(max(agrees))
        checks = [o["checks"] for o in options if o.get("checks") is not None]
        if checks:
            best_checks.append(max(checks))
    return {"oracle_best_of_the_set": round(best_p / judged, 4) if judged else None,
            "oracle_worst_of_the_set": round(worst_p / judged, 4) if judged else None,
            "mean_best_checks": _mean(best_checks), "mean_best_agreement": _mean(best_agree)}


def per_metric(rows: Sequence[Mapping[str, Any]], units: Mapping[str, float]) -> dict[str, Any]:
    """Where a re-ranking can help at all, metric by metric.

    ``any_option`` is the share of scenarios in which **some** option of the set passes the
    teacher's check for that metric. Where it is low, no weighting can fix the metric: the option
    set does not contain a design that would pass, and only the generator can change that.
    """
    out: dict[str, Any] = {}
    seen: list[str] = []
    for row in rows:
        for o in row["options"]:
            for metric in (o.get("passes") or {}):
                if metric not in seen:
                    seen.append(metric)
    for metric in sorted(seen):
        judged = [r for r in rows
                  if r["options"] and metric in (r["options"][0].get("passes") or {})]
        if not judged:
            continue
        any_option = sum(1 for r in judged
                         if any((o.get("passes") or {}).get(metric) for o in r["options"]))
        before = sum(1 for r in judged
                     if (shown(r["options"], EQUAL_UNITS).get("passes") or {}).get(metric))
        after = sum(1 for r in judged
                    if (shown(r["options"], units).get("passes") or {}).get(metric))
        out[metric] = {"scenarios": len(judged),
                       "any_option": round(any_option / len(judged), 4),
                       "shown_before": round(before / len(judged), 4),
                       "shown_after": round(after / len(judged), 4)}
    return out


#: the metrics a predicted form can be compared on (the teacher's own numeric ones)
PREDICTED_NUMBERS: tuple[str, ...] = ("fsi", "height_max_m", "block_area_m2", "open_share",
                                     "pedestrian_share")


def pseudo_answer(predicted: Mapping[str, Any]) -> dict[str, Any]:
    """A predicted form written in the shape of a teacher answer, so the same closeness applies.

    The band is a point (``lo == hi == expected``), which the oracle's own widening turns into a
    narrow band: a prediction is a point estimate, not a range the way the teacher's answers are."""
    out: dict[str, Any] = {}
    for key in PREDICTED_NUMBERS:
        value = predicted.get(key)
        if isinstance(value, int | float) and not isinstance(value, bool) and float(value) > 0:
            out[key] = {"expected": float(value), "lo": float(value), "hi": float(value)}
    if predicted.get("typology"):
        out["typology"] = {"primary": predicted["typology"], "acceptable": []}
    if predicted.get("street_pattern"):
        out["street_pattern"] = {"value": predicted["street_pattern"]}
    return out


def expectation_lever(rows: Sequence[Mapping[str, Any]],
                      predict: Any) -> dict[str, Any] | None:
    """What an objective that measured *distance to the expected form* could be worth.

    A diagnostic, not a shipped ranking: instead of a weighting of the seven objective scores, the
    option is chosen by how close its delivered form is to the form the **distilled expectation
    student** predicts for that brief on that site (the student from
    ``docs/research/distillation/README.md`` §4 — in process, no token cost, and it never saw the
    held-out scenarios). The compliance gate still decides first. If this beats the fitted weighting
    it says the ranking's limit is the *features*, not the weights.
    """
    from pingala_rnd.rank.pairs import option_agreement

    if predict is None:
        return None
    agree = oracle_p = oracle_j = 0
    used = 0
    for row in rows:
        options = row.get("options") or []
        predicted = predict(row)
        if not options or not predicted:
            continue
        answer = pseudo_answer(predicted)
        if not answer:
            continue
        used += 1

        def closeness(option: Mapping[str, Any], answer: Mapping[str, Any] = answer,
                      row: Mapping[str, Any] = row) -> float:
            got = option_agreement(answer, row.get("covered") or [], option["form"])["agreement"]
            return float(got) if got is not None else 0.0

        top = min(options, key=lambda o: (tuple(o["gate"]), -closeness(o), int(o["seed"])))
        agree += 1 if top.get("teacher_best") else 0
        oracle_p += int(top["oracle_pass"])
        oracle_j += int(top["oracle_judged"])
    if not used:
        return None
    return {"scenarios": used, "agreement": round(agree / used, 4),
            "oracle": {"pass": oracle_p, "judged": oracle_j,
                       "rate": round(oracle_p / oracle_j, 4) if oracle_j else None}}


def paired(rows: Sequence[Mapping[str, Any]], before: Mapping[str, float],
           after: Mapping[str, float]) -> dict[str, Any]:
    """Scenario by scenario: where the weighting changed what is shown, did it help or hurt?

    A difference of a couple of points in a rate over a few hundred scenarios can be noise, and the
    paired counts are the honest way to see it: only the scenarios whose shown option actually moved
    can carry any effect at all. ``sign_test_p`` is the two-sided exact binomial p-value on the
    better/worse counts under "a change is as likely to help as to hurt".
    """
    changed = better = worse = neutral = 0
    oracle_delta = 0
    for row in rows:
        options = row.get("options") or []
        if not options:
            continue
        was, now = shown(options, before), shown(options, after)
        if was["variant_id"] == now["variant_id"]:
            continue
        changed += 1
        oracle_delta += int(now["oracle_pass"]) - int(was["oracle_pass"])
        if bool(now.get("teacher_best")) == bool(was.get("teacher_best")):
            neutral += 1
        elif now.get("teacher_best"):
            better += 1
        else:
            worse += 1
    return {"scenarios_whose_shown_option_changed": changed,
            "now_teacher_best": better, "no_longer_teacher_best": worse,
            "same_either_way": neutral, "oracle_checks_gained": oracle_delta,
            "sign_test_p": _sign_test(better, worse)}


def _sign_test(better: int, worse: int) -> float | None:
    """Two-sided exact binomial p-value for ``better`` of ``better + worse``, at p = 0.5."""
    n = better + worse
    if n == 0:
        return None
    total = 2.0 ** n
    tail = 0.0
    for k in range(0, min(better, worse) + 1):
        tail += math.comb(n, k)
    return round(min(1.0, 2.0 * tail / total), 4)


#: the conformance harness's own rates, as ``iterate`` names them
ITERATE_ROWS: tuple[tuple[str, str], ...] = (
    ("Hard checks, the design", "overall.hard_original"),
    ("Hard checks, after the edit", "overall.hard_edit"),
    ("Hard checks, all", "overall.all_hard"),
    ("Oracle checks, the design", "overall.oracle_original"),
    ("Oracle checks, the edit", "overall.oracle_edit"),
    ("Oracle checks, all", "overall.all_oracle"),
)


def iterate_table(got: Mapping[str, Any]) -> str:
    """The harness's own before/after table from ``reports/iterate-<label>.json``."""
    delta = got.get("delta") or {}
    lines = [f"{got.get('scenarios')} held-out scenarios, label `{got.get('label')}` against "
             f"baseline `{got.get('baseline')}`, the scenarios both runs completed.", "",
             "| Checks | Baseline | With the fitted weights | Change |", "|---|---|---|---|"]
    for name, key in ITERATE_ROWS:
        row = delta.get(key) or {}
        change = row.get("change")
        moved = ("no change" if change in (0, 0.0, None)
                 else f"**{change * 100:+.1f} pt**")
        lines.append(f"| {name} | {_pct(row.get('before'))} | {_pct(row.get('after'))} | {moved} |")
    return "\n".join(lines)


def build_report(ws: Any, label: str, built: Mapping[str, Any], weights: Mapping[str, Any],
                 predict: Any = None, iterate: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Before (equal defaults) and after (fitted defaults), per split."""
    units = {k: float(v) for k, v in (weights.get("units") or {}).items()}
    rows = list(built["scenarios"].values())
    splits = {"train": [r for r in rows if r["split"] == "train"],
              "heldout": [r for r in rows if r["split"] == "heldout"],
              "all": rows}
    out: dict[str, Any] = {
        "version": REPORT_VERSION, "rank": RANK_VERSION, "label": label,
        "pairs_version": built.get("version"), "weights_version": weights.get("version"),
        "units": {"before": EQUAL_UNITS, "after": units},
        "provenance": weights.get("provenance"),
        "fit": weights.get("fit"),
        "pairs": built.get("summary"),
        "iterate": dict(iterate) if iterate else None,
        "margin": MARGIN,
        "splits": {},
    }
    for name, group in splits.items():
        before = measure(group, EQUAL_UNITS)
        after = measure(group, units)
        out["splits"][name] = {"before": before, "after": after,
                               "change": _change(before, after),
                               "bounds": bounds(group),
                               "expectation_lever": expectation_lever(group, predict),
                               "paired": paired(group, EQUAL_UNITS, units),
                               "per_metric": per_metric(group, units),
                               "tiers": _by_tier(group, units)}
    # the self-check the whole off-line measurement rests on: with today's equal default units, the
    # re-ranking must reproduce the option the engine actually showed (place 0) in every scenario
    mismatch = [str(r["id"]) for r in rows
                if r["options"] and int(shown(r["options"], EQUAL_UNITS)["place"]) != 0]
    out["self_check"] = {"scenarios": len(rows), "equal_units_reproduce_the_engine":
                         len(rows) - len(mismatch), "mismatches": mismatch[:20]}
    heldout = out["splits"]["heldout"]
    out["summary"] = {
        "equal_units_reproduce_the_engine": f"{len(rows) - len(mismatch)}/{len(rows)}",
        "scenarios": {k: v["before"]["scenarios"] for k, v in out["splits"].items()},
        "heldout_agreement": {"before": heldout["before"]["agreement"],
                              "after": heldout["after"]["agreement"]},
        "heldout_agreement_strict": {"before": heldout["before"]["agreement_strict"],
                                     "after": heldout["after"]["agreement_strict"]},
        "heldout_oracle_design": {"before": heldout["before"]["oracle"]["rate"],
                                  "after": heldout["after"]["oracle"]["rate"]},
        "heldout_hard_design": {"before": heldout["before"]["hard"]["rate"],
                                "after": heldout["after"]["hard"]["rate"]},
        "heldout_diversity_index": {"before": heldout["before"]["diversity"]["index"],
                                    "after": heldout["after"]["diversity"]["index"]},
        "heldout_bounds": heldout["bounds"],
        "heldout_paired": heldout["paired"],
        "heldout_expectation_lever": heldout["expectation_lever"],
        "train_agreement": {"before": out["splits"]["train"]["before"]["agreement"],
                            "after": out["splits"]["train"]["after"]["agreement"]},
        "units": units,
    }
    return out


def _change(before: Mapping[str, Any], after: Mapping[str, Any]) -> dict[str, Any]:
    def d(a: Any, b: Any) -> float | None:
        return None if a is None or b is None else round(float(b) - float(a), 4)

    return {
        "agreement": d(before["agreement"], after["agreement"]),
        "agreement_strict": d(before["agreement_strict"], after["agreement_strict"]),
        "oracle": d(before["oracle"]["rate"], after["oracle"]["rate"]),
        "hard": d(before["hard"]["rate"], after["hard"]["rate"]),
        "diversity_index": d(before["diversity"]["index"], after["diversity"]["index"]),
    }


def _by_tier(rows: Sequence[Mapping[str, Any]], units: Mapping[str, float]) -> dict[str, Any]:
    out = {}
    for tier in sorted({str(r["tier"]) for r in rows}):
        group = [r for r in rows if str(r["tier"]) == tier]
        before, after = measure(group, EQUAL_UNITS), measure(group, units)
        out[tier] = {"scenarios": len(group),
                     "agreement": [before["agreement"], after["agreement"]],
                     "oracle": [before["oracle"]["rate"], after["oracle"]["rate"]],
                     "hard": [before["hard"]["rate"], after["hard"]["rate"]]}
    return out


# ------------------------------------------------------------------------------ markdown


def _pct(x: Any) -> str:
    return "—" if x is None else f"{float(x) * 100:.1f}%"


def _num(x: Any) -> str:
    return "—" if x is None else f"{float(x):.3f}"


def _pairs_table(report: Mapping[str, Any]) -> str:
    pairs = report.get("pairs") or {}
    got = pairs.get("pairs") or {}
    by_split = pairs.get("pairs_by_split") or {}
    lines = [
        "| Pairs | Count |", "|---|---|",
        f"| Scenarios with an option set and a teacher answer | **{pairs.get('scenarios')}** |",
        f"| Decisive pairs | **{got.get('decisive')}** |",
        f"| — decided by the teacher's own checks "
        f"| {got.get('decided_by_the_teachers_checks')} |",
        f"| — decided by how close it is (the same checks) "
        f"| {got.get('decided_by_closeness')} |",
        f"| Ties (counted, never trained on) | {got.get('tie')} |",
        f"| Dropped: the compliance gate decides them | {got.get('gated')} |",
        f"| **Trainable** (decisive, training split, not a frozen benchmark id) "
        f"| **{got.get('trainable')}** |",
    ]
    for split in ("train", "heldout"):
        d = by_split.get(split) or {}
        lines.append(f"| `{split}`: decisive / ties | {d.get('decisive')} / {d.get('tie')} |")
    return "\n".join(lines)


def tables(report: Mapping[str, Any]) -> dict[str, str]:
    """The evidence tables, keyed by the marker they fill in the markdown."""
    units = report["summary"]["units"]
    fit = report.get("fit") or {}
    rows = [f"| `{k}` | 1.00 | **{units.get(k, 1.0):.2f}** |" for k in ORDER]
    weights_table = ("| Objective | Default unit before | Fitted |\n|---|---|---|\n"
                     + "\n".join(rows))
    p = report.get("provenance") or {}
    weights_table += (
        f"\n\n`source: fitted`, {p.get('pairs')} preference pairs from {p.get('scenarios')} "
        f"training briefs, fitted {p.get('fit_date')}, teacher `{p.get('teacher_model')}` prompt "
        f"`{p.get('teacher_prompt')}`, ridge {fit.get('lambda')} chosen on the tuning slice, "
        f"beta {fit.get('beta')}. Pair accuracy, training: "
        f"{_pct(fit.get('equal_weight_accuracy_train'))} -> "
        f"**{_pct(fit.get('pair_accuracy_train'))}**; held out: "
        f"{_pct(fit.get('equal_weight_accuracy_heldout'))} -> "
        f"**{_pct(fit.get('pair_accuracy_heldout'))}** ({fit.get('heldout_pairs')} pairs, never "
        "fitted on).")
    lines = ["| Measure | Training | Held out |", "|---|---|---|"]
    for name, key in (("Top-ranked option is one the teacher ranks best", "agreement"),
                      ("Top-ranked option is the teacher's single best", "agreement_strict")):
        tr, ho = report["splits"]["train"], report["splits"]["heldout"]
        lines.append(f"| {name} | {_pct(tr['before'][key])} -> **{_pct(tr['after'][key])}** "
                     f"| {_pct(ho['before'][key])} -> **{_pct(ho['after'][key])}** |")
    for name, path in (("Oracle checks, the design", ("oracle", "rate")),
                       ("Hard checks, the design", ("hard", "rate"))):
        tr, ho = report["splits"]["train"], report["splits"]["heldout"]
        lines.append(
            f"| {name} | {_pct(tr['before'][path[0]][path[1]])} -> "
            f"**{_pct(tr['after'][path[0]][path[1]])}** | "
            f"{_pct(ho['before'][path[0]][path[1]])} -> "
            f"**{_pct(ho['after'][path[0]][path[1]])}** |")
    tr, ho = report["splits"]["train"], report["splits"]["heldout"]
    lines.append(
        f"| _Oracle checks if the set's **best** option were always shown (the ceiling)_ "
        f"| _{_pct(tr['bounds']['oracle_best_of_the_set'])}_ "
        f"| _{_pct(ho['bounds']['oracle_best_of_the_set'])}_ |")
    lines.append(
        f"| _Oracle checks if its **worst** option were always shown (the floor)_ "
        f"| _{_pct(tr['bounds']['oracle_worst_of_the_set'])}_ "
        f"| _{_pct(ho['bounds']['oracle_worst_of_the_set'])}_ |")
    trp, hop = tr.get("paired") or {}, ho.get("paired") or {}
    lines.append(
        f"| Scenarios whose shown option the fit changed "
        f"| {trp.get('scenarios_whose_shown_option_changed')} of {tr['before']['scenarios']} "
        f"| {hop.get('scenarios_whose_shown_option_changed')} of {ho['before']['scenarios']} |")
    lines.append(
        f"| — of those, now the teacher's best / no longer / same either way "
        f"| {trp.get('now_teacher_best')} / {trp.get('no_longer_teacher_best')} / "
        f"{trp.get('same_either_way')} (sign test p = {trp.get('sign_test_p')}) "
        f"| {hop.get('now_teacher_best')} / {hop.get('no_longer_teacher_best')} / "
        f"{hop.get('same_either_way')} (sign test p = {hop.get('sign_test_p')}) |")
    tr_lever, ho_lever = tr.get("expectation_lever"), ho.get("expectation_lever")
    if tr_lever or ho_lever:
        lines.append(
            f"| **Diagnostic:** ranked by distance to the **expected form** instead — agreement "
            f"| {_pct((tr_lever or {}).get('agreement'))} "
            f"| **{_pct((ho_lever or {}).get('agreement'))}** |")
        lines.append(
            f"| **Diagnostic:** the same, oracle checks on the design "
            f"| {_pct(((tr_lever or {}).get('oracle') or {}).get('rate'))} "
            f"| **{_pct(((ho_lever or {}).get('oracle') or {}).get('rate'))}** |")
    lines.append(f"| Diversity index (spread of the shown shapes) "
                 f"| {_num(tr['before']['diversity']['index'])} -> "
                 f"**{_num(tr['after']['diversity']['index'])}** "
                 f"| {_num(ho['before']['diversity']['index'])} -> "
                 f"**{_num(ho['after']['diversity']['index'])}** |")
    div = ho["after"]["diversity"]["labels"]
    dbefore = ho["before"]["diversity"]["labels"]
    dlines = ["| Shown across the held-out scenarios | Before | After |", "|---|---|---|"]
    for k in FORM_LABELS:
        dlines.append(f"| `{k}`: kinds / entropy / commonest share "
                      f"| {dbefore[k]['kinds']} / {_num(dbefore[k]['entropy'])} / "
                      f"{_pct(dbefore[k]['commonest_share'])} "
                      f"| {div[k]['kinds']} / {_num(div[k]['entropy'])} / "
                      f"{_pct(div[k]['commonest_share'])} |")
    mlines = ["| The teacher's check | Some option of the set passes | Shown, before -> after |",
              "|---|---|---|"]
    for metric, d in (ho.get("per_metric") or {}).items():
        mlines.append(f"| `{metric}` ({d['scenarios']} scenarios) | {_pct(d['any_option'])} "
                      f"| {_pct(d['shown_before'])} -> **{_pct(d['shown_after'])}** |")
    out = {"rank:weights": weights_table, "rank:results": "\n".join(lines),
           "rank:diversity": "\n".join(dlines), "rank:pairs": _pairs_table(report),
           "rank:reach": "\n".join(mlines)}
    if report.get("iterate"):
        out["rank:iterate"] = iterate_table(report["iterate"])
    return out


def write_markdown(report: Mapping[str, Any], path: Path) -> Path:
    """Fill the ``<!-- rank:x -->`` markers of an existing markdown file."""
    text = path.read_text("utf-8") if path.is_file() else ""
    for marker, table in tables(report).items():
        start, end = f"<!-- {marker} -->", f"<!-- /{marker} -->"
        if start in text and end in text:
            head, rest = text.split(start, 1)
            _, tail = rest.split(end, 1)
            text = f"{head}{start}\n{table}\n{end}{tail}"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


__all__ = [
    "EQUAL_UNITS",
    "FORM_LABELS",
    "FORM_NUMBERS",
    "ITERATE_ROWS",
    "REPORT_VERSION",
    "bounds",
    "build_report",
    "expectation_lever",
    "iterate_table",
    "measure",
    "paired",
    "per_metric",
    "shown",
    "tables",
    "utility",
    "write_markdown",
]
