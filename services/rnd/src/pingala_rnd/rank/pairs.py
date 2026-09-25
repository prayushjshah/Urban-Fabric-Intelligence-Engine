"""Preference pairs over a scenario's eight options, from the teacher's expectations.

Pairs, not absolute scores (``docs/ml/flywheel-plan.md`` rule 6): for each stored option set, which
of two options the teacher's expectation prefers. The teacher is a **machine metric** — it filters,
it never labels a design good (rule 3) — and the brief stays in charge:

* a metric the brief **states** is ``covered`` by a hard check and is left out entirely: a stated
  value is ground truth and not the teacher's to judge (the same rule the conformance report uses);
* a pair whose two options differ on the **compliance gate** (``rank_key``: compliant first, then
  fewer violations) is dropped: the engine decides those before any weight is read, so they carry
  no information about the weights;
* ``car_access`` is dropped: the oracle reads it from the *intent*, so it is the same for every
  option and no re-ranking can change it.

Every metric's closeness and confidence is one **written rule**, never searched (the same
discipline as ``pingala rnd distil fit``):

============  ==================================================================================
closeness     1.0 inside the oracle's own widened band (:func:`~pingala_rnd.conformance.checks
              ._band`); outside it, a graded distance from the nearest edge — in log10 for the
              multiplicative metrics (a factor of 2 out scores 0) and absolute for the shares
              (0.25 out scores 0). ``typology``: 1.0 for the primary, 0.75 for one the teacher
              called acceptable (both **pass** the oracle check, so grading can only prefer the
              teacher's own first choice, never turn a pass into a fail), 0 otherwise.
              ``street_pattern``: 1.0 for the expected value, 0.5 where one side is ``mixed``
              (it lies between grid and organic), 0 otherwise.
confidence    How much room the teacher left itself. Numbers: ``1 / (1 + spread)`` where
              ``spread`` is the band width over the expected value (shares: over 0.2), clamped to
              [0.2, 1]. ``typology``: ``1 / (1 + acceptable alternatives)``. ``street_pattern``:
              1.0 — it offered one value and no alternative.
============  ==================================================================================

**Two levels, in order** (:func:`preference`). First the teacher's own **checks**: the
confidence-weighted share of its accept/reject bands the option passes — the thing the oracle rate
counts, so it decides first. Then, among options that pass exactly the same checks, the graded
**agreement**: the confidence-weighted mean of the closenesses, because 10% outside a band is better
than twice outside it and a pass/fail count cannot see that. A pair is **decisive** when the checks
differ at all, or when the agreements differ by more than :data:`MARGIN`; otherwise it is a **tie**.
Ties are counted and kept out of training.
"""

from __future__ import annotations

import itertools
import json
import math
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from pingala_rnd.conformance.checks import (
    CHECKS_VERSION,
    ORACLE_LABELS,
    ORACLE_NUMERIC,
    SHARE_METRICS,
    _band,
)
from pingala_rnd.rank import RANK_VERSION

#: a pair is decisive only beyond this difference in teacher agreement (both are 0-1)
MARGIN = 0.02
#: any difference in the teacher's own checks counts (a check passes or it does not)
CHECK_TOL = 1e-9
#: a multiplicative metric a factor of 2 outside the band scores 0
LOG_SPAN = math.log10(2.0)
#: a share this far outside the band scores 0
SHARE_SPAN = 0.25
#: the reference width a share's band is judged against, for confidence
SHARE_REF = 0.2
#: metrics the teacher speaks to that a re-ranking can actually move (car access comes from the
#: intent, identical for every option of a study)
METRICS: tuple[str, ...] = (*ORACLE_NUMERIC, "typology", "street_pattern")
PAIRS_VERSION = "rank-pairs/1.0.0"

assert set(METRICS) <= {*ORACLE_NUMERIC, *ORACLE_LABELS}


# ------------------------------------------------------------------------------ closeness


