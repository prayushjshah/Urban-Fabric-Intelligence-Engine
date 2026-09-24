"""The sweep worker: one kernel run per plan item, one experiment record per run.

A worker takes a shard of the plan, builds each scenario's site and intent once, applies the item's
parameters (:func:`pingala_rnd.lab.sweep.apply_item`) and runs the kernel **once** — no options
study, because the population wants coverage of the response surface, not the best of eight.

Crash discipline (the supervisor's contract):

- a finished item appends its id to ``done/<shard>.log`` (append + flush), so completion survives a
  native crash and a reboot;
- the item in flight is named in ``running/<shard>.txt``, so the supervisor can say which item a
  crash was on;
- the record itself goes to the store's JSONL shard, one line per run;
- the worker exits after ``--limit`` items so leaked native memory is returned to the system.
"""

from __future__ import annotations

import argparse
import faulthandler
import json
import time
import traceback
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pingala_rnd.lab import failures as fx
from pingala_rnd.lab import sweep as sw
from pingala_rnd.lab.features import (
    code_metrics,
    context_metrics,
    fitness_of,
    geometry_metrics,
    parameters_of,
    site_descriptors,
)
from pingala_rnd.lab.records import (
    ExperimentStore,
    brief_hash,
    experiment_id,
    make_record,
    sha,
)
from pingala_rnd.lab.supervisor import shard_of

SWEEP_RUNNER_VERSION = "sweep-runner/1.0.0"


@dataclass(frozen=True)
class SweepSpace:
    """Where a sweep keeps its plan and its checkpoints."""

    root: Path

    @property
    def plan(self) -> Path:
        return self.root / "plan" / "sweep-plan.jsonl"

    @property
    def done_dir(self) -> Path:
        return self.root / "done"

    @property
    def running_dir(self) -> Path:
        return self.root / "running"

    @property
    def logs(self) -> Path:
        return self.root / "logs"

    def done_log(self, shard: int) -> Path:
        return self.done_dir / f"shard-{shard}.log"

    def running_file(self, shard: int) -> Path:
        return self.running_dir / f"shard-{shard}.txt"

    def completed(self) -> set[str]:
        out: set[str] = set()
        if not self.done_dir.is_dir():
            return out
        for path in self.done_dir.glob("*.log"):
            with path.open(encoding="utf-8") as fh:
                out.update(line.strip() for line in fh if line.strip())
        return out

    @property
    def ids_file(self) -> Path:
        return self.root / "plan" / "_ids.json"

    def running_items(self, shard: int, _shards: int) -> list[str]:
        path = self.running_file(shard)
        if not path.is_file():
            return []
        return [line.strip() for line in path.read_text(encoding="utf-8").splitlines()
                if line.strip()]


def _log(space: SweepSpace, text: str) -> None:
    space.logs.mkdir(parents=True, exist_ok=True)
    with (space.logs / "sweep.log").open("a", encoding="utf-8") as fh:
        fh.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {text}\n")


def run_item(
    item: dict[str, Any],
    scenario: dict[str, Any],
    site: dict[str, Any],
    intent: dict[str, Any],
    *,
    dataset_version: str,
    run_group: str,
) -> dict[str, Any]:
    """One kernel run of one plan item, as an experiment record."""
    from pingala_kernel import KERNEL_VERSION, generate
    from pingala_schema import UPS_VERSION

    from pingala_rnd.conformance.measure import measure_variant, site_caps

    child, changed = sw.apply_item(intent, item)
    caps = site_caps(site)
    mode = str(scenario.get("mode") or "explore")
    started = time.perf_counter()
    status = "survived"
    variant: dict[str, Any] | None = None
    measured: dict[str, Any] | None = None
    fails: list[dict[str, Any]] = []
    try:
        variant = generate(child, site, int(item["seed"]))
        measured = measure_variant(variant, child)
        fails = fx.from_metrics(measured, mode=mode)
        status = fx.status_for(fails)
    except Exception as exc:
        status = "error"
        fails = [{"class": "error", "rule": f"kernel:{type(exc).__name__}",
                  "detail": str(exc)[:400]}]
    wall = time.perf_counter() - started
    # the parent's id is deterministic (the same identity tuple), so a perturbation run in a
    # later process than its base still points at it
    parents = ([experiment_id("sweep", run_group, str(item["base"]))]
               if item.get("base") else [])
    mutation: dict[str, Any] = {"kind": str(item["kind"])}
    if item.get("param"):
        mutation.update(param=str(item["param"]), delta=float(item["delta"]))
    if changed:
        mutation["changed"] = changed
    if item.get("u"):
        mutation["method"] = str(item.get("method") or "lhs")
    return make_record(
        source="sweep",
        run_group=run_group,
        status=status,
        seed=int(item["seed"]),
        brief_hash=brief_hash(str(scenario["brief"]["text"])),
        site_hash=sha("site:conformance", scenario["area"]["key"],
                      json.dumps(scenario["site"]["geometry"], sort_keys=True)),
        kernel_version=KERNEL_VERSION,
        schema_version=UPS_VERSION,
        scenario_id=str(item["id"]),
        view=str(item["kind"]),
        dataset_version=dataset_version,
        model_versions={"reader": "rules:brief-reader-v1", "runner": SWEEP_RUNNER_VERSION},
        parameters=parameters_of(child),
        geometry_metrics=geometry_metrics(variant, measured),
        code_metrics=code_metrics(variant, caps, mode=mode),
        context_metrics=context_metrics(variant,
                                        ring_coverage=scenario["site"].get("ring_coverage")),
        failures=fails,
        fitness=fitness_of(variant),
        parent_ids=parents,
        mutation=mutation,
        wall_time_s=wall,
        design_hash=str((variant or {}).get("content_hash") or "") or None,
        site_descriptors=site_descriptors(site, city=str(scenario.get("city") or ""),
                                          ring_coverage=scenario["site"].get("ring_coverage")),
        tags=[f"kind:{item['kind']}", f"base_scenario:{scenario['id']}",
              f"tier:{scenario['tier']}", f"mode:{mode}"],
        identity=("sweep", run_group, item["id"]),
    )


