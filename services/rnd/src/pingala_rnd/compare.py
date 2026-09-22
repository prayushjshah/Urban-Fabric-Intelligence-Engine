"""Before/after comparison of two R&D checkpoint stores (W4: preset era vs data era).

Both stores are opened read-only. What is compared, and how honestly:

- **Judge totals and criteria** are reported per era but flagged: the judge changed (0.1.0 ->
  0.2.0: fidelity on the measured form, typology-matched realism, breathability in liveability),
  so a difference mixes a better design with a different ruler.
- **Asked vs delivered (same ruler on both eras)**: the v1 ask formulas
  (:func:`pingala_rnd.judge.ask_scores`, no gap adjustment) applied to each option's stored
  ``delivered`` measures and the scenario's ground-truth asks. This is the like-for-like brief
  fidelity.
- **Realism, nearest-neighbour part**: v1's ``realism`` and v2's ``realism_nn`` are the same
  formula (form vector to the 3 nearest real samples of the archetype / city).
- **FSI reached**: delivered FSI against the brief's explicit FSI ask (both eras) and, in the
  data era only, against the intent's FSI target (the density hierarchy; the preset era did not
  record a target).
- **Spacing violations**: recorded per option in the data era only (``facts``); the preset era
  did not record them (they cannot be re-measured: no geometry was kept).

The first-ranked option (rank 0, what the product shows first) is the judge-independent choice;
``best`` (highest gated judge total) depends on the judge.
"""

from __future__ import annotations

import json
import sqlite3
import statistics
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

from pingala_rnd.judge import ask_scores

#: generic R&D limits (``scenarios.py``): FSI asks above this cannot be met outside Mumbai
GENERIC_FSI_MAX = 4.0
#: delivered FSI within this share of the asked / target value counts as reached
FSI_TOLERANCE = 0.15

Row = tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]]]


def _ro(path: Path) -> sqlite3.Connection:
    """Read-only and immutable: nothing is written next to the store, not even the WAL index
    (an archived baseline stays byte-for-byte as it was). Run it on a finished store."""
    return sqlite3.connect(f"file:{path.as_posix()}?mode=ro&immutable=1", uri=True)


def load(path: Path, phase: str, round_: int) -> tuple[dict[str, int], dict[str, Row]]:
    """(status counts, {scenario_id: (run, record, options by rank)}) of one phase and round."""
    conn = _ro(path)
    try:
        counts = Counter(
            str(s)
            for (s,) in conn.execute(
                "SELECT status FROM runs WHERE phase=? AND round=?", (phase, round_)
            )
        )
        rows: dict[str, Row] = {}
        for key, sid, record, timing in conn.execute(
            "SELECT r.run_key, r.scenario_id, s.record, s.timing FROM runs r JOIN scenario_runs s "
            "ON s.run_key = r.run_key WHERE r.phase=? AND r.round=? AND r.status='done'",
            (phase, round_),
        ):
            options = [
                json.loads(o)
                for (o,) in conn.execute(
                    "SELECT record FROM options WHERE run_key=? ORDER BY rank", (key,)
                )
            ]
            rows[str(sid)] = ({"run_key": key, "timing": json.loads(timing)},
                              json.loads(record), options)
    finally:
        conn.close()
    return dict(counts), rows


def _mean(values: Iterable[float | None]) -> float | None:
    vals = [float(v) for v in values if v is not None]
    return round(statistics.fmean(vals), 4) if vals else None


def _median(values: Iterable[float | None]) -> float | None:
    vals = [float(v) for v in values if v is not None]
    return round(statistics.median(vals), 4) if vals else None


def _share(flags: Iterable[bool]) -> float | None:
    vals = list(flags)
    return round(sum(vals) / len(vals), 4) if vals else None


def like_for_like_fidelity(
    scenario: Mapping[str, Any], option: Mapping[str, Any]
) -> dict[str, float]:
    """The v1 ask formulas on the option's delivered measures (same ruler for both eras)."""
    got = option["judge"].get("delivered") or {}
    if not got:
        return {}
    return ask_scores(scenario["brief"]["asks"], got, float(scenario["site"]["area_ha"]))


