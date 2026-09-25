# Experiment records: the laboratory's backbone

**Version:** `experiment-record/1.0.0` · **code:** `services/rnd/src/pingala_rnd/lab/`
**Store:** `D:/pingala-data/experiments/` (outside the repository)
**Source:** the consultants' Day-1 deliverable (`docs/ml/consultant/handover-2026-09-23.md`), adapted
by `docs/ml/flywheel-plan.md` to SQLite + Parquet on one workstation.

Every kernel run writes one immutable record before it is anything else. Rejected candidates
included: a failed design is data.

## What one record is

The record body is the consultants' schema, **unchanged**, so the store can move to Postgres without
changing meaning:

```json
{
  "experiment_id": "...", "brief_hash": "sha256", "site_hash": "sha256", "seed": 18372,
  "kernel_version": "0.9.0", "schema_version": "1.10.0", "dataset_version": "sha256",
  "model_versions": {"reader": "...", "judge": "...", "pipeline": "..."},
  "parameters": {"/massing/fsi_target": 3.2, "...": 0.0},
  "geometry_metrics": {}, "code_metrics": {}, "context_metrics": {},
  "surrogate_scores": {}, "judge_scores": {},
  "failures": [{"class": "spacing", "rule": "safety.spacing", "detail": "..."}],
  "fitness": {}, "parent_ids": [], "mutation": {"param": "/massing/height_mean", "delta": 0.1},
  "status": "rejected", "wall_time_s": 4.1
}
```

plus a small additive envelope that says where the record came from: `record_version`,
`created_utc`, `source`, `run_group`, `scenario_id`, `view`, `design_hash`, `intent_hash`,
`site_descriptors`, `tags`.

`experiment_id` is a digest of the run's identity (source, run group, scenario, view, seed, kernel
version, design hash), so the same run rerun keeps its id and replaces its row rather than adding
one.

`status` is the consultants' vocabulary — `rejected`, `survived`, `shown`, `picked`, `edited`,
`exported` — plus `error` and `crashed`, which a batch run needs. A design with any **hard** failure
class is `rejected`; the option the product shows first is `shown`.

`SQLITE_DDL` and `POSTGRES_DDL` are both in `lab/records.py`, and a test asserts their field lists
are identical, so the local store cannot drift from the schema that would move to Postgres. Both are
indexed on the consultants' five: `brief_hash`, `site_hash`, `kernel_version`, `status`,
`failure_class` (plus `(source, run_group)`).

## Three representations, one truth

| Where | What | Why |
|---|---|---|
| `jsonl/<run_group>/<shard>.jsonl` | one record a line, appended and flushed | the durable form. A native access violation costs at most the line in flight; a truncated last line is skipped on read |
| `parquet/<run_group>/part-<shard>.parquet` | the same records as one flat row of 141 typed columns | the training form. A surrogate or failure predictor reads only this |
| `experiments.db` (SQLite) | the record body as JSON columns, indexed | queries, counts, filters, the gate |

`pingala rnd lab compact` turns JSONL into Parquet and SQLite rows. It is idempotent: a shard whose
byte size and line count have not changed is skipped, and a rerun of a scenario replaces its row.

Workers never write Parquet or SQLite — only their own JSONL shard — so there is no contention and
no lock to lose to a crash.

## The training table

`schema/parquet-columns.json` in the store is the machine-readable contract (`columns_digest`
changes if a column is added or moved). 141 columns:

