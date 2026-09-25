"""Bring what already exists into the record store: the R&D runs, the design memory, conformance.

Three migrations, all read-only on their sources:

1. :func:`migrate_rnd_runs` — the 900 scored R&D scenario runs (``runs.db``: one ``scenario_runs``
   row and its ranked ``options``). Every option becomes one record, so a rejected option is data
   too. The optimiser's genome is the record's ``mutation``; judge v2's scores go to
   ``judge_scores``; the intent's parameters (``as_briefed`` plus the option's own ``params``) go
   to ``parameters``.
2. :func:`migrate_design_memory` — the 7,200 design-memory rows (``memory/records.parquet``). The
   same options seen through the memory's own features, kept as their own source so a training job
   can pick one view and not double-count: the memory rows carry the form vector and the judge
   scores the memory indexes on.
3. :func:`migrate_conformance` — every conformance run directory (``runs/<label>/*.json``). The
   original top option, the as-briefed option and the edited top option each become a record, with
   the failure classes from the scenario's own checks.

Nothing is recomputed: a migrated record carries the numbers its source recorded, and
``dataset_version`` names the source workspace so a row can always be traced back.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator, Mapping, Sequence
from pathlib import Path
from typing import Any

from pingala_rnd.lab import failures as fx
from pingala_rnd.lab.records import ExperimentStore, brief_hash, make_record, sha

#: Judge v2 keys -> the record's ``judge_scores`` names (same names; listed so the set is explicit)
_JUDGE = ("fidelity", "realism", "compliance", "continuity", "breathability", "liveability",
          "diversity", "metric_fit", "gated_total")


def _num(x: Any) -> float | None:
    return float(x) if isinstance(x, int | float) and not isinstance(x, bool) else None


def _geometry_from_form(form: Mapping[str, Any], facts: Mapping[str, Any]) -> dict[str, Any]:
    """``judge.form`` (the R&D loop's measured form) in the record's metric names."""
    out: dict[str, Any] = {}
    same = ("fsi", "coverage", "open_share", "block_area_m2", "orientation_entropy",
            "height_mean_m", "height_max_m", "height_std_m", "floors_max", "pedestrian_share",
            "on_street_parking", "tower_share", "court_blocks", "tree_cover",
            "intersection_density", "buildings")
    for key in same:
        value = _num(form.get(key))
        if value is not None:
            out[key] = value
    spacing = _num(facts.get("spacing_violations"))
    if spacing is not None:
        out["spacing_violations"] = spacing
    if facts.get("typology"):
        out["typology"] = str(facts["typology"])
    mix = form.get("typology_mix") or {}
    if isinstance(mix, dict) and mix:
        out["typology_dominant"] = max(mix.items(), key=lambda kv: (_num(kv[1]) or 0.0, kv[0]))[0]
    built = _num(facts.get("built_m2"))
    if built is not None:
        out["built_area_m2"] = built
    return out


def _rnd_records(
    run: Mapping[str, Any], record: Mapping[str, Any], options: Sequence[Mapping[str, Any]],
    *, source_label: str, dataset_version: str, brief_text: str | None,
    kernel_version: str, schema_version: str,
) -> Iterator[dict[str, Any]]:
    scenario_id = str(record.get("scenario_id") or run.get("scenario_id") or "")
    bh = brief_hash(brief_text) if brief_text else sha("brief:rnd-scenario", scenario_id)
    site_hash = sha("site:rnd", record.get("site_id") or scenario_id)
    mode = str(record.get("mode") or "explore")
    caps = {str(c.get("kind")): c.get("value") for c in record.get("hard_constraints") or []}
    versions = dict(record.get("versions") or {})
    site_desc = {k: v for k, v in {
        "area_ha": _num(record.get("area_ha")),
        "adjacent_roads": _num(record.get("roads")),
        "neighbours": _num(record.get("neighbours")),
        "ring_coverage": _num(record.get("ring_coverage")),
        "code_pack": str(record.get("code_pack") or "") or None,
        "cap_set": ",".join(sorted(caps)) or None,
        "code_fsi": _num(caps.get("fsi_max")),
        "code_height_m": _num(caps.get("height_max")),
    }.items() if v is not None}
    as_briefed = dict(record.get("as_briefed") or {})
    site_m2 = (_num(record.get("area_ha")) or 0.0) * 10_000
    for option in options:
        judge = dict(option.get("judge") or {})
        form = dict(judge.get("form") or {})
        facts = dict(option.get("facts") or {})
        geometry = _geometry_from_form(form, facts)
        goal_m2 = _num(facts.get("goal_m2"))
        measured = {
            **geometry,
            "violations": 0.0 if judge.get("passed", True) else 1.0,
            "passed": bool(judge.get("passed", True)),
            "blocks": _num(form.get("blocks")) or 1.0,
            "buildings": _num(form.get("buildings")) or 1.0,
            "edges": 1.0,
            "street_issues": 0.0,
            "narrow_edges": 0.0,
            "fsi_goal": round(goal_m2 / site_m2, 4) if goal_m2 and site_m2 else None,
            "plots_at_cap": facts.get("plots_at_cap") or {},
            "heights_ok": True,
        }
        fails = fx.from_metrics(measured, mode=mode)
        front = _num(option.get("front"))
        shown = int(option.get("rank") or 0) == 0
        yield make_record(
            source="rnd",
            run_group=source_label,
            status=fx.status_for(fails, shown=shown),
            seed=int(_num(option.get("seed")) or 0),
            brief_hash=bh,
            site_hash=site_hash,
            kernel_version=str(versions.get("kernel") or kernel_version),
            schema_version=str(versions.get("schema") or schema_version),
            scenario_id=scenario_id,
            view=f"option{int(option.get('rank') or 0)}",
            dataset_version=dataset_version,
            model_versions={"judge": str(judge.get("judge_version") or ""),
                            "reader": "rules:brief-reader-v1",
                            "pipeline": str(versions.get("pipeline") or "")},
            parameters={**as_briefed, **(option.get("params") or {})},
            geometry_metrics=geometry,
            code_metrics={k: v for k, v in {
                "compliant": bool(judge.get("passed", True)),
                "mode": mode,
                "code_pack": str(record.get("code_pack") or "") or None,
                "code_fsi": _num(caps.get("fsi_max")),
            }.items() if v is not None},
            context_metrics={k: v for k, v in {
                "context_fit": _num(judge.get("context")),
                "realism": _num(judge.get("realism")),
                "ring_coverage": _num(record.get("ring_coverage")),
            }.items() if v is not None},
            judge_scores={k: _num(judge.get(k)) for k in _JUDGE if _num(judge.get(k)) is not None},
            failures=fails,
            fitness={"total": _num(judge.get("gated_total")) or 0.0,
                     **({"front": front} if front is not None else {})},
            mutation={"genome": option.get("genome") or {},
                      "origin": str(option.get("origin") or "")},
            site_descriptors=site_desc,
            wall_time_s=_num((run.get("timing") or {}).get("total")),
            design_hash=str(option.get("content_hash") or "") or None,
            tags=[f"phase:{run.get('phase')}", f"round:{run.get('round')}",
                  f"origin:{option.get('origin') or 'explore'}"],
            identity=("rnd", source_label, scenario_id, run.get("phase"), run.get("round"),
                      option.get("rank")),
        )


def migrate_rnd_runs(
    store: ExperimentStore, runs_db: Path, *, label: str = "rnd-runs-2026-09-22",
    scenarios: Path | None = None, kernel_version: str = "0.8.0",
    schema_version: str = "1.10.0", shard: str = "migrate",
) -> dict[str, Any]:
    """The scored R&D runs (900) and all their options into the store. ``runs_db`` is read-only."""
    briefs: dict[str, str] = {}
    if scenarios is not None and Path(scenarios).is_file():
        from pingala_rnd import scenarios as rnd_scenarios

        briefs = {s["id"]: str(s["brief"]["text"])
                  for s in rnd_scenarios.load(Path(scenarios))}
    uri = f"file:{Path(runs_db).as_posix()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    writer = store.writer(label, shard)
    runs = 0
    rows = conn.execute(
        "SELECT r.run_key, r.phase, r.round, r.scenario_id, s.record, s.timing "
        "FROM runs r JOIN scenario_runs s ON s.run_key = r.run_key WHERE r.status='done' "
        "ORDER BY r.run_key"
    ).fetchall()
    for key, phase, round_, scenario_id, record_json, timing_json in rows:
        record = json.loads(record_json)
        record.setdefault("scenario_id", scenario_id)
        options = [
            {**json.loads(o[0]), "rank": int(o[1])}
            for o in conn.execute(
                "SELECT record, rank FROM options WHERE run_key=? ORDER BY rank", (key,)
            )
        ]
        run = {"phase": phase, "round": round_, "scenario_id": scenario_id,
               "timing": json.loads(timing_json)}
        writer.write_all(_rnd_records(
            run, record, options, source_label=label,
            dataset_version=f"rnd-runs:{Path(runs_db).parent.name}",
            brief_text=briefs.get(str(scenario_id)),
            kernel_version=kernel_version, schema_version=schema_version,
        ))
        runs += 1
    conn.close()
    return {"runs": runs, "records": writer.written, "label": label}


# ------------------------------------------------------------------------------- design memory


def migrate_design_memory(
    store: ExperimentStore, memory_dir: Path, *, label: str = "design-memory-2026-09-22",
    kernel_version: str = "0.8.0", schema_version: str = "1.10.0", shard: str = "migrate",
) -> dict[str, Any]:
    """The design-memory rows (``records.parquet``): one record per stored option."""
    import pyarrow.parquet as pq

    path = Path(memory_dir) / "records.parquet"
    if not path.is_file():
        return {"rows": 0, "records": 0, "label": label, "note": f"no {path}"}
    rows = pq.read_table(path).to_pylist()
    writer = store.writer(label, shard)
    for i, row in enumerate(rows):
        scenario_id = str(row.get("scenario_id") or f"M{i:05d}")
        judge = _json(row.get("judge"))
        form = dict(judge.get("form") or {})
        versions = _json(row.get("versions"))
        params = _json(row.get("params"))
        geometry = _geometry_from_form(form, {})
        judge_scores = {k: _num(row.get(k)) for k in _JUDGE}
        judge_scores = {k: v for k, v in judge_scores.items() if v is not None}
        measured = {**geometry, "heights_ok": True, "edges": 1.0,
                    "blocks": geometry.get("blocks", 1.0),
                    "buildings": geometry.get("buildings", 1.0),
                    "passed": bool(row.get("passed", True)),
                    "violations": 0.0 if row.get("passed", True) else 1.0,
                    "street_issues": 0.0, "narrow_edges": 0.0}
        fails = fx.from_metrics(measured, mode="explore")
        writer.write(make_record(
            source="memory",
            run_group=label,
            status=fx.status_for(fails, shown=int(_num(row.get("rank")) or 0) == 0),
            seed=int(_num(row.get("seed")) or 0),
            brief_hash=sha("brief:memory", scenario_id),
            site_hash=sha("site:memory", scenario_id),
            kernel_version=str(versions.get("kernel") or kernel_version),
            schema_version=str(versions.get("schema") or schema_version),
            scenario_id=scenario_id,
            view=f"memory{int(_num(row.get('rank')) or i)}",
            dataset_version=f"design-memory:{Path(memory_dir).parent.name}",
            model_versions={k: str(v) for k, v in versions.items()},
            parameters={k: v for k, v in params.items() if _num(v) is not None},
            geometry_metrics=geometry,
            code_metrics={k: v for k, v in {
                "compliant": bool(row.get("passed", True)),
                "code_pack": str(row.get("code_pack") or "") or None,
            }.items() if v is not None},
            context_metrics={k: v for k, v in
                             {"context_fit": _num(row.get("context")),
                              "realism": _num(row.get("realism"))}.items() if v is not None},
            judge_scores=judge_scores,
            failures=fails,
            fitness={"total": judge_scores.get("gated_total", 0.0)},
            mutation={"genome": _json(row.get("genome")), "origin": str(row.get("origin") or "")},
            site_descriptors={k: v for k, v in
                              {"city": str(row.get("city") or "") or None,
                               "code_pack": str(row.get("code_pack") or "") or None}.items()
                              if v is not None},
            design_hash=str(row.get("content_hash") or "") or None,
            tags=["view:memory", f"split:{row.get('split')}", f"round:{row.get('round')}",
                  f"typology:{row.get('typology')}"],
            identity=("memory", label, scenario_id, row.get("run_key"), row.get("rank")),
        ))
    return {"rows": len(rows), "records": writer.written, "label": label}


def _json(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return dict(value)
    if isinstance(value, str) and value.strip().startswith("{"):
        try:
            loaded = json.loads(value)
        except json.JSONDecodeError:
            return {}
        return loaded if isinstance(loaded, dict) else {}
    return {}


# --------------------------------------------------------------------------------- conformance


def conformance_records(
    scenario: Mapping[str, Any], run: Mapping[str, Any], *, label: str,
    dataset_version: str, results: Sequence[Mapping[str, Any]] = (),
) -> list[dict[str, Any]]:
    """The records of one conformance run: the top option, the as-briefed option, the edit."""
    from pingala_rnd.lab.features import judge_metrics

    versions = dict(run.get("versions") or {})
    caps = dict(run.get("site_caps") or {})
    mode = str(scenario.get("mode") or "explore")
    bh = brief_hash(str(scenario["brief"]["text"]))
    site_hash = sha("site:conformance", scenario["area"]["key"],
                    json.dumps(scenario["site"]["geometry"], sort_keys=True))
    site_desc = {
        "area_ha": _num(scenario["site"].get("area_ha")),
        "ring_coverage": _num(scenario["site"].get("ring_coverage")),
        "code_pack": str(scenario["code"]["pack"]),
        "city": str(scenario.get("city") or ""),
        "code_fsi": _num(caps.get("code_fsi")),
        "code_height_m": _num(caps.get("code_height_m")),
    }
    summary = scenario.get("site_summary") or {}
    surroundings = summary.get("surroundings") or {}
    for key, name in (("buildings", "neighbours"), ("mean_height_m", "neighbour_mean_height_m"),
                      ("tallest_m", "neighbour_tallest_m")):
        value = _num(surroundings.get(key))
        if value is not None:
            site_desc[name] = value
    if _num(summary.get("adjacent_roads")) is not None:
        site_desc["adjacent_roads"] = _num(summary.get("adjacent_roads"))
    if _num(summary.get("widest_adjacent_road_m")) is not None:
        site_desc["widest_road_m"] = _num(summary.get("widest_adjacent_road_m"))
    site_desc = {k: v for k, v in site_desc.items() if v is not None}
    by_view = _results_by_view(results)
    out: list[dict[str, Any]] = []
    seconds = dict(run.get("seconds") or {})
    if run.get("status") != "done":
        fails = [{"class": "crash" if run.get("status") == "crashed" else "error",
                  "rule": f"run:{run.get('status')}", "detail": str(run.get("error"))[:400]}]
        return [make_record(
            source="conformance", run_group=label, status="crashed"
            if run.get("status") == "crashed" else "error",
            seed=int(scenario["seed"]), brief_hash=bh, site_hash=site_hash,
            kernel_version=str(versions.get("kernel") or ""),
            schema_version=str(versions.get("schema") or ""),
            scenario_id=str(scenario["id"]), view="original_top",
            dataset_version=dataset_version, model_versions=versions, failures=fails,
            site_descriptors=site_desc, wall_time_s=_num(seconds.get("total")),
            tags=[f"tier:{scenario['tier']}", f"split:{scenario['split']}", f"mode:{mode}"],
            identity=("conformance", label, scenario["id"], "original_top"),
        )]
    for part_name, view in (("original", "top"), ("original", "briefed"), ("edit", "top")):
        part = run.get(part_name) or {}
        measured = part.get(view)
        if not measured:
            continue
        name = f"{part_name}_{view}"
        intent_facts = part.get("intent") or {}
        fails = list(fx.from_metrics(measured, mode=mode))
        fails += [f for f in fx.from_checks(by_view.get(name, ()))
                  if (f["class"], f["rule"]) not in {(g["class"], g["rule"]) for g in fails}]
        out.append(make_record(
            source="conformance",
            run_group=label,
            status=fx.status_for(fails, shown=(name == "original_top")),
            seed=int(scenario["seed"]),
            brief_hash=bh,
            site_hash=site_hash,
            kernel_version=str(versions.get("kernel") or ""),
            schema_version=str(versions.get("schema") or ""),
            scenario_id=str(scenario["id"]),
            view=name,
            dataset_version=dataset_version,
            model_versions=versions,
            parameters=_params_from_intent_facts(intent_facts),
            geometry_metrics={k: v for k, v in measured.items()
                              if isinstance(v, int | float | str) and k not in
                              ("passed", "violations", "mode", "content_hash")},
            code_metrics={"compliant": bool(measured.get("passed")),
                          "violations": float(len(measured.get("violation_kinds") or []) or
                                              (0 if measured.get("passed") else 1)),
                          "mode": mode, **{k: v for k, v in
                                           {"code_fsi": _num(caps.get("code_fsi")),
                                            "code_height_m": _num(caps.get("code_height_m")),
                                            "code_pack": str(caps.get("pack") or "")}.items()
                                           if v},
                          **({"baseline_fsi_permissible":
                              _num((measured.get("baseline") or {}).get("fsi_permissible"))}
                             if measured.get("baseline") else {})},
            context_metrics={},
            judge_scores=judge_metrics(measured.get("judge")),
            failures=fails,
            fitness={},
            site_descriptors=site_desc,
            wall_time_s=_num(seconds.get(part_name)),
            tags=[f"tier:{scenario['tier']}", f"split:{scenario['split']}", f"mode:{mode}",
                  f"edit:{scenario['edit']['type']}"],
            design_hash=str(measured.get("content_hash") or "") or None,
            identity=("conformance", label, scenario["id"], name),
        ))
    return out


def _results_by_view(results: Sequence[Mapping[str, Any]]) -> dict[str, list[Mapping[str, Any]]]:
    """Check rows split into the record views they belong to."""
    out: dict[str, list[Mapping[str, Any]]] = {}
    for row in results:
        view = str(row.get("view") or "top")
        subject = str(row.get("subject") or "original")
        name = ("edit_top" if subject == "edit" else
                ("original_briefed" if view == "briefed" else "original_top"))
        out.setdefault(name, []).append(row)
    return out


_INTENT_POINTERS = {
    "fsi_target": "/massing/fsi_target",
    "height_max_m": "/massing/height_max",
    "height_mean_m": "/massing/height_mean",
    "ground_coverage": "/massing/ground_coverage",
    "open_space_ratio": "/open_space/ratio",
    "organicness": "/network/organicness",
    "pedestrian_only_share": "/mobility/pedestrian_only_share",
    "corner_chamfer_m": "/blocks/corner_chamfer_m",
}


def _params_from_intent_facts(facts: Mapping[str, Any]) -> dict[str, float]:
    out: dict[str, float] = {}
    for key, pointer in _INTENT_POINTERS.items():
        value = _num(facts.get(key))
        if value is not None:
            out[pointer] = value
    return out


def migrate_conformance(
    store: ExperimentStore, conformance_root: Path, *, labels: Sequence[str] | None = None,
    score: bool = True,
) -> dict[str, Any]:
    """Every conformance run directory into the store, one record per measured view."""
    from pingala_rnd.conformance import build as cb
    from pingala_rnd.conformance.report import evaluate_scenario

    root = Path(conformance_root)
    scenarios_path = root / "scenarios" / "conformance-scenarios.json"
    if not scenarios_path.is_file():
        return {"labels": [], "records": 0, "note": f"no {scenarios_path}"}
    scenarios = {s["id"]: s for s in cb.load(scenarios_path)}
    answers = _oracle_answers(root)
    runs_dir = root / "runs"
    chosen = list(labels or [p.name for p in sorted(runs_dir.iterdir()) if p.is_dir()])
    summary: list[dict[str, Any]] = []
    for label in chosen:
        writer = store.writer(f"conformance-{label}", "migrate")
        for path in sorted((runs_dir / label).glob("*.json")):
            if path.stem.startswith("_"):
                continue
            try:
                run = json.loads(path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                continue
            scenario = scenarios.get(str(run.get("id")))
            if scenario is None:
                continue
            results = (evaluate_scenario(scenario, run, answers.get(scenario["id"]), "top")
                       if score else [])
            writer.write_all(conformance_records(
                scenario, run, label=f"conformance-{label}",
                dataset_version=f"conformance:{root.name}", results=results,
            ))
        summary.append({"label": label, "records": writer.written})
    return {"labels": summary, "records": sum(int(s["records"]) for s in summary)}


def _oracle_answers(root: Path) -> dict[str, Any]:
    for path in sorted((root / "oracle").glob("answers-*.json")):
        try:
            return dict(json.loads(path.read_text(encoding="utf-8")).get("answers") or {})
        except (OSError, json.JSONDecodeError):
            continue
    return {}


__all__ = [
    "conformance_records",
    "migrate_conformance",
    "migrate_design_memory",
    "migrate_rnd_runs",
]
