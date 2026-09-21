"""Results report: held-out judge scores per round, what the priors changed, worst cases, examples.

Honest by construction: the held-out set is the same 100 scenarios in every round, the comparison
is paired per scenario (same site, same brief, same seeds), and a round that does not improve is
reported as such.
"""

from __future__ import annotations

import json
import statistics
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from pingala_rnd.dataset import CRITERIA
from pingala_rnd.memory import PARAM_PATHS
from pingala_rnd.reinforce import param_shift_by_typology
from pingala_rnd.store import Store

EXAMPLES = 6
WORST = 10


def _mean(values: Sequence[float]) -> float | None:
    return round(statistics.fmean(values), 4) if values else None


def scenario_scores(options: Sequence[Mapping[str, Any]]) -> dict[str, float]:
    totals = [float(o["judge"]["gated_total"]) for o in options]
    return {
        "best": max(totals) if totals else 0.0,
        "top": totals[0] if totals else 0.0,
        "mean": statistics.fmean(totals) if totals else 0.0,
    }


Rows = Sequence[tuple[Mapping[str, Any], Mapping[str, Any], Sequence[Mapping[str, Any]]]]


def round_summary(rows: Rows) -> dict[str, Any]:
    per_scenario = {run["scenario_id"]: scenario_scores(options) for run, _, options in rows}
    options = [o for _, _, opts in rows for o in opts]
    criteria = {}
    for name in CRITERIA:
        values = [float(o["judge"][name]) for o in options if o["judge"].get(name) is not None]
        criteria[name] = _mean(values)
    return {
        "scenarios": len(rows),
        "options": len(options),
        "best_mean": _mean([s["best"] for s in per_scenario.values()]),
        "top_mean": _mean([s["top"] for s in per_scenario.values()]),
        "option_mean": _mean([s["mean"] for s in per_scenario.values()]),
        "criteria": criteria,
        "compliance_rate": _mean([float(o["judge"]["passed"]) for o in options]),
        "silent_gaps_per_option": _mean([float(o["judge"]["silent_gaps"]) for o in options]),
        "prior_seeded_share": _mean([float(bool(o.get("prior_seeded"))) for o in options]),
        "best_from_prior_share": _mean(
            [
                float(bool(max(opts, key=lambda o: o["judge"]["gated_total"]).get("prior_seeded")))
                for _, _, opts in rows
                if opts
            ]
        ),
        "per_scenario": per_scenario,
    }


def paired_delta(
    base: Mapping[str, Any], later: Mapping[str, Any], key: str = "best"
) -> dict[str, Any]:
    shared = sorted(set(base["per_scenario"]) & set(later["per_scenario"]))
    deltas = [later["per_scenario"][s][key] - base["per_scenario"][s][key] for s in shared]
    if not deltas:
        return {"scenarios": 0}
    wins = sum(1 for d in deltas if d > 1e-9)
    losses = sum(1 for d in deltas if d < -1e-9)
    return {
        "scenarios": len(deltas),
        "mean_delta": round(statistics.fmean(deltas), 4),
        "median_delta": round(statistics.median(deltas), 4),
        "sd": round(statistics.pstdev(deltas), 4),
        "better": wins,
        "worse": losses,
        "unchanged": len(deltas) - wins - losses,
    }


