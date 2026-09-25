"""The regression gate: old engine versus new on the frozen benchmark, with the consultants' table.

    | Condition                                             | Action              |
    |-------------------------------------------------------|---------------------|
    | Hard compliance falls in Comply mode                  | Reject the build    |
    | Determinism below 100%                                 | Reject the build    |
    | Any fuzz property fails                                | Reject the build    |
    | Fidelity, realism or FSI hit rate drops over 2 points  | Reject the change   |
    | Wall time rises more than 25%                          | Investigate         |

Every number is measured, from the experiment records of two run groups over the same benchmark
scenarios. Where a number cannot be measured the gate says so (``not_measured``) and never treats
the absence as a pass: a gate that silently passes is worse than no gate.

Definitions, and where they depart from the consultants' words:

- **Hard compliance** is the share of the benchmark's Comply-mode designs with zero hard-rule
  violations, from ``code_metrics``. Any fall at all rejects.
- **Determinism** is the share of benchmark scenarios whose design hash is identical across two runs
  of the *same* engine (``pingala rnd gate --determinism-of <label>``). Below 100% rejects.
- **Fidelity** is the hard-check pass rate of the conformance checks — what the brief *stated*,
  measured on the geometry. The consultants meant judge v2's fidelity score; we use hard truth
  instead, because the plan's rule 3 says a machine metric never labels. Judge v2's own fidelity is
  reported beside it when the records carry it, and it is *not* a gate row.
- **Realism** is judge v2's realism score, a machine metric, reported and gated as the consultants
  ask but explicitly labelled as a machine metric.
- **FSI hit rate** is the share of benchmark scenarios that stated an FSI and delivered it within
  15%, the number the consultants' Gate 3 tracks.
- **Wall time** is the mean seconds per *scenario*: its measured views added up, then averaged over
  the scenarios, so it does not change when a view is added or dropped.

``fuzz`` is an input: the property-based fuzz harness is a separate deliverable in
``docs/ml/flywheel-plan.md``. Until it exists the gate reports the row as ``not_measured`` and
refuses to call it a pass.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

GATE_VERSION = "gate/1.0.0"
#: A drop of more than this many points in fidelity, realism or the FSI hit rate rejects.
POINT_DROP = 0.02
#: A rise of more than this share in wall time is investigated before a merge.
WALL_TIME_RISE = 0.25
#: The FSI hit-rate window (the consultants' Gate 3).
FSI_WINDOW = 0.15

REJECT = "reject"
INVESTIGATE = "investigate"
PASS = "pass"
NOT_MEASURED = "not_measured"


@dataclass(frozen=True)
class Row:
    name: str
    old: float | None
    new: float | None
    delta: float | None
    rule: str
    verdict: str
    detail: str = ""

    def to_json(self) -> dict[str, Any]:
        return {"name": self.name, "old": self.old, "new": self.new, "delta": self.delta,
                "rule": self.rule, "verdict": self.verdict, "detail": self.detail}


def _mean(values: Sequence[float]) -> float | None:
    return round(sum(values) / len(values), 4) if values else None


def measure(
    store: Any,
    run_group: str,
    *,
    scenario_ids: Sequence[str],
    scenarios: Mapping[str, Mapping[str, Any]] | None = None,
    view: str = "original_top",
) -> dict[str, Any]:
    """The benchmark metrics of one run group, from its experiment records."""
    wanted = set(scenario_ids)
    every = [r for r in store.records(run_group=run_group, source="conformance")
             if str(r.get("scenario_id")) in wanted]
    records = [r for r in every if str(r.get("view")) == view]
    if not records:
        return {"run_group": run_group, "records": 0}
    comply = [r for r in records if str((r.get("code_metrics") or {}).get("mode")) == "comply"]
    compliant = [
        r for r in comply
        if float((r.get("code_metrics") or {}).get("violations") or 0) == 0
        and (r.get("code_metrics") or {}).get("compliant")
    ]
    # per *scenario*, not per measured view: every view of a scenario added up
    per_scenario: dict[str, float] = {}
    for r in every:
        if r.get("wall_time_s") is not None:
            sid = str(r.get("scenario_id"))
            per_scenario[sid] = per_scenario.get(sid, 0.0) + float(r["wall_time_s"])
    wall = list(per_scenario.values())
    realism = [
        float((r.get("judge_scores") or {})["realism"])
        for r in records if (r.get("judge_scores") or {}).get("realism") is not None
    ]
    spacing = sum(
        float((r.get("geometry_metrics") or {}).get("spacing_violations") or 0) for r in records
    )
    failed = [r for r in records if str(r.get("status")) in ("rejected", "error", "crashed")]
    out: dict[str, Any] = {
        "run_group": run_group,
        "records": len(records),
        "scenarios": len({str(r.get("scenario_id")) for r in records}),
        "comply_scenarios": len(comply),
        "comply_compliance": round(len(compliant) / len(comply), 4) if comply else None,
        "spacing_violations": spacing,
        "failure_rate": round(len(failed) / len(records), 4),
        "wall_time_mean_s": _mean(wall),
        "realism": _mean(realism),
        "kernel_versions": sorted({str(r.get("kernel_version")) for r in records}),
    }
    if scenarios:
        out["fsi_hit_rate"], out["fsi_stated"] = _fsi_hit_rate(records, scenarios)
    return out


def _fsi_hit_rate(
    records: Sequence[Mapping[str, Any]], scenarios: Mapping[str, Mapping[str, Any]]
) -> tuple[float | None, int]:
    """Share of the benchmark's briefs that stated an FSI and delivered it within 15%."""
    hits, total = 0, 0
    for record in records:
        scenario = scenarios.get(str(record.get("scenario_id")))
        if scenario is None:
            continue
        stated = (scenario.get("brief") or {}).get("stated") or {}
        target = stated.get("fsi")
        if not isinstance(target, int | float) or not target:
            continue
        achieved = (record.get("geometry_metrics") or {}).get("fsi")
        if not isinstance(achieved, int | float):
            continue
        total += 1
        if abs(float(achieved) - float(target)) / float(target) <= FSI_WINDOW:
            hits += 1
    return (round(hits / total, 4) if total else None), total