def era_summary(
    rows: Mapping[str, Row], scenarios: Mapping[str, Mapping[str, Any]], ids: Sequence[str]
) -> dict[str, Any]:
    """Metrics over the scenarios ``ids`` (those finished in both eras)."""
    top = [rows[s][2][0] for s in ids if rows[s][2]]
    every = [o for s in ids for o in rows[s][2]]
    best = [max(rows[s][2], key=lambda o: o["judge"]["gated_total"]) for s in ids if rows[s][2]]

    fid_top: dict[str, list[float]] = {}
    fid_mean_top: list[float] = []
    for s in ids:
        if not rows[s][2]:
            continue
        scores = like_for_like_fidelity(scenarios[s], rows[s][2][0])
        for k, v in scores.items():
            fid_top.setdefault(k, []).append(v)
        if scores:
            fid_mean_top.append(statistics.fmean(scores.values()))

    # FSI against the brief's explicit ask (both eras)
    ask_ratio: list[float] = []
    ask_reached: list[bool] = []
    ask_ratio_over: list[float] = []
    for s in ids:
        d = scenarios[s]["brief"]["asks"].get("density") or {}
        if d.get("kind") != "fsi" or not rows[s][2]:
            continue
        x = float(d["value"])
        fsi = float(rows[s][2][0]["judge"]["delivered"]["fsi"])
        capped = scenarios[s]["code"]["pack"] != "dcpr" and x > GENERIC_FSI_MAX
        (ask_ratio_over if capped else ask_ratio).append(fsi / x)
        if not capped:
            ask_reached.append(fsi >= (1 - FSI_TOLERANCE) * x)

    # FSI against the intent's target (data era only)
    tgt_ratio: list[float] = []
    tgt_reached: list[bool] = []
    tiers: Counter[str] = Counter()
    caps: Counter[str] = Counter()
    for s in ids:
        record, options = rows[s][1], rows[s][2]
        target = (record.get("fsi_target") or {}).get("value")
        if target and options:
            fsi = float(options[0]["judge"]["delivered"]["fsi"])
            tgt_ratio.append(fsi / float(target))
            tgt_reached.append(fsi >= (1 - FSI_TOLERANCE) * float(target))
            tiers[str((record.get("fsi_target") or {}).get("tier"))] += 1
            for cap, n in ((options[0].get("facts") or {}).get("plots_at_cap") or {}).items():
                caps[cap] += int(n)

    spacing = [
        (o.get("facts") or {}).get("spacing_violations") for o in every if o.get("facts")
    ]
    spacing = [v for v in spacing if v is not None]
    modes = Counter(str(rows[s][1].get("mode") or "not recorded (comply)") for s in ids)
    prov: Counter[str] = Counter()
    for s in ids:
        prov.update(rows[s][1].get("provenance") or {})

    def crit(options: Sequence[Mapping[str, Any]], name: str) -> float | None:
        return _mean(o["judge"].get(name) for o in options)

    judge_versions = Counter(str(o["judge"].get("judge_version")) for o in every)
    return {
        "scenarios": len(ids),
        "options": len(every),
        "judge_versions": dict(judge_versions),
        "kernel": Counter(rows[s][1]["versions"]["kernel"] for s in ids).most_common(1)[0][0]
        if ids else None,
        "mode": dict(modes),
        "judge": {
            "best_gated_mean": _mean(o["judge"]["gated_total"] for o in best),
            "top_gated_mean": _mean(o["judge"]["gated_total"] for o in top),
            "all_gated_mean": _mean(o["judge"]["gated_total"] for o in every),
            "fidelity_top": crit(top, "fidelity"),
            "context_top": crit(top, "context"),
            "continuity_top": crit(top, "continuity"),
            "realism_top": crit(top, "realism"),
            "liveability_top": crit(top, "liveability"),
            "diversity_all": crit(every, "diversity"),
            "silent_gaps_per_option": crit(every, "silent_gaps"),
            "best_gated_quartiles": _quartiles(o["judge"]["gated_total"] for o in best),
            "top_gated_quartiles": _quartiles(o["judge"]["gated_total"] for o in top),
        },
        "like_for_like": {
            "fidelity_top_mean": _mean(fid_mean_top),
            "fidelity_top_by_ask": {k: _mean(v) for k, v in sorted(fid_top.items())},
            "realism_nn_top": _mean(
                o["judge"].get("realism_nn", o["judge"].get("realism")) for o in top
            ),
            "compliance_pass_all": _share(bool(o["judge"]["passed"]) for o in every),
            "violations_per_option": _mean(o["judge"].get("violations") for o in every),
            "delivered_top": {
                k: _median(o["judge"]["delivered"].get(k) for o in top)
                for k in ("fsi", "floors_mean", "floors_max", "open_space_ratio", "coverage",
                          "tree_cover", "pedestrian_share", "buildings")
            },
        },
        "fsi_vs_brief_ask": {
            "scenarios": len(ask_ratio),
            "median_ratio": _median(ask_ratio),
            "reached_share": _share(ask_reached),
            "over_generic_cap_scenarios": len(ask_ratio_over),
            "over_generic_cap_median_ratio": _median(ask_ratio_over),
        },
        "fsi_vs_intent_target": {
            "scenarios": len(tgt_ratio),
            "median_ratio": _median(tgt_ratio),
            "reached_share": _share(tgt_reached),
            "tiers": dict(tiers),
            "plots_at_cap_top": dict(caps.most_common()),
        },
        "spacing": {
            "options_recorded": len(spacing),
            "violations_total": sum(spacing) if spacing else None,
            "options_with_violation_share": _share(v > 0 for v in spacing),
        },
        "provenance_mean_per_intent": {
            k: round(v / max(1, len(ids)), 2) for k, v in sorted(prov.items())
        },
        "seconds_mean": _mean(rows[s][0]["timing"].get("total") for s in ids),
    }


