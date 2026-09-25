"""Turning the 500 cached oracle answers into deterministic expectation rules for 10,000 scenarios.

The Claude oracle costs tokens, so it is **not** asked about 10,000 scenarios. Instead:

1. the 500 cached answers are reused as they are, for the 500 scenarios they belong to;
2. where the cached answers show a pattern — "a brief that names Barcelona's Eixample expects a
   block area of 8,000-14,000 m2" — that pattern becomes a **distilled rule**, and a new scenario of
   the same shape is scored against it;
3. only the shapes the cached set does not cover at all are sent to the oracle, at most 40 calls
   (10 scenarios a call).

Every distilled rule carries its evidence: how many cached answers it came from and which ones
(:data:`MIN_EVIDENCE` is the floor). A rule with too little evidence is not written, and a scenario
with no rule is reported as `no_expectation`, never scored against a guess. A distilled expectation
is a weaker thing than a cached one, so :func:`expectation_for` labels its source and the report
keeps the two pass rates apart.

Shape keys, most specific first (:func:`shape_keys`):

- ``place+feel:<place>+<word>`` — the brief names a place *and* a feel word.
- ``place:<key>`` — the brief names that place. The strongest single signal the grammar has.
- ``feel:<word>`` — the brief uses that feel word (one key per word).
- ``fsi_band:<band>`` — the brief states an FSI, in the band it falls in. A stated FSI of 7 and one
  of 1 expect entirely different heights and block sizes, so they are not one shape.
- ``city:<city>`` — for a brief with no design words at all the site is the only signal, and the
  city is the part of it the oracle was told.
- ``tier:<tier>`` — the brief's tier.
- ``all`` — every cached answer.

The same hierarchy applies per *metric*: a place rule may have evidence for the block area but not
for the pedestrian share, and then the feel or tier rule supplies that one metric. This mirrors the
density hierarchy (RFC-0018): the most specific evidence that exists wins, and what has no evidence
is said to have none.

**Two kinds of gap.** :func:`uncovered_shapes` reports a metric no rule covers at all.
:func:`thin_shapes` reports a shape whose *own* key has no rule, so its numbers come from a broader
one: covered, but by weaker evidence. :func:`pick_for_oracle` spends the 40-call budget on the hard
gaps first and then on the widest thin ones, so the calls buy evidence the cache genuinely lacks.
"""

from __future__ import annotations

import json
import statistics
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from pingala_rnd.conformance.checks import ORACLE_LABELS, ORACLE_NUMERIC

DISTIL_VERSION = "conformance-distil/1.0.0"
#: The fewest cached answers a rule may be built from. Below this the rule is not written.
MIN_EVIDENCE = 4
#: Example ids kept per rule, so a number can always be traced back to the answers it came from.
EVIDENCE_EXAMPLES = 8
#: A label is "acceptable" when at least this share of the evidence offered it.
LABEL_SHARE = 0.10
#: Edit effects: the fewest answers an effect rule may be built from.
MIN_EDIT_EVIDENCE = 4
#: Stated-FSI bands. A brief that states an FSI is a different shape at 1 and at 7.
FSI_BANDS: tuple[tuple[float, float, str], ...] = (
    (0.0, 1.5, "lo"),
    (1.5, 3.0, "mid"),
    (3.0, 5.0, "high"),
    (5.0, 99.0, "very_high"),
)


def fsi_band(value: float) -> str:
    for lo, hi, name in FSI_BANDS:
        if lo <= value < hi:
            return name
    return FSI_BANDS[-1][2]


def shape_keys(scenario: Mapping[str, Any]) -> list[str]:
    """The scenario's shape keys, most specific first."""
    brief = scenario["brief"]
    place = brief.get("place")
    feel = sorted(brief.get("feel") or [])
    stated = brief.get("stated") or {}
    keys: list[str] = []
    if place and feel:
        keys.append(f"place+feel:{place}+{feel[0]}")
    if place:
        keys.append(f"place:{place}")
    keys += [f"feel:{word}" for word in feel]
    if isinstance(stated.get("fsi"), int | float):
        keys.append(f"fsi_band:{fsi_band(float(stated['fsi']))}")
    if scenario["tier"] == "site_only":
        keys.append(f"city:{scenario.get('city')}")
    keys.append(f"tier:{scenario['tier']}")
    keys.append("all")
    return keys


def edit_keys(scenario: Mapping[str, Any]) -> list[str]:
    """The edit's shape keys, most specific first."""
    edit = scenario["edit"]
    keys: list[str] = []
    place = (edit.get("params") or {}).get("place")
    if edit["type"] == "place" and place:
        keys.append(f"edit:place:{place}")
    keys.append(f"edit:{edit['type']}")
    return keys


