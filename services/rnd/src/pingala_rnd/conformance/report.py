"""Compare the software with the checks: pass rates, mismatch clusters with root causes, split.

``build_report`` evaluates every scenario's hard checks (original and edit), oracle checks
(original) and edit-oracle checks on the stored run records (``runs/<label>``), for the **top**
option (headline: what the product shows first) and the **as briefed** option (the intent
unchanged). It writes every evaluated check to ``reports/checks-<label>.jsonl`` and returns the
aggregate report (``report.json``): pass rates overall, per tier, per check type, per edit type,
held-out vs training, the Claude edit-reader sample, and the top mismatch clusters, each with an
example and its likely root cause (:mod:`.rootcause`).
"""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

from pingala_rnd.conformance import CONFORMANCE_VERSION
from pingala_rnd.conformance.checks import (
    CHECKS_VERSION,
    evaluate_edit_oracle,
    evaluate_hard,
    evaluate_oracle,
)

TOP_CLUSTERS = 25


def load_runs(ws: Any, label: str, ids: Iterable[str] | None = None) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    folder = ws.runs(label)
    wanted = set(ids) if ids is not None else None
    if not folder.is_dir():
        return out
    for path in sorted(folder.glob("C*.json")):
        if wanted is not None and path.stem not in wanted:
            continue
        try:
            out[path.stem] = json.loads(path.read_text("utf-8"))
        except ValueError:
            continue
    return out


def evaluate_scenario(scenario: Mapping[str, Any], run: Mapping[str, Any] | None,
                      answer: Mapping[str, Any] | None, view: str = "top"
                      ) -> list[dict[str, Any]]:
    """Every check of one scenario (hard, edit hard, oracle, edit oracle) on ``view``."""
    if run is None:  # not run (yet): left out of the rates
        return [{"id": "run", "kind": "run", "subject": "original", "op": "run",
                 "status": "na", "reason": "not_run", "expected": "done", "got": None}]
    if run.get("status") != "done":  # an error or a crash is a failure of the software
        return [{"id": "run", "kind": "run", "subject": "original", "op": "run",
                 "status": "fail", "reason": f"run_{run.get('status')}", "expected": "done",
                 "got": run.get("error")}]
    out = [evaluate_hard(c, run, scenario, view) for c in scenario["checks"]["hard"]]
    out += [evaluate_hard(c, run, scenario, view) for c in scenario["checks"]["edit_hard"]]
    out += [evaluate_oracle(f, answer, run, view) for f in scenario["checks"]["oracle"]]
    out += evaluate_edit_oracle(answer, run, view)
    return out