def worker(
    space: SweepSpace,
    store_root: Path,
    source: Path,
    conformance_root: Path,
    shard: int,
    shards: int,
    *,
    run_group: str,
    limit: int | None = None,
    dataset_version: str = "",
    only: Sequence[str] | None = None,
) -> int:
    """Run this shard's next ``limit`` items. Returns 0; a native crash is the supervisor's job."""
    from pingala_rnd.conformance import build as cb
    from pingala_rnd.conformance.build import area_loader
    from pingala_rnd.conformance.runner import Workspace, _setup_env
    from pingala_rnd.library import open_store
    from pingala_rnd.pipeline import build_intent, build_site

    ws = Workspace(conformance_root, source)
    _setup_env(ws)
    space.logs.mkdir(parents=True, exist_ok=True)
    space.done_dir.mkdir(parents=True, exist_ok=True)
    space.running_dir.mkdir(parents=True, exist_ok=True)
    faults = (space.logs / "faults.log").open("a", encoding="utf-8")
    faulthandler.enable(file=faults)
    plan = sw.load(space.plan)
    done = space.completed()
    wanted = set(only) if only else None
    todo = [i for i in plan
            if i["id"] not in done
            and (wanted is None or str(i["id"]) in wanted)
            and shard_of(shard_key(i), shards) == shard]
    # one scenario at a time (so its site and intent are built once), base designs before their
    # perturbations (so the parent record exists first)
    todo.sort(key=lambda i: (str(i["scenario_id"]), 0 if i["kind"] == "base" else 1, str(i["id"])))
    if limit:
        todo = todo[:limit]
    if not todo:
        return 0
    scenarios = {s["id"]: s for s in cb.load(ws.scenarios)}
    library = open_store(ws.library)
    areas = area_loader(ws.areas)
    store = ExperimentStore(store_root)
    writer = store.writer(run_group, f"shard-{shard}")
    built: dict[str, tuple[dict[str, Any], dict[str, Any]]] = {}
    done_log = space.done_log(shard)
    for item in todo:
        space.running_file(shard).write_text(str(item["id"]), encoding="utf-8")
        scenario = scenarios.get(str(item["scenario_id"]))
        if scenario is None:
            _mark(done_log, str(item["id"]))
            continue
        try:
            if scenario["id"] not in built:
                area = areas(scenario["area"]["key"])
                site = build_site(scenario, area)
                intent = build_intent(scenario, site, library)
                built[scenario["id"]] = (site, intent)
            site, intent = built[scenario["id"]]
            record = run_item(item, scenario, site, intent, dataset_version=dataset_version,
                              run_group=run_group)
        except Exception as exc:
            _log(space, f"{item['id']} error {type(exc).__name__}: {str(exc)[:200]}")
            (space.logs / "errors.log").open("a", encoding="utf-8").write(
                f"{item['id']} {traceback.format_exc()[-1200:]}\n"
            )
            _mark(done_log, str(item["id"]))
            continue
        writer.write(record)
        _mark(done_log, str(item["id"]))
    store.close()
    space.running_file(shard).write_text("", encoding="utf-8")
    return 0


def shard_key(item: Mapping[str, Any]) -> str:
    """Items of one scenario share a shard, so its site and intent are built once, and a base
    design lands in the same process as its perturbations (the parent record exists first)."""
    return str(item["scenario_id"])


def _mark(path: Path, item_id: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as fh:
        fh.write(item_id + "\n")
        fh.flush()


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="pingala_rnd.lab.sweeprun")
    sub = ap.add_subparsers(dest="cmd", required=True)
    w = sub.add_parser("worker")
    w.add_argument("--sweep-root", type=Path, required=True)
    w.add_argument("--store", type=Path, required=True)
    w.add_argument("--source", type=Path, required=True)
    w.add_argument("--conformance", type=Path, required=True)
    w.add_argument("--run-group", required=True)
    w.add_argument("--shard", type=int, default=0)
    w.add_argument("--shards", type=int, default=1)
    w.add_argument("--limit", type=int, default=None)
    w.add_argument("--dataset-version", default="")
    w.add_argument("--ids-file", type=Path, default=None)
    a = ap.parse_args(list(argv) if argv is not None else None)
    only = None
    if a.ids_file is not None and a.ids_file.is_file():
        only = json.loads(a.ids_file.read_text("utf-8"))
    return worker(SweepSpace(a.sweep_root), a.store, a.source, a.conformance, a.shard, a.shards,
                  run_group=a.run_group, limit=a.limit, dataset_version=a.dataset_version,
                  only=only)


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = ["SWEEP_RUNNER_VERSION", "SweepSpace", "main", "run_item", "shard_key",
           "worker"]