# ------------------------------------------------------------------------------------- distilling


def _numbers(items: Sequence[Mapping[str, Any]], field: str) -> list[float]:
    out = []
    for item in items:
        value = item.get(field)
        if isinstance(value, int | float) and not isinstance(value, bool):
            out.append(float(value))
    return out


def _range_rule(answers: Sequence[Mapping[str, Any]], metric: str) -> dict[str, Any] | None:
    """A distilled ``[lo, hi]`` for one numeric metric: the median of the cached bounds.

    The median (not the extreme) so one outlier answer cannot open the band; a metric whose
    answers disagree widely shows it in ``spread``."""
    items = [a[metric] for a in answers if isinstance(a.get(metric), Mapping)]
    los, his = _numbers(items, "lo"), _numbers(items, "hi")
    expected = _numbers(items, "expected")
    if len(los) < MIN_EVIDENCE or len(his) < MIN_EVIDENCE:
        return None
    lo = statistics.median(los)
    hi = statistics.median(his)
    if hi < lo:
        lo, hi = hi, lo
    return {
        "lo": round(lo, 4),
        "hi": round(hi, 4),
        "expected": round(statistics.median(expected), 4) if expected else round((lo + hi) / 2, 4),
        "spread": round(statistics.pstdev(expected), 4) if len(expected) > 1 else 0.0,
        "n": len(los),
    }


def _label_rule(answers: Sequence[Mapping[str, Any]], metric: str) -> dict[str, Any] | None:
    """A distilled label: the commonest primary, plus every label a tenth of the evidence gave."""
    primaries: Counter[str] = Counter()
    offered: Counter[str] = Counter()
    seen = 0
    for answer in answers:
        item = answer.get(metric)
        if not isinstance(item, Mapping):
            continue
        seen += 1
        if metric == "typology":
            primary = item.get("primary")
            if primary:
                primaries[str(primary)] += 1
                offered[str(primary)] += 1
            for alt in item.get("acceptable") or []:
                offered[str(alt)] += 1
        else:
            value = item.get("value")
            if value:
                primaries[str(value)] += 1
                offered[str(value)] += 1
    if seen < MIN_EVIDENCE or not primaries:
        return None
    floor = max(1, int(LABEL_SHARE * seen))
    primary = primaries.most_common(1)[0][0]
    acceptable = sorted(
        label for label, count in offered.items() if count >= floor and label != primary
    )
    return {"primary": primary, "acceptable": acceptable, "n": seen}


def _effect_rules(answers: Sequence[Mapping[str, Any]]) -> dict[str, Any] | None:
    """Distilled edit effects: per metric, the commonest direction and the median ratio band."""
    by_metric: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for answer in answers:
        for effect in ((answer.get("edit") or {}).get("effects") or []):
            if isinstance(effect, Mapping) and effect.get("metric"):
                by_metric[str(effect["metric"])].append(effect)
    effects: list[dict[str, Any]] = []
    for metric in sorted(by_metric):
        items = by_metric[metric]
        if len(items) < MIN_EDIT_EVIDENCE:
            continue
        directions = Counter(str(e.get("direction")) for e in items if e.get("direction"))
        if not directions:
            continue
        direction, count = directions.most_common(1)[0]
        # only a direction the evidence agrees on: a metric that moved both ways teaches nothing
        if count / len(items) < 0.6:
            continue
        agreeing = [e for e in items if str(e.get("direction")) == direction]
        los, his = _numbers(agreeing, "ratio_lo"), _numbers(agreeing, "ratio_hi")
        if len(los) < MIN_EDIT_EVIDENCE:
            continue
        lo, hi = statistics.median(los), statistics.median(his)
        effects.append({
            "metric": metric,
            "direction": direction,
            "ratio_lo": round(min(lo, hi), 4),
            "ratio_hi": round(max(lo, hi), 4),
            "n": len(agreeing),
            "agreement": round(count / len(items), 3),
        })
    if not effects:
        return None
    return {"effects": effects[:4], "n": len(answers)}