def _closeness_number(metric: str, exp: Mapping[str, Any], got: float | None
                      ) -> tuple[float, float] | None:
    """(closeness, confidence) of a numeric metric, or ``None`` when there is no expectation."""
    try:
        lo, hi, expected = float(exp["lo"]), float(exp["hi"]), float(exp["expected"])
    except (KeyError, TypeError, ValueError):
        return None
    blo, bhi = _band(lo, hi, metric)
    share = metric in SHARE_METRICS
    spread = (hi - lo) / (SHARE_REF if share else max(abs(expected), 1e-6))
    confidence = min(1.0, max(0.2, 1.0 / (1.0 + spread)))
    if got is None:
        return 0.0, confidence
    if blo <= got <= bhi:
        return 1.0, confidence
    edge = blo if got < blo else bhi
    if share:
        close = 1.0 - abs(got - edge) / SHARE_SPAN
    elif got <= 0 or edge <= 0:
        close = 0.0
    else:
        close = 1.0 - abs(math.log10(got / edge)) / LOG_SPAN
    return max(0.0, min(1.0, close)), confidence


def _closeness_typology(exp: Mapping[str, Any], got: Any) -> tuple[float, float] | None:
    primary = exp.get("primary")
    if not primary:
        return None
    acceptable = [x for x in (exp.get("acceptable") or []) if x and x != primary]
    confidence = 1.0 / (1.0 + len(acceptable))
    close = 1.0 if got == primary else (0.75 if got in acceptable else 0.0)
    return close, confidence


def _closeness_pattern(exp: Mapping[str, Any], got: Any) -> tuple[float, float] | None:
    want = exp.get("value")
    if not want:
        return None
    if got == want:
        return 1.0, 1.0
    between = {"mixed"}
    if (got in between and want in ("grid", "organic")) or (
        want in between and got in ("grid", "organic")
    ):
        return 0.5, 1.0
    return 0.0, 1.0


def option_agreement(answer: Mapping[str, Any], covered: Sequence[str],
                     measured: Mapping[str, Any]) -> dict[str, Any]:
    """The confidence-weighted agreement of one option with the teacher's expectation."""
    parts: dict[str, dict[str, float]] = {}
    for metric in METRICS:
        if metric in covered:
            continue
        exp = answer.get(metric)
        if not isinstance(exp, Mapping):
            continue
        if metric in ORACLE_NUMERIC:
            got = measured.get(metric)
            out = _closeness_number(metric, exp, None if got is None else float(got))
        elif metric == "typology":
            out = _closeness_typology(exp, measured.get("typology_dominant"))
        else:
            out = _closeness_pattern(exp, measured.get("street_pattern"))
        if out is not None:
            parts[metric] = {"close": round(out[0], 4), "confidence": round(out[1], 4)}
    weight = sum(p["confidence"] for p in parts.values())
    score = (sum(p["close"] * p["confidence"] for p in parts.values()) / weight) if weight else None
    return {"agreement": None if score is None else round(score, 5), "metrics": parts,
            "weight": round(weight, 4)}


# ------------------------------------------------------------------------------ per scenario


def covered_metrics(scenario: Mapping[str, Any]) -> list[str]:
    """Metrics the brief states, so a hard check owns them and the teacher does not."""
    return sorted({f["metric"] for f in scenario["checks"]["oracle"] if f.get("covered")})


def _gate(option: Mapping[str, Any]) -> tuple[int, int]:
    """The compliance gate of ``rank_key``: compliant first, then fewer violations."""
    return (0 if option.get("passed") else 1, int(option.get("violations") or 0))


def option_run(dump: Mapping[str, Any], study: str, option: Mapping[str, Any]) -> dict[str, Any]:
    """A one-option run record, so the harness's own check code can score that option."""
    part = dump["studies"][study]
    return {"id": dump["id"], "status": "done", "site_caps": dump.get("site_caps") or {},
            "original": {"intent": part.get("intent") or {}, "top": option["measured"]},
            "edit": {"status": "skipped"}, "seconds": {}, "versions": dump.get("versions") or {}}


