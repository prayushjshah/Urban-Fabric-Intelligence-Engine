"""The parameter sweep and the crash-proof supervisor.

No test runs the kernel or a model: the sweep is tested on a synthetic intent, and the supervisor
on tiny Python worker scripts that finish, crash or hang on purpose.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from pingala_rnd.lab import sweep as sw
from pingala_rnd.lab.supervisor import (
    MAX_WORKERS,
    Supervisor,
    crash_stats,
    human_time,
    native_name,
    shard_of,
)
from pingala_rnd.lab.sweeprun import shard_key


def an_intent() -> dict[str, Any]:
    def p(value: float, source: str = "data") -> dict[str, Any]:
        return {"value": value, "provenance": {"source": source}}

    return {
        "massing": {"fsi_target": p(2.0), "ground_coverage": p(0.4), "height_mean": p(18.0),
                    "height_min": p(9.0), "height_max": p(30.0), "height_variance": p(4.0),
                    "building_depth": p(14.0)},
        "blocks": {"size_min": p(3000.0), "size_max": p(9000.0), "courtyard_presence": p(0.3),
                   "shape_irregularity": p(0.2), "parcel_frontage": p(18.0),
                   "parcel_depth": p(30.0)},
        "network": {"organicness": p(0.2), "intersection_spacing": p(90.0),
                    "block_perimeter_max": p(400.0), "connectivity_index": p(0.6),
                    "dead_end_ratio": p(0.1),
                    "row_width_by_level": {"local": p(12.0), "collector": p(18.0),
                                           "arterial": p(24.0), "lane": p(6.0),
                                           "pedestrian": p(5.0)}},
        "open_space": {"ratio": p(0.25), "tree_cover_target": p(0.2)},
        "mobility": {"pedestrian_only_share": p(0.1), "one_way_ratio": p(0.2),
                     "parking": {"ratio_per_100m2": p(0.5)}},
        "street_edge": {"setback": p(3.0), "build_to_line": p(2.0), "hw_ratio": p(1.2),
                        "wall_continuity": p(0.6), "active_frontage_share": p(0.4)},
    }


def some_scenarios(n: int = 10) -> list[dict[str, Any]]:
    return [{"id": f"C{i:04d}", "tier": "site_only", "brief": {"stated": {}, "text": ""},
             "mode": "explore"} for i in range(1, n + 1)]


# ------------------------------------------------------------------------------ the ranges


def test_every_sweep_band_is_inside_the_ups_valid_range() -> None:
    ups = sw.ups_ranges()
    assert len(ups) > 40
    for pointer, (lo, hi, _digits) in sw.SWEEP_RANGES.items():
        assert pointer in ups, f"{pointer} is not a UPS parameter"
        ups_lo, ups_hi = ups[pointer]
        assert lo >= ups_lo, f"{pointer} band starts below the UPS minimum"
        assert hi <= ups_hi, f"{pointer} band ends above the UPS maximum"
        assert lo < hi


def test_perturbed_parameters_are_all_swept() -> None:
    for pointer in sw.PERTURB_POINTERS:
        assert pointer in sw.SWEEP_RANGES


# ------------------------------------------------------------------------------ the samplers


def test_lhs_is_stratified_and_deterministic() -> None:
    one = sw.lhs(20, 4, np.random.default_rng(7))
    two = sw.lhs(20, 4, np.random.default_rng(7))
    assert np.array_equal(one, two)
    assert one.shape == (20, 4)
    assert one.min() >= 0.0 and one.max() < 1.0
    # one point per stratum in every dimension
    for j in range(4):
        bins = np.floor(one[:, j] * 20).astype(int)
        assert sorted(bins) == list(range(20))


def test_halton_is_deterministic_and_low_discrepancy() -> None:
    one, two = sw.halton(30, 3), sw.halton(30, 3)
    assert np.array_equal(one, two)
    assert one.min() >= 0.0 and one.max() < 1.0
    for j in range(3):  # every half of every dimension gets points
        assert (one[:, j] < 0.5).sum() > 5 and (one[:, j] >= 0.5).sum() > 5


# ------------------------------------------------------------------------------ the plan


def test_plan_is_deterministic_and_has_the_three_kinds() -> None:
    scenarios = some_scenarios()
    one = sw.plan(scenarios, n_space=20, bases=2, deltas=(0.05, 0.10))
    two = sw.plan(scenarios, n_space=20, bases=2, deltas=(0.05, 0.10))
    assert json.dumps(one, sort_keys=True) == json.dumps(two, sort_keys=True)
    kinds = sw.describe(one)["kinds"]
    assert kinds["space"] == 20
    assert kinds["base"] == 2
    assert kinds["perturb"] == 2 * len(sw.PERTURB_POINTERS) * 4  # +/-5% and +/-10%
    assert len({i["id"] for i in one}) == len(one)
    for item in one:
        assert item["seed"] > 0


def test_a_perturbation_keeps_its_bases_seed_and_shard() -> None:
    items = sw.plan(some_scenarios(), n_space=1, bases=1, deltas=(0.10,))
    base = next(i for i in items if i["kind"] == "base")
    for item in [i for i in items if i["kind"] == "perturb"]:
        assert item["seed"] == base["seed"]  # only the parameter moves
        assert item["scenario_id"] == base["scenario_id"]
        assert shard_key(item) == shard_key(base)
        assert shard_of(shard_key(item), 3) == shard_of(shard_key(base), 3)


def test_plan_excludes_the_benchmark_scenarios() -> None:
    scenarios = some_scenarios(6)
    items = sw.plan(scenarios, n_space=30, bases=0, exclude=["C0001", "C0002"])
    used = {i["scenario_id"] for i in items}
    assert used == {"C0003", "C0004", "C0005", "C0006"}
    with pytest.raises(ValueError):
        sw.plan(scenarios, n_space=1, bases=0, exclude=[s["id"] for s in scenarios])


def test_plan_round_trips_through_the_file(tmp_path: Path) -> None:
    items = sw.plan(some_scenarios(), n_space=5, bases=1)
    digest = sw.save(items, tmp_path / "plan.jsonl")
    assert len(digest) == 64
    assert sw.load(tmp_path / "plan.jsonl") == items


# ------------------------------------------------------------------------------ applying


def test_a_space_item_moves_every_free_parameter_inside_its_band() -> None:
    intent = an_intent()
    item = sw.plan(some_scenarios(), n_space=1, bases=0)[0]
    child, changed = sw.apply_item(intent, item)
    assert len(changed) >= len(sw.SWEEP_RANGES) - 2  # a value may land on its current one
    for pointer, value in changed.items():
        lo, hi, _ = sw.SWEEP_RANGES[pointer]
        assert lo <= value <= hi
        ups_lo, ups_hi = sw.ups_ranges()[pointer]
        assert ups_lo <= value <= ups_hi
    assert intent["massing"]["fsi_target"]["value"] == 2.0  # the original is untouched
    assert child["massing"]["height_min"]["value"] <= child["massing"]["height_mean"]["value"]
    assert child["massing"]["height_mean"]["value"] <= child["massing"]["height_max"]["value"]
    assert child["blocks"]["size_min"]["value"] <= child["blocks"]["size_max"]["value"]


def test_a_perturbation_moves_one_parameter_by_the_stated_fraction() -> None:
    intent = an_intent()
    item = {"id": "B1-x", "kind": "perturb", "scenario_id": "C0001", "seed": 1, "base": "B1",
            "param": "/massing/height_mean", "delta": 0.10, "u": {}}
    child, changed = sw.apply_item(intent, item)
    assert changed == {"/massing/height_mean": pytest.approx(19.8)}
    assert child["massing"]["fsi_target"]["value"] == 2.0  # nothing else moved


def test_the_sweep_never_moves_a_user_or_code_or_locked_parameter() -> None:
    intent = an_intent()
    intent["massing"]["fsi_target"]["provenance"]["source"] = "user"
    intent["open_space"]["ratio"]["provenance"]["source"] = "code"
    intent["network"]["organicness"]["locked"] = True
    assert not sw.movable(intent, "/massing/fsi_target")
    assert not sw.movable(intent, "/open_space/ratio")
    assert not sw.movable(intent, "/network/organicness")
    item = sw.plan(some_scenarios(), n_space=1, bases=0)[0]
    child, changed = sw.apply_item(intent, item)
    assert "/massing/fsi_target" not in changed
    assert "/open_space/ratio" not in changed
    assert "/network/organicness" not in changed
    assert child["massing"]["fsi_target"]["value"] == 2.0
    assert child["open_space"]["ratio"]["value"] == 0.25


def test_repair_only_moves_a_bound_it_is_allowed_to_move() -> None:
    intent = an_intent()
    intent["massing"]["height_mean"]["value"] = 40.0  # above height_max
    intent["massing"]["height_max"]["provenance"]["source"] = "user"
    changed: dict[str, float] = {}
    sw.repair(intent, changed)
    assert intent["massing"]["height_max"]["value"] == 30.0  # the user's cap stands
    assert intent["massing"]["height_mean"]["value"] == 30.0  # the free value gives way
    assert changed == {"/massing/height_mean": 30.0}


# ------------------------------------------------------------------------------ the supervisor


#: A worker that claims its shard's items one by one. With "crash" it exits with a Windows access
#: violation after each item, so the supervisor has to restart it to finish the work.
SHARD_WORKER = """
import pathlib
import sys
import zlib