def distil(
    scenarios: Sequence[Mapping[str, Any]], answers: Mapping[str, Mapping[str, Any]]
) -> dict[str, Any]:
    """Expectation rules from the cached answers, each with the evidence it came from."""
    by_key: dict[str, list[str]] = defaultdict(list)
    by_edit_key: dict[str, list[str]] = defaultdict(list)
    for scenario in scenarios:
        sid = str(scenario["id"])
        if sid not in answers:
            continue
        for key in shape_keys(scenario):
            by_key[key].append(sid)
        for key in edit_keys(scenario):
            by_edit_key[key].append(sid)
    rules: dict[str, Any] = {}
    for key in sorted(by_key):
        ids = by_key[key]
        group = [answers[i] for i in ids]
        metrics: dict[str, Any] = {}
        for metric in ORACLE_NUMERIC:
            rule = _range_rule(group, metric)
            if rule is not None:
                metrics[metric] = rule
        for metric in ORACLE_LABELS:
            rule = _label_rule(group, metric)
            if rule is not None:
                metrics[metric] = rule
        if not metrics:
            continue
        rules[key] = {
            "metrics": metrics,
            "evidence": {"n": len(ids), "from": sorted(ids)[:EVIDENCE_EXAMPLES]},
        }
    edit_rules: dict[str, Any] = {}
    for key in sorted(by_edit_key):
        ids = by_edit_key[key]
        rule = _effect_rules([answers[i] for i in ids])
        if rule is None or len(ids) < MIN_EDIT_EVIDENCE:
            continue
        edit_rules[key] = {
            **rule,
            "evidence": {"n": len(ids), "from": sorted(ids)[:EVIDENCE_EXAMPLES]},
        }
    return {
        "version": DISTIL_VERSION,
        "min_evidence": MIN_EVIDENCE,
        "source_answers": len(answers),
        "rules": rules,
        "edit_rules": edit_rules,
    }


# ------------------------------------------------------------------------------------ using them


def expectation_for(
    scenario: Mapping[str, Any],
    answers: Mapping[str, Mapping[str, Any]],
    distilled: Mapping[str, Any] | None,
) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    """The scenario's expectation and where it came from.

    A cached answer wins. Otherwise each metric is taken from the most specific rule that has
    evidence for it; a metric no rule covers is simply absent, so the check reports
    ``no_expectation`` instead of inventing a band.
    """
    sid = str(scenario["id"])
    if sid in answers:
        return dict(answers[sid]), {"source": "cached", "keys": {}}
    if not distilled:
        return None, {"source": "none", "keys": {}}
    rules = distilled.get("rules") or {}
    edit_rules = distilled.get("edit_rules") or {}
    out: dict[str, Any] = {"key": f"distilled:{sid}"}
    used: dict[str, str] = {}
    for metric in (*ORACLE_NUMERIC, *ORACLE_LABELS):
        for key in shape_keys(scenario):
            rule = (rules.get(key) or {}).get("metrics", {}).get(metric)
            if rule is None:
                continue
            out[metric] = {k: v for k, v in rule.items() if k not in ("n", "spread")}
            out[metric]["why"] = (
                f"distilled from {rule['n']} cached oracle answers for {key}"
            )
            used[metric] = key
            break
    for key in edit_keys(scenario):
        rule = edit_rules.get(key)
        if rule is None:
            continue
        out["edit"] = {
            "effects": [
                {k: v for k, v in e.items() if k not in ("n", "agreement")}
                for e in rule["effects"]
            ],
            "typology_after": None,
            "street_pattern_after": None,
            "why": f"distilled from {rule['evidence']['n']} cached oracle answers for {key}",
        }
        used["edit"] = key
        break
    if len(out) <= 1:
        return None, {"source": "none", "keys": {}}
    return out, {"source": "distilled", "keys": used}


def coverage(
    scenarios: Sequence[Mapping[str, Any]],
    answers: Mapping[str, Mapping[str, Any]],
    distilled: Mapping[str, Any],
) -> dict[str, Any]:
    """How the 10,000 scenarios are covered: cached, distilled, or nothing at all."""
    counts: Counter[str] = Counter()
    metric_counts: Counter[str] = Counter()
    for scenario in scenarios:
        expectation, source = expectation_for(scenario, answers, distilled)
        counts[str(source["source"])] += 1
        if expectation is not None:
            for metric in (*ORACLE_NUMERIC, *ORACLE_LABELS):
                if metric in expectation:
                    metric_counts[metric] += 1
    return {
        "scenarios": len(scenarios),
        "by_source": dict(counts),
        "metric_coverage": {m: metric_counts[m] for m in (*ORACLE_NUMERIC, *ORACLE_LABELS)},
        "rules": len(distilled.get("rules") or {}),
        "edit_rules": len(distilled.get("edit_rules") or {}),
    }


# --------------------------------------------------------------------- what the cache cannot cover


def uncovered_shapes(
    scenarios: Sequence[Mapping[str, Any]],
    answers: Mapping[str, Mapping[str, Any]],
    distilled: Mapping[str, Any],
) -> list[dict[str, Any]]:
    """Shapes with a metric **no** rule covers, worst first (a hard gap)."""
    return _gaps(scenarios, answers, distilled, thin=False)