def _rate(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    c = Counter(r["status"] for r in rows)
    judged = c["pass"] + c["fail"]
    return {"pass": c["pass"], "fail": c["fail"], "na": c["na"],
            "rate": round(c["pass"] / judged, 4) if judged else None}


def _scen_rate(by_scen: Mapping[str, Sequence[Mapping[str, Any]]]) -> dict[str, Any]:
    """Share of scenarios whose judged checks all pass (scenarios with none judged left out)."""
    ok = total = 0
    for rows in by_scen.values():
        judged = [r for r in rows if r["status"] in ("pass", "fail")]
        if not judged:
            continue
        total += 1
        ok += all(r["status"] == "pass" for r in judged)
    return {"scenarios": total, "all_pass": ok, "rate": round(ok / total, 4) if total else None}


def _group(rows: Sequence[Mapping[str, Any]], pred: Any) -> list[dict[str, Any]]:
    return [r for r in rows if pred(r)]


def is_hard(r: Mapping[str, Any]) -> bool:
    return r["kind"] in ("hard", "run")


def is_oracle(r: Mapping[str, Any]) -> bool:
    return r["kind"] == "oracle" and not r.get("covered")


def rates(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Pass rates of a set of evaluated checks (each row has ``scenario``)."""
    def by_scen(sub: Sequence[Mapping[str, Any]]) -> dict[str, list[Mapping[str, Any]]]:
        d: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
        for r in sub:
            d[r["scenario"]].append(r)
        return d

    hard_o = _group(rows, lambda r: is_hard(r) and r["subject"] == "original")
    hard_e = _group(rows, lambda r: is_hard(r) and r["subject"] == "edit")
    orc_o = _group(rows, lambda r: is_oracle(r) and r["subject"] == "original")
    orc_e = _group(rows, lambda r: is_oracle(r) and r["subject"] == "edit")
    return {
        "hard_original": {**_rate(hard_o), "scenarios": _scen_rate(by_scen(hard_o))},
        "hard_edit": {**_rate(hard_e), "scenarios": _scen_rate(by_scen(hard_e))},
        "oracle_original": {**_rate(orc_o), "scenarios": _scen_rate(by_scen(orc_o))},
        "oracle_edit": {**_rate(orc_e), "scenarios": _scen_rate(by_scen(orc_e))},
        "all_hard": _rate([*hard_o, *hard_e]),
        "all_oracle": _rate([*orc_o, *orc_e]),
    }


def _norm_reason(reason: str) -> str:
    return reason or "fail"


def cluster_key(r: Mapping[str, Any]) -> str:
    op = r.get("op") or r["id"]
    if r["kind"] == "oracle" and r["id"].startswith("oracle.edit."):
        op = "edit." + str(op)
    return f"{r['kind']}:{r['subject']}:{op}:{_norm_reason(str(r.get('reason') or ''))}"


def clusters(rows: Sequence[Mapping[str, Any]], scenarios: Mapping[str, Mapping[str, Any]],
             top: int = TOP_CLUSTERS) -> list[dict[str, Any]]:
    from pingala_rnd.conformance.rootcause import root_cause

    groups: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for r in rows:
        if r["status"] == "fail" and not (r["kind"] == "oracle" and r.get("covered")):
            groups[cluster_key(r)].append(r)
    ranked = sorted(groups.items(), key=lambda kv: (-len({x["scenario"] for x in kv[1]}), kv[0]))
    out = []
    for key, members in ranked[:top]:
        sids = sorted({m["scenario"] for m in members})
        example = next((m for m in members if scenarios[m["scenario"]]["split"] == "heldout"),
                       members[0])
        s = scenarios[example["scenario"]]
        tiers = Counter(scenarios[x]["tier"] for x in sids)
        edits = Counter(scenarios[x]["edit"]["type"] for x in sids)
        out.append({
            "key": key,
            "checks": len(members),
            "scenarios": sids,
            "count": len(sids),
            "heldout": sum(1 for x in sids if scenarios[x]["split"] == "heldout"),
            "tiers": dict(tiers.most_common()),
            "edit_types": dict(edits.most_common(5)),
            "example": {
                "scenario": s["id"], "city": s["city"], "tier": s["tier"], "mode": s["mode"],
                "brief": s["brief"]["text"], "edit": s["edit"]["text"],
                "check": example["id"], "expected": example.get("expected"),
                "got": example.get("got"), "note": example.get("note"),
            },
            "root_cause": root_cause(key, members),
        })
    return out


def build_report(ws: Any, label: str, *, ids: Sequence[str] | None = None,
                 claude_label: str | None = None, write_rows: bool = True,
                 distilled: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Pass rates, clusters and root causes for one run label.

    ``distilled`` are the deterministic expectation rules (:mod:`.distil`). A scenario with a
    cached oracle answer is scored against it; one without is scored against the rules its shape
    matches, and the report keeps the two pass rates apart because a distilled expectation is
    weaker evidence than a cached answer. Found automatically under ``oracle/`` if not given."""
    from pingala_rnd.conformance import distil as cd
    from pingala_rnd.conformance.build import load
    from pingala_rnd.conformance.oracle import ORACLE_VERSION, Oracle, prompt_digest

    all_scenarios = load(ws.scenarios)
    scenarios = {s["id"]: s for s in all_scenarios if ids is None or s["id"] in set(ids)}
    runs = load_runs(ws, label, scenarios)
    oracle = Oracle(ws.root, None)
    answers = oracle.answers()
    if distilled is None:
        found = sorted(ws.oracle.glob("distilled-*.json")) if ws.oracle.is_dir() else []
        distilled = cd.load(found[-1]) if found else None
    rows: list[dict[str, Any]] = []
    rows_b: list[dict[str, Any]] = []
    sources: Counter[str] = Counter()
    for sid, s in scenarios.items():
        run = runs.get(sid)
        expectation, source = cd.expectation_for(s, answers, distilled)
        sources[str(source["source"])] += 1
        for view, sink in (("top", rows), ("briefed", rows_b)):
            for r in evaluate_scenario(s, run, expectation, view):
                sink.append({**r, "scenario": sid, "tier": s["tier"], "split": s["split"],
                             "mode": s["mode"], "edit_type": s["edit"]["type"], "view": view,
                             "oracle_source": source["source"]})
    if write_rows:
        ws.reports.mkdir(parents=True, exist_ok=True)
        with (ws.reports / f"checks-{label}.jsonl").open("w", encoding="utf-8") as fh:
            for r in [*rows, *rows_b]:
                fh.write(json.dumps(r, ensure_ascii=False, default=str) + "\n")
    status = Counter((runs.get(sid) or {}).get("status", "missing") for sid in scenarios)
    edit_status = Counter(((runs.get(sid) or {}).get("edit") or {}).get("status", "missing")
                          for sid in scenarios)
    per_tier = {t: rates([r for r in rows if r["tier"] == t])
                for t in sorted({s["tier"] for s in scenarios.values()})}
    per_edit: dict[str, Any] = {}
    for e in sorted({s["edit"]["type"] for s in scenarios.values()}):
        sub = [r for r in rows if r["edit_type"] == e and r["subject"] == "edit"]
        of_type = [s for s in scenarios.values() if s["edit"]["type"] == e]
        ran = [s for s in of_type if (runs.get(s["id"]) or {}).get("status") == "done"]
        applied = sum(1 for s in ran
                      if ((runs.get(s["id"]) or {}).get("edit") or {}).get("status")
                      in ("applied", "options_chosen"))
        r = rates(sub)
        # the applied rate is over the scenarios that ran, so a partial run is not misread
        per_edit[e] = {"scenarios": len(of_type), "run": len(ran), "applied": applied,
                       "applied_rate": round(applied / len(ran), 4) if ran else None,
                       "hard": r["hard_edit"], "oracle": r["oracle_edit"]}
    per_check: dict[str, Any] = {}
    for r in rows:
        key = f"{r['kind']}:{r['subject']}:{r.get('op')}" + (
            ":covered" if r["kind"] == "oracle" and r.get("covered") else "")
        per_check.setdefault(key, []).append(r)
    per_check_rates = {k: _rate(v) for k, v in sorted(per_check.items())}
    split = {sp: rates([r for r in rows if r["split"] == sp]) for sp in ("heldout", "train")}
    modes = {m: rates([r for r in rows if r["mode"] == m]) for m in ("explore", "comply")}
    blocked = sum(1 for r in rows if r["subject"] == "edit" and r["reason"] == "edit_not_applied")
    fail_reasons = Counter(
        f"{r['id']}:{r.get('reason')}" for r in rows if r["status"] == "fail")
    report: dict[str, Any] = {
        # the scenario set's own version (2.0.0 for the extended set), plus the harness constant
        "version": max({str(s.get("version") or CONFORMANCE_VERSION)
                        for s in scenarios.values()} or {CONFORMANCE_VERSION}),
        "harness_version": CONFORMANCE_VERSION,
        "checks_version": CHECKS_VERSION,
        "oracle": {"version": ORACLE_VERSION, "prompt": prompt_digest(),
                   "answers": sum(1 for sid in scenarios if sid in answers),
                   "calls_used": oracle.ledger.used(),
                   "distil": (distilled or {}).get("version"),
                   "expectation_sources": dict(sources),
                   "by_source": {
                       src: rates([r for r in rows if r.get("oracle_source") == src])
                       for src in sorted(sources)
                   }},
        "label": label,
        "summary": {
            "scenarios": len(scenarios),
            "runs": dict(status),
            "edit_status": dict(edit_status),
            "edit_checks_blocked": blocked,
            "top": rates(rows),
            "briefed": rates(rows_b),
        },
        "per_tier": per_tier,
        "per_edit_type": per_edit,
        "per_check_type": per_check_rates,
        "split": split,
        "modes": modes,
        "top_fail_reasons": dict(fail_reasons.most_common(40)),
        # stated-FSI passes by kind: met within 5%, or short with a legit cap named (which one)
        "fsi_passes": dict(Counter(
            (r.get("note") or "met").removeprefix("binding: ") if r["reason"] == "explained"
            else "met" for r in rows if r["op"] == "fsi_target" and r["status"] == "pass")),
        "clusters": clusters(rows, scenarios),
    }
    crashes = ws.runs(label) / "_supervisor.json"
    if crashes.is_file():
        state = json.loads(crashes.read_text(encoding="utf-8"))
        report["crashes"] = {k: v for k, v in state.items() if k != "crash_log"}
    if claude_label:
        report["claude_edit_sample"] = claude_sample(ws, label, claude_label, scenarios, answers)
    return report


def claude_sample(ws: Any, label: str, claude_label: str,
                  scenarios: Mapping[str, Mapping[str, Any]],
                  answers: Mapping[str, Any]) -> dict[str, Any] | None:
    """Rules fallback vs the Claude Code edit reader on the same scenarios (edit checks only)."""
    cruns = load_runs(ws, claude_label, scenarios)
    if not cruns:
        return None
    ids = sorted(cruns)
    rruns = load_runs(ws, label, ids)
    out: dict[str, Any] = {"label": claude_label, "scenarios": len(ids)}
    for name, runs in (("rules", rruns), ("claude", cruns)):
        rows = []
        for sid in ids:
            for r in evaluate_scenario(scenarios[sid], runs.get(sid), answers.get(sid)):
                if r["subject"] == "edit":
                    rows.append({**r, "scenario": sid})
        st = Counter(((runs.get(sid) or {}).get("edit") or {}).get("status", "missing")
                     for sid in ids)
        readers = Counter(((runs.get(sid) or {}).get("edit") or {}).get("reader") or "none"
                          for sid in ids)
        r = rates(rows)
        out[name] = {"edit_status": dict(st), "readers": dict(readers),
                     "hard_edit": r["hard_edit"], "oracle_edit": r["oracle_edit"]}
    per_type: dict[str, dict[str, Any]] = {}
    for sid in ids:
        t = scenarios[sid]["edit"]["type"]
        d = per_type.setdefault(t, {"n": 0, "rules_applied": 0, "claude_applied": 0})
        d["n"] += 1
        for name, runs in (("rules", rruns), ("claude", cruns)):
            if ((runs.get(sid) or {}).get("edit") or {}).get("status") in (
                    "applied", "options_chosen"):
                d[f"{name}_applied"] += 1
    out["per_edit_type"] = per_type
    return out


def delta(old: Mapping[str, Any], new: Mapping[str, Any]) -> dict[str, Any]:
    """Pass-rate changes (new - old) of the headline rates, overall, per tier and per split."""
    def pick(rep: Mapping[str, Any]) -> dict[str, Any]:
        out = {f"overall.{k}": v.get("rate") for k, v in rep["summary"]["top"].items()}
        for t, r in rep["per_tier"].items():
            out.update({f"tier.{t}.{k}": v.get("rate") for k, v in r.items()})
        for sp, r in rep["split"].items():
            out.update({f"split.{sp}.{k}": v.get("rate") for k, v in r.items()})
        return out

    a, b = pick(old), pick(new)
    return {k: {"before": a.get(k), "after": b.get(k),
                "change": round(b[k] - a[k], 4) if isinstance(a.get(k), float)
                and isinstance(b.get(k), float) else None}
            for k in sorted(set(a) | set(b))}


# ------------------------------------------------------------------------------ markdown


def _pct(x: Any) -> str:
    return "n/a" if x is None else f"{100 * float(x):.1f}%"


def _row(name: str, r: Mapping[str, Any]) -> str:
    def cell(k: str) -> str:
        v = r.get(k) or {}
        return f"{_pct(v.get('rate'))} ({v.get('pass', 0)}/{v.get('pass', 0) + v.get('fail', 0)})"

    return (f"| {name} | {cell('hard_original')} | {cell('hard_edit')} | "
            f"{cell('oracle_original')} | {cell('oracle_edit')} |")


def write_markdown(report: Mapping[str, Any], path: Path) -> None:
    """A compact markdown rendering of the report's numbers (the narrative is written by hand)."""
    lines = ["| Group | Hard, original | Hard, edit | Oracle, original | Oracle, edit |",
             "|---|---|---|---|---|",
             _row("**All (top option)**", report["summary"]["top"]),
             _row("All (as-briefed option)", report["summary"]["briefed"])]
    lines += [_row(f"Tier: {t}", r) for t, r in report["per_tier"].items()]
    lines += [_row(f"Split: {sp}", r) for sp, r in report["split"].items()]
    lines += [_row(f"Mode: {m}", r) for m, r in report["modes"].items()]
    lines += ["", "| Edit type | Scenarios | Applied | Hard (edit) | Oracle (edit) |",
              "|---|---|---|---|---|"]
    for e, r in report["per_edit_type"].items():
        lines.append(f"| {e} | {r['scenarios']} | {_pct(r['applied_rate'])} | "
                     f"{_pct(r['hard'].get('rate'))} | {_pct(r['oracle'].get('rate'))} |")
    lines += ["", "| Check | Pass | Fail | n/a | Rate |", "|---|---|---|---|---|"]
    for k, r in report["per_check_type"].items():
        lines.append(f"| `{k}` | {r['pass']} | {r['fail']} | {r['na']} | {_pct(r['rate'])} |")
    lines += ["", "| # | Cluster | Scenarios (held out) | Example | Likely root cause |",
              "|---|---|---|---|---|"]
    for i, c in enumerate(report["clusters"], 1):
        ex = c["example"]
        rc = c["root_cause"]
        where = "; ".join(f"`{w}`" for w in rc.get("where", []))
        lines.append(f"| {i} | `{c['key']}` | {c['count']} ({c['heldout']}) | {ex['scenario']} "
                     f"({ex['city']}, {ex['tier']}): expected {ex['expected']}, got "
                     f"{json.dumps(ex['got'], default=str)[:80]} | {rc.get('cause', '')} {where} |")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_full_markdown(
    report: Mapping[str, Any],
    path: Path,
    *,
    title: str,
    intro: Sequence[str] = (),
    notes: Sequence[str] = (),
) -> None:
    """The whole report as one document: coverage, crashes, the tables, the clusters, the commands.

    Everything here is read out of ``report.json``; nothing is written by hand, so re-running the
    comparison after more scenarios finish rewrites the document with the new numbers."""
    summary = report["summary"]
    runs = summary.get("runs") or {}
    done = int(runs.get("done") or 0)
    total = int(summary.get("scenarios") or 0)
    oracle = report.get("oracle") or {}
    run_set = report.get("run_set") or {}
    lines = [f"# {title}", ""]
    lines += [*intro, ""] if intro else []
    if run_set:
        lines += [f"**Run set:** `{run_set.get('name')}` — the {run_set.get('scenarios')} "
                  f"scenarios this document reports on, out of the 10,000 in the set.", ""]
    lines += [
        f"**Label:** `{report.get('label')}` · **scenarios:** {total} · "
        f"**run:** {done} done"
        + (f", {total - done} not yet run" if total > done else "")
        + f" ({done / total:.1%} coverage)" if total else "",
        "",
        f"**Versions:** scenarios `{report.get('version')}`, checks "
        f"`{report.get('checks_version')}`, oracle `{oracle.get('version')}` "
        f"(prompt `{str(oracle.get('prompt'))[:12]}`), distilled expectations "
        f"`{oracle.get('distil')}`.",
        "",
        "## Run outcome",
        "",
        "| Status | Scenarios |",
        "|---|---|",
    ]
    for status, count in sorted(runs.items(), key=lambda kv: -int(kv[1])):
        lines.append(f"| `{status}` | {count} |")
    lines += ["", "| Edit status | Scenarios |", "|---|---|"]
    for status, count in sorted((summary.get("edit_status") or {}).items(),
                                key=lambda kv: -int(kv[1])):
        lines.append(f"| `{status}` | {count} |")
    crashes = report.get("crashes")
    lines += ["", "## Crash statistics", ""]
    if crashes:
        lines += [
            "The machine throws native access violations, so the runner shards the work and "
            "restarts a dead shard from its checkpoint. Every crash is logged with the scenario "
            "it was on.",
            "",
            "| Measure | Value |",
            "|---|---|",
            f"| Crashes | {crashes.get('crashes')} |",
            f"| Scenarios this pass finished | {crashes.get('done_this_pass', '-')} |",
            f"| Crashes per 1,000 finished runs | {crashes.get('crashes_per_1000_runs')} |",
            f"| Kinds | {json.dumps(crashes.get('crash_kinds') or {})} |",
            f"| Native statuses | {json.dumps(crashes.get('crash_natives') or {})} |",
            f"| Worker restarts (rounds) | {crashes.get('rounds')} |",
            f"| Workers | {crashes.get('workers')} |",
        ]
        items = list(crashes.get("crashed_items") or [])
        repeats = list(crashes.get("repeat_crashed_items") or [])
        lines += [
            "",
            f"Scenarios a crash was attributed to ({len(items)}): "
            + (", ".join(f"`{i}`" for i in items[:40]) + ("..." if len(items) > 40 else "")
               if items else "none"),
            "",
            f"Scenarios that crashed more than once ({len(repeats)}): "
            + (", ".join(f"`{i}`" for i in repeats) if repeats else "none"),
        ]
    else:
        lines.append("No supervisor record for this label, so no crash statistics.")
    lines += ["", "## Where the oracle's expectations came from", "",
              "A scenario with a cached Claude answer is scored against it; one without is scored "
              "against the deterministic rules distilled from those answers, which carry the "
              "evidence they came from. The two are reported apart, because a distilled "
              "expectation is weaker evidence than a cached answer.", "",
              "| Source | Scenarios | Hard (original) | Oracle (original) |", "|---|---|---|---|"]
    for src, count in sorted((oracle.get("expectation_sources") or {}).items()):
        rates_for = (oracle.get("by_source") or {}).get(src) or {}
        lines.append(
            f"| `{src}` | {count} | {_pct((rates_for.get('hard_original') or {}).get('rate'))} "
            f"| {_pct((rates_for.get('oracle_original') or {}).get('rate'))} |"
        )
    lines += ["", f"Claude oracle calls charged to this workspace: "
                   f"{oracle.get('calls_used')}; cached answers reused: {oracle.get('answers')}."]
    lines += ["", "## Pass rates", "",
              "| Group | Hard, original | Hard, edit | Oracle, original | Oracle, edit |",
              "|---|---|---|---|---|",
              _row("**All (top option)**", summary["top"]),
              _row("All (as-briefed option)", summary["briefed"])]
    lines += [_row(f"Tier: {t}", r) for t, r in report["per_tier"].items()]
    lines += [_row(f"Split: {sp}", r) for sp, r in report["split"].items()]
    lines += [_row(f"Mode: {m}", r) for m, r in report["modes"].items()]
    lines += ["", "## Per edit type", "",
              "| Edit type | Scenarios | Run | Applied | Hard (edit) | Oracle (edit) |",
              "|---|---|---|---|---|---|"]
    for e, r in report["per_edit_type"].items():
        lines.append(f"| {e} | {r['scenarios']} | {r.get('run', '-')} | "
                     f"{_pct(r['applied_rate'])} | "
                     f"{_pct(r['hard'].get('rate'))} | {_pct(r['oracle'].get('rate'))} |")
    lines += ["", "## Per check", "",
              "| Check | Pass | Fail | n/a | Rate |", "|---|---|---|---|---|"]
    for k, r in report["per_check_type"].items():
        lines.append(f"| `{k}` | {r['pass']} | {r['fail']} | {r['na']} | {_pct(r['rate'])} |")
    lines += ["", "## Stated-FSI outcomes", "", "| Outcome | Checks |", "|---|---|"]
    for kind, count in sorted((report.get("fsi_passes") or {}).items(), key=lambda kv: -kv[1]):
        lines.append(f"| {kind} | {count} |")
    lines += ["", "## Top mismatch clusters", "",
              "| # | Cluster | Scenarios (held out) | Example | Likely root cause |",
              "|---|---|---|---|---|"]
    for i, c in enumerate(report["clusters"], 1):
        ex = c["example"]
        rc = c["root_cause"]
        where = "; ".join(f"`{w}`" for w in rc.get("where", []))
        lines.append(f"| {i} | `{c['key']}` | {c['count']} ({c['heldout']}) | {ex['scenario']} "
                     f"({ex['city']}, {ex['tier']}): expected {ex['expected']}, got "
                     f"{json.dumps(ex['got'], default=str)[:80]} | {rc.get('cause', '')} {where} |")
    lines += ["", "## Top failure reasons", "", "| Check : reason | Failures |", "|---|---|"]
    for key, count in list((report.get("top_fail_reasons") or {}).items())[:30]:
        lines.append(f"| `{key}` | {count} |")
    if notes:
        lines += ["", "## Notes", "", *notes]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


__all__ = [
    "build_report",
    "claude_sample",
    "cluster_key",
    "clusters",
    "delta",
    "evaluate_scenario",
    "load_runs",
    "rates",
    "write_full_markdown",
    "write_markdown",
]