| Prefix | Count | What | Role |
|---|---|---|---|
| `p_*` | 38 | intent parameters by UPS pointer (`p_massing_fsi_target`, `p_open_space_ratio`, `p_network_row_width_by_level_local`, …) | surrogate inputs |
| `s_*` | 15 | site descriptors: area, boundary compactness and elongation, adjacent roads, widest road, neighbour count and heights, context streets and their orientation entropy, the code's FSI and height, the code pack, the cap set in force, the city | surrogate inputs |
| `g_*` | 28 | measured outcomes: `g_fsi`, `g_open_share`, `g_daylight_proxy`, `g_spacing_violations`, `g_street_continuity`, `g_intersection_density`, `g_height_max_m`, `g_block_area_m2`, `g_coverage`, `g_pedestrian_share`, `g_breathability`, `g_tower_share`, `g_tree_cover`, `g_street_pattern`, `g_typology_dominant`, … | surrogate targets |
| `c_*` | 9 | the code: compliance, violations, the code's FSI and height, the Explore baseline's permissible FSI, the mode | hard truth |
| `x_*` | 4 | context fit, realism, context similarity, ring coverage | machine metrics |
| `j_*` | 9 | judge v2's scores | a machine metric — it filters, it never labels (flywheel plan rule 3) |
| the rest | | `failure_class`, `failure_classes`, `failures_json`, `fitness_total`, `mutation_param`, `mutation_delta`, `parent_ids`, `status`, `wall_time_s`, `seed`, `design_hash`, versions, `tier`, `split` | targets and filters |

**A value with no data is null, never a guess.** A metric the kernel did not write is left out of the
record and reads as null in the row, which is the constitution's "not considered: no data" in table
form.

**Train on `split == "train"` only.** The 150 scenario ids in
`D:/pingala-data/rnd/conformance-10k/benchmark/excluded-from-training.json` are the frozen benchmark
and must never be trained on.

## The failure taxonomy

`lab/failures.py` holds one closed list of 17 classes and two producers, both deterministic and
model-free:

- `from_metrics` reads the measured design alone. It is what a parameter-sweep run has, and it can
  only see safety, geometry and code failures: `spacing`, `streets`, `heights`, `geometry`,
  `compliance`, `honesty`.
- `from_checks` reads the conformance check results, so it also sees what a brief or an edit asked
  for: `fsi_miss`, `height_cap`, `storeys_cap`, `open_space`, `car_free`, `contradiction`,
  `edit_missed`, `edit_regression`, and `oracle_gap` (a machine metric, so it is *not* a hard class).

`rule` names the thing that broke — a check id and the stage it blamed, a safety floor, a code clause
kind — never a free sentence. The `DCPR-24m` class in the consultants' example does not exist: the
owner ruled on 2026-09-22 that the 24 m party-wall cap was an unfounded assumption.

## Where the rows come from

| Source | Run groups | Rows | What one row is |
|---|---|---|---|
| `rnd` | `rnd-runs-2026-09-22` | 7,200 | one option of one of the 900 scored R&D scenario runs |
| `memory` | `design-memory-2026-09-22` | 7,200 | one design-memory row (the same designs under the memory's own features, kept apart so a training job does not double-count) |
| `conformance` | `conformance-<label>` | one per measured view | the top option, the as-briefed option and the edited top option of a conformance run |
| `sweep` | `sweep-10k` | one per plan item | one kernel run of one parameter sample or perturbation |
| `benchmark` | reserved | | runs of the frozen benchmark |

`pingala rnd lab migrate` brings the first three in, read-only on their sources.

## Commands

```sh
uv run pingala rnd lab migrate     # the 900 R&D runs, the 7,200 memory rows, the conformance runs
uv run pingala rnd lab compact     # JSONL -> Parquet + the SQLite index (idempotent)
uv run pingala rnd lab stats       # rows by source, status, run group, kernel version, failure class
uv run pingala rnd lab schema      # the Parquet path and what its columns mean
```

## What this is not

It is not a design store. Geometry lives in the variant files the runs keep; a record carries the
design's **hash** and its measurements, which is what makes a row reproducible from its seed and
cheap to train on.

It is not a label store. Judge v2's scores and the Claude oracle's expectations are machine metrics
and are kept in their own columns, apart from the hard truth in `g_*` and `c_*`. Human preference,
when it exists, goes in its own dataset, not here.