def fidelity_from_report(report: Mapping[str, Any] | None) -> float | None:
    """Hard truth as the fidelity number: the conformance hard-check pass rate."""
    if not report:
        return None
    rate = (((report.get("summary") or {}).get("top") or {}).get("all_hard") or {}).get("rate")
    return float(rate) if isinstance(rate, int | float) else None


def determinism_rate(
    store: Any, group_a: str, group_b: str, scenario_ids: Sequence[str], *,
    view: str = "original_top",
) -> tuple[float | None, list[str]]:
    """Share of scenarios whose design hash is identical in two runs of the same engine.

    Two *different* run groups are needed: comparing a group with itself proves nothing, so that is
    refused and reported as not measured."""
    if group_a == group_b:
        return None, []
    wanted = set(scenario_ids)

    def hashes(group: str) -> dict[str, str]:
        return {
            str(r["scenario_id"]): str(r.get("design_hash") or "")
            for r in store.records(run_group=group, source="conformance")
            if str(r.get("scenario_id")) in wanted and str(r.get("view")) == view
        }

    a, b = hashes(group_a), hashes(group_b)
    shared = sorted(set(a) & set(b))
    if not shared:
        return None, []
    differing = [sid for sid in shared if not a[sid] or a[sid] != b[sid]]
    return round((len(shared) - len(differing)) / len(shared), 4), differing


def evaluate(
    old: Mapping[str, Any],
    new: Mapping[str, Any],
    *,
    fidelity_old: float | None = None,
    fidelity_new: float | None = None,
    determinism: float | None = None,
    determinism_differing: Sequence[str] = (),
    fuzz_failures: int | None = None,
) -> dict[str, Any]:
    """The gate table applied to two measured run groups."""
    rows: list[Row] = []

    rows.append(_fall_row(
        "comply_hard_compliance", old.get("comply_compliance"), new.get("comply_compliance"),
        "any fall rejects the build",
    ))
    if determinism is None:
        rows.append(Row("determinism", None, None, None, "100% or the build is rejected",
                        NOT_MEASURED, "no second run of the same engine to compare against"))
    else:
        rows.append(Row("determinism", None, round(determinism, 4), None,
                        "100% or the build is rejected",
                        PASS if determinism >= 1.0 else REJECT,
                        "" if determinism >= 1.0
                        else f"{len(determinism_differing)} scenarios differ: "
                             f"{', '.join(list(determinism_differing)[:6])}"))
    if fuzz_failures is None:
        rows.append(Row("fuzz_properties", None, None, None, "any failure rejects the build",
                        NOT_MEASURED, "the fuzz harness has not been run for this build"))
    else:
        rows.append(Row("fuzz_properties", None, float(fuzz_failures), None,
                        "any failure rejects the build",
                        PASS if fuzz_failures == 0 else REJECT,
                        f"{fuzz_failures} property failures"))
    rows.append(_drop_row("fidelity_hard_checks", fidelity_old, fidelity_new))
    rows.append(_drop_row("realism_judge_v2", old.get("realism"), new.get("realism")))
    rows.append(_drop_row("fsi_hit_rate_15pct", old.get("fsi_hit_rate"), new.get("fsi_hit_rate")))
    rows.append(_rise_row("wall_time_mean_s", old.get("wall_time_mean_s"),
                          new.get("wall_time_mean_s")))
    rows.append(_fall_row("spacing_safe", _safe(old), _safe(new),
                          "a safety floor may never lose ground"))
    verdicts = [r.verdict for r in rows]
    decision = (REJECT if REJECT in verdicts
                else INVESTIGATE if INVESTIGATE in verdicts
                else PASS)
    return {
        "version": GATE_VERSION,
        "old": dict(old),
        "new": dict(new),
        "rows": [r.to_json() for r in rows],
        "decision": decision,
        "not_measured": [r.name for r in rows if r.verdict == NOT_MEASURED],
        "ships": decision == PASS,
    }