def worst_cases(
    rows: Sequence[tuple[Mapping[str, Any], Mapping[str, Any], Sequence[Mapping[str, Any]]]],
    scenarios: Mapping[str, Mapping[str, Any]],
    limit: int = WORST,
) -> list[dict[str, Any]]:
    scored = []
    for run, record, options in rows:
        if not options:
            continue
        best = max(options, key=lambda o: float(o["judge"]["gated_total"]))
        j = best["judge"]
        sc = scenarios.get(run["scenario_id"], {})
        reasons = []
        if not j["passed"]:
            reasons.append(f"{j['violations']} code violation(s)")
        for topic, status in sorted(j["ask_status"].items()):
            if status == "silent":
                reasons.append(f"silent gap: {topic} ({j['ask_scores'][topic]:.2f})")
        for name in ("fidelity", "context", "realism", "liveability"):
            if j.get(name) is not None and float(j[name]) < 0.4:
                reasons.append(f"low {name} ({float(j[name]):.2f})")
        scored.append(
            {
                "scenario_id": run["scenario_id"],
                "gated_total": float(j["gated_total"]),
                "city": sc.get("city"),
                "typology": (sc.get("brief") or {}).get("typology"),
                "language": (sc.get("brief") or {}).get("language"),
                "code_pack": record.get("code_pack"),
                "tags": [t for t in sc.get("tags", []) if t in ("contradictory", "over_ambitious")],
                "brief": ((sc.get("brief") or {}).get("text") or "")[:180],
                "scores": {k: j.get(k) for k in ("compliance", "fidelity", "context", "realism",
                                                 "liveability", "diversity")},
                "delivered": {k: j["delivered"][k] for k in ("fsi", "floors_max", "height_mean_m",
                                                             "open_space_ratio",
                                                             "pedestrian_share")},
                "reasons": reasons or ["no single weak criterion: an all-round mediocre set"],
            }
        )
    scored.sort(key=lambda r: (r["gated_total"], r["scenario_id"]))
    return scored[:limit]


def prior_effect(
    rows: Sequence[tuple[Mapping[str, Any], Mapping[str, Any], Sequence[Mapping[str, Any]]]],
    scenarios: Mapping[str, Mapping[str, Any]],
) -> dict[str, Any]:
    """What the learned priors changed: confidence, and per typology the parameter shift."""
    typology_of = {
        sid: (s.get("brief") or {}).get("typology", "?") for sid, s in scenarios.items()
    }
    confidences = [
        float((record.get("prior") or {}).get("confidence", 0.0))
        for _, record, _ in rows
        if record.get("prior")
    ]
    shift = param_shift_by_typology(rows, typology_of)
    moved: dict[str, dict[str, float]] = {}
    for typ, params in shift.items():
        for path, parts in params.items():
            base, prior = parts.get("as_briefed"), parts.get("prior")
            if base and prior:
                moved.setdefault(typ, {})[path] = round((prior - base) / base, 3)
    return {
        "scenarios_with_a_prior": len(confidences),
        "confidence_mean": _mean(confidences),
        "relative_shift_by_typology": moved,
        "mean_values_by_typology": shift,
    }


def timings(store: Store) -> dict[str, Any]:
    runs = store.runs()
    done = [r for r in runs if r["status"] == "done" and r["seconds"]]
    by_status: dict[str, int] = {}
    for r in runs:
        by_status[r["status"]] = by_status.get(r["status"], 0) + 1
    return {
        "runs": len(runs),
        "by_status": by_status,
        "seconds_total": round(sum(float(r["seconds"]) for r in done), 1),
        "seconds_per_run_mean": _mean([float(r["seconds"]) for r in done]),
        "seconds_per_run_max": round(max((float(r["seconds"]) for r in done), default=0.0), 1),
        "retried": sum(1 for r in runs if r["attempts"] > 1),
        "skipped_crash": [r["run_key"] for r in runs if r["status"] == "skipped_crash"],
        "failed": [{"run_key": r["run_key"], "error": (r["error"] or "")[:200]}
                   for r in runs if r["status"] == "failed"],
    }