def _quartiles(values: Iterable[float]) -> list[float] | None:
    vals = sorted(float(v) for v in values)
    if len(vals) < 4:
        return None
    q = statistics.quantiles(vals, n=4)
    return [round(vals[0], 3), round(q[0], 3), round(q[1], 3), round(q[2], 3), round(vals[-1], 3)]


def paired(
    a: Mapping[str, Row], b: Mapping[str, Row], ids: Sequence[str], key: str
) -> dict[str, Any]:
    def value(row: Row) -> float:
        opts = row[2]
        if key == "best":
            return max(float(o["judge"]["gated_total"]) for o in opts)
        return float(opts[0]["judge"]["gated_total"])

    deltas = [value(b[s]) - value(a[s]) for s in ids if a[s][2] and b[s][2]]
    if not deltas:
        return {"scenarios": 0}
    return {
        "scenarios": len(deltas),
        "mean_delta": round(statistics.fmean(deltas), 4),
        "sd": round(statistics.pstdev(deltas), 4),
        "better": sum(d > 1e-9 for d in deltas),
        "worse": sum(d < -1e-9 for d in deltas),
    }


def compare(
    baseline_db: Path, data_db: Path, scenarios_path: Path, rounds: Sequence[int] = (0, 4)
) -> dict[str, Any]:
    scenarios = {
        s["id"]: s
        for s in (json.loads(line) for line in scenarios_path.read_text("utf-8").splitlines())
        if s
    }
    out: dict[str, Any] = {"baseline": str(baseline_db), "data_era": str(data_db), "rounds": {}}
    loaded: dict[tuple[str, int], dict[str, Row]] = {}
    for rnd in rounds:
        c_before, before = load(baseline_db, "eval", rnd)
        c_after, after = load(data_db, "eval", rnd)
        loaded[("before", rnd)], loaded[("after", rnd)] = before, after
        ids = sorted(set(before) & set(after))
        out["rounds"][str(rnd)] = {
            "status_before": c_before,
            "status_after": c_after,
            "shared_scenarios": len(ids),
            "before": era_summary(before, scenarios, ids),
            "after": era_summary(after, scenarios, ids),
        }
    # priors: eval round last vs 0 within each era (paired, same judge)
    first, last = rounds[0], rounds[-1]
    for era in ("before", "after"):
        a, b = loaded[(era, first)], loaded[(era, last)]
        ids = sorted(set(a) & set(b))
        out[f"priors_{era}"] = {"best": paired(a, b, ids, "best"), "top": paired(a, b, ids, "top")}
    # training runs: status (crash / failure accounting)
    out["all_status_after"] = _status_all(data_db)
    out["all_status_before"] = _status_all(baseline_db)
    return out


def _status_all(path: Path) -> dict[str, int]:
    conn = _ro(path)
    try:
        return {
            f"{p}:{r}:{s}": int(n)
            for p, r, s, n in conn.execute(
                "SELECT phase, round, status, count(*) FROM runs GROUP BY 1, 2, 3 ORDER BY 1, 2, 3"
            )
        }
    finally:
        conn.close()


__all__ = ["compare", "era_summary", "like_for_like_fidelity", "load", "paired"]