def hard_results(scenario: Mapping[str, Any], run: Mapping[str, Any]) -> dict[str, Any]:
    """The design's hard checks on this option (stated values, safety floors, compliance)."""
    from pingala_rnd.conformance.checks import evaluate_hard

    passed, judged, failed = 0, 0, []
    for check in scenario["checks"]["hard"]:
        if check.get("subject", "original") != "original":
            continue
        res = evaluate_hard(check, run, scenario, "top")
        if res["status"] in ("pass", "fail"):
            judged += 1
            passed += 1 if res["status"] == "pass" else 0
        if res["status"] == "fail":
            failed.append(res["id"])
    return {"pass": passed, "judged": judged, "fail": failed}


def oracle_results(scenario: Mapping[str, Any], answer: Mapping[str, Any] | None,
                   run: Mapping[str, Any]) -> list[dict[str, Any]]:
    from pingala_rnd.conformance.checks import evaluate_oracle

    return [evaluate_oracle(f, answer, run, "top") for f in scenario["checks"]["oracle"]]


def checks_score(oracle: Sequence[Mapping[str, Any]], agree: Mapping[str, Any]) -> float | None:
    """The confidence-weighted share of the teacher's own **checks** this option passes.

    The check is the harness's own band (:func:`~pingala_rnd.conformance.checks.evaluate_oracle`):
    this is the thing the oracle rate measures, so it leads the preference, and the graded closeness
    only separates options the checks cannot (:func:`preference`).
    """
    total, got = 0.0, 0.0
    for res in oracle:
        metric = str(res.get("op") or "")
        if res.get("covered") or metric not in agree["metrics"]:
            continue
        if res["status"] not in ("pass", "fail"):
            continue
        confidence = float(agree["metrics"][metric]["confidence"])
        total += confidence
        got += confidence if res["status"] == "pass" else 0.0
    return round(got / total, 5) if total else None


def preference(row: Mapping[str, Any]) -> tuple[float, float]:
    """What the teacher's expectations prefer, in order: its checks passed, then how close.

    Two levels, because they answer different questions. The **checks** are the teacher's own
    accept/reject bands and are what the oracle rate counts, so they lead. The graded
    **agreement** then separates the many options that pass exactly the same checks — being 10%
    outside a band is better than being twice outside it, and a pass/fail count cannot see that.
    """
    return (float(row["checks"] if row["checks"] is not None else 0.0),
            float(row["agreement"] if row["agreement"] is not None else 0.0))


def scenario_rows(scenario: Mapping[str, Any], answer: Mapping[str, Any],
                  dump: Mapping[str, Any], study: str = "original") -> dict[str, Any]:
    """Every option of one study with its agreement, its gate and its own check results."""
    covered = covered_metrics(scenario)
    options = (dump["studies"].get(study) or {}).get("options") or []
    rows = []
    for option in options:
        run = option_run(dump, study, option)
        agree = option_agreement(answer, covered, option["measured"])
        hard = hard_results(scenario, run)
        oracle = oracle_results(scenario, answer, run)
        rows.append({
            "variant_id": option["variant_id"],
            "place": option["place"],
            "label": option["label"],
            "seed": option["seed"],
            "gate": list(_gate(option)),
            "checks": checks_score(oracle, agree),
            "passes": {str(r.get("op")): r["status"] == "pass" for r in oracle
                       if not r.get("covered") and r["status"] in ("pass", "fail")},
            "agreement": agree["agreement"],
            "agreement_weight": agree["weight"],
            "metrics": agree["metrics"],
            "hard_fail": hard["fail"],
            "hard_pass": hard["pass"],
            "hard_judged": hard["judged"],
            "oracle_pass": sum(1 for r in oracle
                               if r["status"] == "pass" and not r.get("covered")),
            "oracle_judged": sum(1 for r in oracle
                                 if r["status"] in ("pass", "fail") and not r.get("covered")),
            "scores": option["scores"],
            "ask_units": option["ask_units"],
            "objectives": option["objectives"],
            "overall": option["overall"],
            "form": {k: option["measured"].get(k) for k in
                     ("fsi", "height_max_m", "block_area_m2", "open_share", "pedestrian_share",
                      "coverage", "orientation_entropy", "height_mean_m", "tower_share",
                      "court_blocks", "street_pattern", "typology_dominant")},
        })
    judged = [r for r in rows if r["agreement"] is not None]
    best = max((preference(r) for r in judged), default=None)
    for r in rows:
        r["teacher_best"] = (
            best is not None and r["agreement"] is not None
            and best[0] - preference(r)[0] <= CHECK_TOL
            and best[1] - preference(r)[1] <= MARGIN
        )
    facts = (dump["studies"].get(study) or {}).get("intent") or {}
    return {"id": scenario["id"], "split": scenario.get("split"), "tier": scenario.get("tier"),
            "mode": scenario.get("mode"), "covered": covered, "study": study,
            # the rule reader's signals, so a report can featurise the scenario again (the
            # distilled expectation student takes exactly these plus the numeric site summary)
            "signals": facts.get("signals") or {},
            "best_checks": None if best is None else round(best[0], 5),
            "best_agreement": None if best is None else round(best[1], 5), "options": rows}