def render_examples(
    ws: Any,
    scenarios: Mapping[str, Mapping[str, Any]],
    picks: Sequence[str],
    out_dir: Path,
) -> list[dict[str, Any]]:
    """Re-run the picked scenarios (deterministic) and render their best option."""
    from pingala_rnd.areas import load_area
    from pingala_rnd.library import open_store, realism_reference
    from pingala_rnd.pipeline import run_scenario
    from pingala_rnd.render import render

    store = open_store(ws.library)
    reference = realism_reference(ws.library)
    made = []
    for sid in picks:
        scenario = scenarios.get(sid)
        if scenario is None:
            continue
        area = load_area(ws.areas / f"{scenario['area']['key']}.json")
        run, variants = run_scenario(scenario, area, store, reference, keep_variants=True)
        best = max(run.options, key=lambda o: float(o["judge"]["gated_total"]))
        site = None
        from pingala_rnd.pipeline import build_site

        site = build_site(scenario, area)
        j = best["judge"]
        caption = [
            f"{sid}  {scenario['city']}  {scenario['brief']['typology']}  "
            f"{scenario['site']['area_ha']} ha  {scenario['code']['pack']}",
            f"judge {j['gated_total']:.2f} (fidelity {j['fidelity']:.2f}, context "
            f"{j['context'] if j['context'] is None else round(j['context'], 2)}, realism "
            f"{j['realism']}, liveability {j['liveability']:.2f})",
            scenario["brief"]["text"][:110],
        ]
        path = render(area, site, variants[best["variant_id"]], out_dir / f"{sid}.png", caption)
        made.append({"scenario_id": sid, "png": str(path), "gated_total": j["gated_total"]})
    return made


def build_report(ws: Any, examples_dir: Path | None = None) -> dict[str, Any]:
    from pingala_rnd import scenarios as sc

    scenarios = {s["id"]: s for s in sc.load(ws.scenarios)}
    store = Store(ws.store)
    eval_rounds = sorted({r["round"] for r in store.runs("eval")})
    rounds = {}
    for r in eval_rounds:
        rows = store.results("eval", [r])
        if rows:
            rounds[r] = round_summary(rows)
    train = {}
    for r in sorted({x["round"] for x in store.runs("train")}):
        rows = store.results("train", [r])
        if rows:
            train[r] = {k: v for k, v in round_summary(rows).items() if k != "per_scenario"}
    last = max(rounds) if rounds else 0
    final_rows = store.results("eval", [last]) if rounds else []
    report: dict[str, Any] = {
        "held_out_rounds": {
            str(r): {k: v for k, v in s.items() if k != "per_scenario"} for r, s in rounds.items()
        },
        "paired_vs_baseline": {
            str(r): {
                "best": paired_delta(rounds[0], rounds[r], "best"),
                "option_mean": paired_delta(rounds[0], rounds[r], "mean"),
            }
            for r in rounds
            if r and 0 in rounds
        },
        "training_rounds": train,
        "priors": prior_effect(final_rows, scenarios),
        "worst_cases": worst_cases(final_rows, scenarios),
        "timings": timings(store),
        "params": list(PARAM_PATHS),
    }
    good = sorted(
        ((s["best"], sid) for sid, s in (rounds[last]["per_scenario"] if rounds else {}).items()),
        reverse=True,
    )
    picks = [sid for _, sid in good[:EXAMPLES - 2]] + [
        w["scenario_id"] for w in report["worst_cases"][:2]
    ]
    if examples_dir is not None:
        report["examples"] = render_examples(ws, scenarios, picks, examples_dir)
    else:
        report["example_candidates"] = picks
    report["summary"] = {
        "held_out_best_mean_by_round": {
            str(r): s["best_mean"] for r, s in sorted(rounds.items())
        },
        "held_out_option_mean_by_round": {
            str(r): s["option_mean"] for r, s in sorted(rounds.items())
        },
        "compliance_rate_by_round": {
            str(r): s["compliance_rate"] for r, s in sorted(rounds.items())
        },
        "runs": report["timings"]["by_status"],
        "seconds_total": report["timings"]["seconds_total"],
    }
    store.close()
    ws.reports.mkdir(parents=True, exist_ok=True)
    (ws.reports / "report.json").write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return report


__all__ = ["build_report", "paired_delta", "prior_effect", "round_summary", "worst_cases"]