def thin_shapes(
    scenarios: Sequence[Mapping[str, Any]],
    answers: Mapping[str, Mapping[str, Any]],
    distilled: Mapping[str, Any],
) -> list[dict[str, Any]]:
    """Shapes whose own key has no rule, so their numbers come from a broader one (a soft gap)."""
    return _gaps(scenarios, answers, distilled, thin=True)


def _gaps(
    scenarios: Sequence[Mapping[str, Any]],
    answers: Mapping[str, Mapping[str, Any]],
    distilled: Mapping[str, Any],
    *,
    thin: bool,
) -> list[dict[str, Any]]:
    rules = distilled.get("rules") or {}
    edit_rules = distilled.get("edit_rules") or {}
    counts: Counter[str] = Counter()
    missing_by_shape: dict[str, Counter[str]] = defaultdict(Counter)
    examples: dict[str, list[str]] = defaultdict(list)
    for scenario in scenarios:
        sid = str(scenario["id"])
        if sid in answers:
            continue
        keys = shape_keys(scenario)
        own = keys[0]
        missing: list[str] = []
        for metric in (*ORACLE_NUMERIC, *ORACLE_LABELS):
            covered_by = [k for k in keys if (rules.get(k) or {}).get("metrics", {}).get(metric)]
            if not covered_by:
                missing.append(metric)
            elif thin and covered_by[0] != own:
                missing.append(f"broader:{metric}")
        if not any(k in edit_rules for k in edit_keys(scenario)):
            missing.append(f"edit:{scenario['edit']['type']}")
        if not missing:
            continue
        counts[own] += 1
        missing_by_shape[own].update(missing)
        if len(examples[own]) < 20:
            examples[own].append(sid)
    return [
        {"shape": shape, "scenarios": count, "missing": dict(missing_by_shape[shape]),
         "examples": examples[shape]}
        for shape, count in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    ]


def pick_for_oracle(
    scenarios: Sequence[Mapping[str, Any]],
    answers: Mapping[str, Mapping[str, Any]],
    distilled: Mapping[str, Any],
    *,
    max_calls: int = 40,
    batch: int = 10,
) -> list[str]:
    """At most ``max_calls * batch`` scenario ids to ask the oracle about.

    Hard gaps first (a metric with no rule at all), then the widest thin ones (a shape answered by a
    broader rule), spread evenly so one shape cannot eat the budget. Stable: sorted ids.
    """
    budget = max_calls * batch
    if budget <= 0:
        return []
    chosen: list[str] = []
    for gaps in (uncovered_shapes(scenarios, answers, distilled),
                 thin_shapes(scenarios, answers, distilled)):
        if not gaps or len(chosen) >= budget:
            continue
        per_shape = max(1, (budget - len(chosen)) // len(gaps))
        for gap in gaps:
            for sid in sorted(gap["examples"])[:per_shape]:
                if len(chosen) < budget and sid not in chosen:
                    chosen.append(sid)
        for gap in gaps:  # spend what is left on the widest gaps
            for sid in sorted(gap["examples"]):
                if len(chosen) < budget and sid not in chosen:
                    chosen.append(sid)
    return sorted(dict.fromkeys(chosen))[:budget]


# ------------------------------------------------------------------------------------- the files


def save(distilled: Mapping[str, Any], path: Path) -> str:
    import hashlib

    path.parent.mkdir(parents=True, exist_ok=True)
    body = json.dumps(distilled, indent=1, sort_keys=True)
    path.write_text(body + "\n", encoding="utf-8", newline="\n")
    return hashlib.sha256(body.encode()).hexdigest()


def load(path: Path) -> dict[str, Any]:
    return dict(json.loads(path.read_text(encoding="utf-8")))


def load_answers(oracle_dir: Path) -> dict[str, dict[str, Any]]:
    """Every cached answer file's answers, merged (later files win)."""
    out: dict[str, dict[str, Any]] = {}
    for path in sorted(Path(oracle_dir).glob("answers-*.json")):
        try:
            document = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        for sid, answer in (document.get("answers") or {}).items():
            if isinstance(answer, dict):
                out[str(sid)] = answer
    return out


__all__ = [
    "DISTIL_VERSION",
    "MIN_EVIDENCE",
    "coverage",
    "distil",
    "edit_keys",
    "expectation_for",
    "fsi_band",
    "load",
    "load_answers",
    "pick_for_oracle",
    "save",
    "shape_keys",
    "thin_shapes",
    "uncovered_shapes",
]