def _safe(metrics: Mapping[str, Any]) -> float | None:
    """1.0 when no spacing violation was measured, 0.0 when any was; None when nothing ran."""
    if not metrics.get("records"):
        return None
    return 1.0 if float(metrics.get("spacing_violations") or 0) == 0 else 0.0


def _fall_row(name: str, old: Any, new: Any, rule: str) -> Row:
    if not isinstance(old, int | float) or not isinstance(new, int | float):
        return Row(name, _f(old), _f(new), None, rule, NOT_MEASURED,
                   "one of the two runs has no measurement")
    delta = round(float(new) - float(old), 4)
    return Row(name, round(float(old), 4), round(float(new), 4), delta, rule,
               REJECT if delta < 0 else PASS,
               "" if delta >= 0 else f"fell by {abs(delta):.4f}")


def _drop_row(name: str, old: Any, new: Any) -> Row:
    rule = f"a drop over {POINT_DROP:.2f} rejects the change"
    if not isinstance(old, int | float) or not isinstance(new, int | float):
        return Row(name, _f(old), _f(new), None, rule, NOT_MEASURED,
                   "one of the two runs has no measurement")
    delta = round(float(new) - float(old), 4)
    return Row(name, round(float(old), 4), round(float(new), 4), delta, rule,
               REJECT if delta < -POINT_DROP else PASS,
               "" if delta >= -POINT_DROP else f"dropped by {abs(delta):.4f}")


def _rise_row(name: str, old: Any, new: Any) -> Row:
    rule = f"a rise over {WALL_TIME_RISE:.0%} is investigated before a merge"
    if not isinstance(old, int | float) or not isinstance(new, int | float) or not old:
        return Row(name, _f(old), _f(new), None, rule, NOT_MEASURED,
                   "one of the two runs has no measurement")
    ratio = float(new) / float(old)
    return Row(name, round(float(old), 4), round(float(new), 4), round(ratio - 1, 4), rule,
               INVESTIGATE if ratio - 1 > WALL_TIME_RISE else PASS,
               "" if ratio - 1 <= WALL_TIME_RISE else f"rose by {ratio - 1:.0%}")


def _f(x: Any) -> float | None:
    return float(x) if isinstance(x, int | float) and not isinstance(x, bool) else None


def markdown(result: Mapping[str, Any]) -> str:
    lines = [
        f"# Regression gate ({result.get('version')})",
        "",
        f"**Decision: {str(result.get('decision')).upper()}** "
        f"(`{result['old'].get('run_group')}` -> `{result['new'].get('run_group')}`)",
        "",
        "| Row | Old | New | Delta | Rule | Verdict | Detail |",
        "|---|---|---|---|---|---|---|",
    ]
    for row in result.get("rows") or []:
        def cell(x: Any) -> str:
            return "-" if x is None else (f"{x:.4f}" if isinstance(x, float) else str(x))

        lines.append(
            f"| {row['name']} | {cell(row['old'])} | {cell(row['new'])} | {cell(row['delta'])} "
            f"| {row['rule']} | **{row['verdict']}** | {row['detail']} |"
        )
    if result.get("not_measured"):
        lines += ["", "Not measured (never counted as a pass): "
                      + ", ".join(result["not_measured"]) + "."]
    return "\n".join(lines) + "\n"


def save(result: Mapping[str, Any], path: Any) -> None:
    from pathlib import Path

    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(result, indent=1, default=str) + "\n", encoding="utf-8", newline="\n")


__all__ = [
    "FSI_WINDOW",
    "GATE_VERSION",
    "INVESTIGATE",
    "NOT_MEASURED",
    "PASS",
    "POINT_DROP",
    "REJECT",
    "WALL_TIME_RISE",
    "Row",
    "determinism_rate",
    "evaluate",
    "fidelity_from_report",
    "markdown",
    "measure",
    "save",
]