shard, shards = int(sys.argv[1]), int(sys.argv[2])
out = pathlib.Path(sys.argv[3])
ids = sys.argv[4].split(",")
mode = sys.argv[5]
mine = [i for i in ids if zlib.crc32(i.encode()) % shards == shard]
todo = [i for i in mine if not (out / i).is_file()]
if not todo:
    sys.exit(0)
if mode == "crash":
    pathlib.Path(sys.argv[6]).write_text(todo[0], encoding="utf-8")
    (out / todo[0]).write_text("x", encoding="utf-8")
    sys.exit(-1073741819)
for item in todo:
    (out / item).write_text("x", encoding="utf-8")
sys.exit(0)
"""


def _script(tmp_path: Path, body: str) -> Path:
    path = tmp_path / "worker.py"
    path.write_text(body, encoding="utf-8")
    return path


def test_native_status_names_and_human_time() -> None:
    assert native_name(3221225477) == "access_violation"
    assert native_name(-1073741819) == "access_violation"  # the same status, signed
    assert native_name(0) is None and native_name(None) is None
    assert native_name(1) is None
    assert human_time(90) == "1m30s" and human_time(3700) == "1h01m" and human_time(5) == "5s"


def test_supervisor_finishes_the_work_and_reports_no_crash(tmp_path: Path) -> None:
    out = tmp_path / "done"
    out.mkdir()
    script = _script(tmp_path, SHARD_WORKER)
    ids = [f"W{i:03d}" for i in range(12)]

    def argv(shard: int, shards: int, _batch: int) -> list[str]:
        return [sys.executable, str(script), str(shard), str(shards), str(out), ",".join(ids),
                "never"]

    sup = Supervisor(state_dir=tmp_path, label="t", ids=ids, argv=argv,
                     completed=lambda: {p.name for p in out.iterdir()}, workers=2, batch=6)
    result = sup.run()
    assert result["done"] == 12
    assert result["crashes"] == 0 and result["crash_log"] == []
    assert result["crashes_per_1000_runs"] == 0.0
    state = json.loads((tmp_path / "_supervisor.json").read_text(encoding="utf-8"))
    assert state["done"] == 12 and state["total"] == 12


def test_a_dead_shard_is_restarted_from_its_checkpoint(tmp_path: Path) -> None:
    """Every worker process dies with an access violation after one item; the supervisor
    restarts the shard, and the item already done is never repeated."""
    out = tmp_path / "done"
    out.mkdir()
    script = _script(tmp_path, SHARD_WORKER)
    ids = [f"W{i:03d}" for i in range(6)]

    def argv(shard: int, shards: int, _batch: int) -> list[str]:
        return [sys.executable, str(script), str(shard), str(shards), str(out), ",".join(ids),
                "crash", str(tmp_path / "at.txt")]

    sup = Supervisor(
        state_dir=tmp_path, label="t", ids=ids, argv=argv,
        completed=lambda: {p.name for p in out.iterdir()}, workers=2, batch=1,
        running_items=lambda shard, shards: (
            [(tmp_path / "at.txt").read_text(encoding="utf-8").strip()]
            if (tmp_path / "at.txt").is_file() else []
        ),
    )
    result = sup.run()
    assert result["done"] == 6
    assert result["crashes"] > 0
    assert result["crash_natives"].get("access_violation") == result["crashes"]
    assert result["crash_kinds"] == {"exit": result["crashes"]}
    assert result["crashed_items"]  # the crash is attributed to the item it was on
    assert result["crashes_per_1000_runs"] == pytest.approx(1000 * result["crashes"] / 6)


def test_a_wedged_shard_times_out_and_is_killed(tmp_path: Path) -> None:
    out = tmp_path / "done"
    out.mkdir()
    script = _script(tmp_path, "import time\ntime.sleep(300)\n")
    ids = ["W000"]

    def argv(_shard: int, _shards: int, _batch: int) -> list[str]:
        return [sys.executable, str(script)]

    sup = Supervisor(state_dir=tmp_path, label="t", ids=ids, argv=argv,
                     completed=lambda: {p.name for p in out.iterdir()}, workers=1, batch=1,
                     timeout_s=3.0, max_rounds=1)
    result = sup.run()
    assert result["done"] == 0
    assert result["crash_kinds"] == {"timeout": 1}


def test_the_supervisor_resumes_its_crash_log(tmp_path: Path) -> None:
    (tmp_path / "_supervisor.json").write_text(json.dumps({
        "started_utc": "2026-09-25T01:00:00Z", "rounds": 3,
        "crash_log": [{"utc": "2026-09-25T01:05:00Z", "shard": 1, "kind": "exit",
                       "exit_code": -1073741819, "native": "access_violation",
                       "items": ["W001"]}],
    }), encoding="utf-8")
    sup = Supervisor(state_dir=tmp_path, label="t", ids=["W001"], argv=lambda a, b, c: [],
                     completed=lambda: {"W001"})
    assert sup.rounds == 3
    assert len(sup.crashes) == 1
    result = sup.run()
    assert result["crashes"] == 1
    assert result["crash_natives"] == {"access_violation": 1}


def test_workers_are_capped(tmp_path: Path) -> None:
    sup = Supervisor(state_dir=tmp_path, label="t", ids=[], argv=lambda a, b, c: [],
                     completed=set, workers=99)
    assert sup.workers == MAX_WORKERS
    assert Supervisor(state_dir=tmp_path, label="t", ids=[], argv=lambda a, b, c: [],
                      completed=set, workers=0).workers == 1


def test_crash_stats_counts_repeat_offenders() -> None:
    from pingala_rnd.lab.supervisor import Crash

    crashes = [Crash("u", 0, "exit", -1073741819, "access_violation", ["W1"]),
               Crash("u", 1, "exit", -1073741819, "access_violation", ["W1"]),
               Crash("u", 2, "timeout", None, None, ["W2"])]
    stats = crash_stats(crashes, 2000)
    assert stats["crashes"] == 3
    assert stats["crashes_per_1000_runs"] == 1.5
    assert stats["crash_kinds"] == {"exit": 2, "timeout": 1}
    assert stats["crash_natives"] == {"access_violation": 2, "unnamed": 1}
    assert stats["repeat_crashed_items"] == ["W1"]


def test_a_crash_is_on_disk_before_the_round_ends(tmp_path: Path) -> None:
    """A crash that takes the supervisor down with it must still be in the record, so the resume
    file is written at the moment of the crash, not when the round finishes."""
    out = tmp_path / "done"
    out.mkdir()
    script = _script(tmp_path, SHARD_WORKER)
    ids = [f"W{i:03d}" for i in range(4)]
    seen: list[int] = []

    def argv(shard: int, shards: int, _batch: int) -> list[str]:
        return [sys.executable, str(script), str(shard), str(shards), str(out), ",".join(ids),
                "crash", str(tmp_path / "at.txt")]

    def completed() -> set[str]:
        # every time the supervisor reads progress, note whether the crash is already on disk
        state = tmp_path / "_supervisor.json"
        if state.is_file():
            seen.append(len(json.loads(state.read_text(encoding="utf-8"))["crash_log"]))
        return {p.name for p in out.iterdir()}

    sup = Supervisor(state_dir=tmp_path, label="t", ids=ids, argv=argv, completed=completed,
                     workers=1, batch=1, max_rounds=3)
    result = sup.run()
    assert result["crashes"] > 0
    assert any(n > 0 for n in seen), "the crash was not on disk until the run ended"


def test_a_resume_file_with_a_crash_count_where_the_log_was_does_not_break_the_run(
    tmp_path: Path,
) -> None:
    """The first resume files wrote the count under "crashes", the same key crash_stats uses, so the
    log was lost and resuming iterated an int. Both shapes must load."""
    (tmp_path / "_supervisor.json").write_text(json.dumps({
        "started_utc": "2026-09-25T01:00:00Z", "rounds": 2, "crashes": 3,
    }), encoding="utf-8")
    sup = Supervisor(state_dir=tmp_path, label="t", ids=["W001"], argv=lambda a, b, c: [],
                     completed=lambda: {"W001"})
    assert sup.rounds == 2
    assert sup.crashes == []  # nothing to restore, and nothing raised
    assert sup.run()["done"] == 1


def test_a_dead_shard_is_relaunched_at_once_not_at_the_end_of_a_round(tmp_path: Path) -> None:
    """The first version only relaunched a dead shard between rounds, so with 8 shards and a batch
    of 30 a crash in the first minute idled that shard for hours. Every shard must be busy whenever
    it has work left."""
    out = tmp_path / "done"
    out.mkdir()
    script = _script(tmp_path, SHARD_WORKER)
    ids = [f"W{i:03d}" for i in range(12)]
    # shard 0 dies after each item; the others take their whole shard in one go
    launches = tmp_path / "launches.log"

    def argv(shard: int, shards: int, _batch: int) -> list[str]:
        with launches.open("a", encoding="utf-8") as fh:
            fh.write(f"{shard}\n")
        mode = "crash" if shard == 0 else "never"
        return [sys.executable, str(script), str(shard), str(shards), str(out), ",".join(ids),
                mode, str(tmp_path / "at.txt")]

    sup = Supervisor(state_dir=tmp_path, label="t", ids=ids, argv=argv,
                     completed=lambda: {p.name for p in out.iterdir()}, workers=3, batch=30)
    result = sup.run()
    assert result["done"] == 12
    counts = [int(line) for line in launches.read_text(encoding="utf-8").split()]
    # shard 0 was launched again for every item it had left, inside the one and only round
    assert counts.count(0) > 1, counts
    assert result["crashes"] >= counts.count(0) - 1
    assert counts.count(1) == 1 and counts.count(2) == 1  # a healthy shard is launched once


def test_a_resumed_run_reports_its_own_rate_not_the_work_it_inherited(tmp_path: Path) -> None:
    """A resumed run starts with most of the set already done. If the rate came from the total, the
    progress line reported an ETA of seconds for hours of work left, and the crash rate was divided
    by work an earlier pass did."""
    out = tmp_path / "done"
    out.mkdir()
    ids = [f"W{i:03d}" for i in range(10)]
    for i in range(8):  # eight finished in an earlier pass
        (out / f"W{i:03d}").write_text("x", encoding="utf-8")
    script = _script(tmp_path, SHARD_WORKER)
    lines: list[str] = []

    def argv(shard: int, shards: int, _batch: int) -> list[str]:
        return [sys.executable, str(script), str(shard), str(shards), str(out), ",".join(ids),
                "never"]

    sup = Supervisor(state_dir=tmp_path, label="t", ids=ids, argv=argv,
                     completed=lambda: {p.name for p in out.iterdir()}, workers=2, batch=5,
                     log=lines.append)
    result = sup.run()
    assert result["done"] == 10
    assert result["done_this_pass"] == 2
    assert any("(+" in line for line in lines), lines
    state = json.loads((tmp_path / "_supervisor.json").read_text(encoding="utf-8"))
    assert state["done_this_pass"] == 2
    assert state["done"] == 10