def scenario_pairs(rows: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The decisive and tied pairs of one scenario (both recorded; only decisive ones train)."""
    out = []
    options = rows["options"]
    for a, b in itertools.combinations(range(len(options)), 2):
        oa, ob = options[a], options[b]
        if oa["agreement"] is None or ob["agreement"] is None:
            continue
        if oa["gate"] != ob["gate"]:
            out.append({"id": rows["id"], "split": rows["split"], "tier": rows["tier"],
                        "a": oa["variant_id"], "b": ob["variant_id"], "kind": "gated",
                        "delta": round(preference(oa)[0] - preference(ob)[0], 5)})
            continue
        checks = preference(oa)[0] - preference(ob)[0]
        delta = oa["agreement"] - ob["agreement"]
        if abs(checks) > CHECK_TOL:  # the teacher's own bands decide first
            kind, level, sign = "decisive", "checks", checks
        elif abs(delta) > MARGIN:  # the same checks: how close it is decides
            kind, level, sign = "decisive", "agreement", delta
        else:
            kind, level, sign = "tie", "agreement", delta
        objectives = [k for k in oa["objectives"] if k in ob["objectives"]]
        out.append({
            "id": rows["id"], "split": rows["split"], "tier": rows["tier"],
            "a": oa["variant_id"], "b": ob["variant_id"], "kind": kind, "level": level,
            "delta": round(sign, 5), "delta_checks": round(checks, 5),
            "delta_agreement": round(delta, 5),
            "winner": ("a" if sign > 0 else "b") if kind == "decisive" else None,
            # one of the two is an option the teacher ranks best in its set: these are the pairs
            # that decide what is *shown*, as opposed to the order of the also-rans
            "touches_best": bool(oa["teacher_best"] or ob["teacher_best"]),
            "objectives": objectives,
            "ds": {k: round(float(oa["scores"][k]) - float(ob["scores"][k]), 6)
                   for k in objectives},
            "ask_units": {k: float(oa["ask_units"].get(k, 0.0)) for k in objectives},
        })
    return out


# ------------------------------------------------------------------------------ the set


def load_scenarios(root: Path) -> dict[str, dict[str, Any]]:
    from pingala_rnd.conformance.build import load

    return {s["id"]: s for s in load(root / "scenarios" / "conformance-scenarios.json")}


def load_answers(root: Path) -> dict[str, dict[str, Any]]:
    from pingala_rnd.conformance.oracle import Oracle

    return Oracle(root, None).answers()


def excluded_ids(root: Path) -> set[str]:
    """The frozen benchmark ids that must never be trained on."""
    path = root / "benchmark" / "excluded-from-training.json"
    try:
        return set(json.loads(path.read_text("utf-8"))["scenario_ids"])
    except (OSError, ValueError, KeyError):
        return set()


def build_pairs(ws: Any, label: str, study: str = "original") -> dict[str, Any]:
    """Read the dumps of ``label`` and derive every scenario's rows and pairs."""
    from pingala_rnd.conformance.oracle import ORACLE_VERSION, prompt_digest
    from pingala_rnd.rank.dump import dumps, read_dump

    scenarios = load_scenarios(ws.root)
    answers = load_answers(ws.root)
    excluded = excluded_ids(ws.root)
    rows: dict[str, Any] = {}
    pairs: list[dict[str, Any]] = []
    skipped: dict[str, int] = {}
    for sid, path in dumps(ws, label).items():
        dump = read_dump(path)
        answer, scenario = answers.get(sid), scenarios.get(sid)
        if dump.get("status") != "done" or answer is None or scenario is None:
            reason = ("dump_" + str(dump.get("status")) if dump.get("status") != "done"
                      else "no_answer" if answer is None else "no_scenario")
            skipped[reason] = skipped.get(reason, 0) + 1
            continue
        row = scenario_rows(scenario, answer, dump, study)
        row["excluded_from_training"] = sid in excluded
        rows[sid] = row
        for pair in scenario_pairs(row):
            pair["trainable"] = (pair["kind"] == "decisive" and row["split"] == "train"
                                 and sid not in excluded)
            pairs.append(pair)
    return {"version": PAIRS_VERSION, "rank": RANK_VERSION, "checks": CHECKS_VERSION,
            "oracle": ORACLE_VERSION, "teacher_prompt": prompt_digest(),
            "teacher_model": _teacher_model(ws.root), "label": label, "study": study,
            "margin": MARGIN, "metrics": list(METRICS),
            "summary": summarise(rows, pairs, skipped), "scenarios": rows, "pairs": pairs}


def _teacher_model(root: Path) -> str:
    from pingala_rnd.conformance.oracle import Oracle

    try:
        raw = json.loads(Oracle(root, None).answers_path.read_text("utf-8"))
        return str(raw.get("model") or "unknown")
    except (OSError, ValueError):
        return "unknown"


def summarise(rows: Mapping[str, Any], pairs: Sequence[Mapping[str, Any]],
              skipped: Mapping[str, int]) -> dict[str, Any]:
    by_split: dict[str, dict[str, int]] = {}
    for row in rows.values():
        d = by_split.setdefault(str(row["split"]), {"scenarios": 0})
        d["scenarios"] += 1
    counts: dict[str, dict[str, int]] = {}
    for p in pairs:
        d = counts.setdefault(str(p["split"]),
                              {"decisive": 0, "tie": 0, "gated": 0, "train": 0,
                               "by_checks": 0, "by_closeness": 0})
        d[str(p["kind"])] += 1
        d["train"] += 1 if p.get("trainable") else 0
        if p.get("kind") == "decisive":
            d["by_checks" if p.get("level") == "checks" else "by_closeness"] += 1
    total = {"decisive": sum(d["decisive"] for d in counts.values()),
             "tie": sum(d["tie"] for d in counts.values()),
             "gated": sum(d["gated"] for d in counts.values()),
             "trainable": sum(d["train"] for d in counts.values()),
             "decided_by_the_teachers_checks": sum(d["by_checks"] for d in counts.values()),
             "decided_by_closeness": sum(d["by_closeness"] for d in counts.values())}
    return {"scenarios": len(rows), "by_split": by_split, "pairs_by_split": counts,
            "pairs": total, "skipped": dict(skipped),
            "options_per_scenario": round(
                sum(len(r["options"]) for r in rows.values()) / max(1, len(rows)), 2)}


def save_pairs(built: Mapping[str, Any], path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(built, indent=1, default=str), encoding="utf-8")
    return path


__all__ = [
    "CHECK_TOL",
    "LOG_SPAN",
    "MARGIN",
    "METRICS",
    "PAIRS_VERSION",
    "SHARE_SPAN",
    "build_pairs",
    "checks_score",
    "covered_metrics",
    "excluded_ids",
    "hard_results",
    "load_answers",
    "load_scenarios",
    "option_agreement",
    "option_run",
    "oracle_results",
    "preference",
    "save_pairs",
    "scenario_pairs",
    "scenario_rows",
    "summarise",
]
