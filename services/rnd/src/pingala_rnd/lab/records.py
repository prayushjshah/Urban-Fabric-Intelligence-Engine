"""The experiment record, and the store that keeps it (SQLite index + Parquet shards).

One record per kernel run, immutable, rejected candidates included. The record body is the
consultants' schema **unchanged** (``docs/ml/consultant/handover-2026-09-23.md``):

    experiment_id, brief_hash, site_hash, seed, kernel_version, schema_version, dataset_version,
    model_versions, parameters, geometry_metrics, code_metrics, context_metrics, surrogate_scores,
    judge_scores, failures[{class, rule, detail}], fitness, parent_ids, mutation, status,
    wall_time_s

with a small, additive envelope that says where the record came from (``source``, ``run_group``,
``scenario_id``, ``view``, ``created_utc``, ``record_version``, ``tags``). :data:`POSTGRES_DDL` is
the same schema as a Postgres table, so the store moves to Postgres unchanged when the owner ever
leaves this machine; :data:`SQLITE_DDL` is the local mirror.

**Two representations, one truth.**

- *JSONL* (``jsonl/<run_group>/<shard>.jsonl``) is what a worker writes: one line per record,
  appended and flushed, so a native crash costs at most the line in flight. This is the durable
  form.
- *Parquet* (``parquet/<run_group>/part-<shard>.parquet``) is the training form: the same records
  flattened to one row of typed columns (:data:`COLUMNS`), produced by :meth:`ExperimentStore.
  compact`. A surrogate or failure predictor reads only this.
- *SQLite* (``experiments.db``) is the query index, with the consultants' indexes: ``brief_hash``,
  ``site_hash``, ``kernel_version``, ``status`` and the failure class.

Compaction is idempotent: ``experiment_id`` is a digest of the identity fields, so a rerun of the
same scenario under the same versions replaces its row rather than adding one.

**Measurements are immutable; the classification derived from them is not.** ``failures`` and
``status`` are a deterministic function of the measured metrics, so a correction to the failure
taxonomy is applied by recomputing them (``pingala rnd lab reclassify``), which writes a corrected
record under the same ``experiment_id`` and lets compaction replace the row. The kernel is never
re-run for it, and no measured number changes.
"""

from __future__ import annotations

import hashlib
import json
import math
import sqlite3
from collections.abc import Iterable, Iterator, Mapping, Sequence
from contextlib import suppress
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

RECORD_VERSION = "experiment-record/1.0.0"

#: The consultants' record keys, in their order. Anything else is envelope.
BODY_KEYS: tuple[str, ...] = (
    "experiment_id",
    "brief_hash",
    "site_hash",
    "seed",
    "kernel_version",
    "schema_version",
    "dataset_version",
    "model_versions",
    "parameters",
    "geometry_metrics",
    "code_metrics",
    "context_metrics",
    "surrogate_scores",
    "judge_scores",
    "failures",
    "fitness",
    "parent_ids",
    "mutation",
    "status",
    "wall_time_s",
)
ENVELOPE_KEYS: tuple[str, ...] = (
    "record_version",
    "created_utc",
    "source",
    "run_group",
    "scenario_id",
    "view",
    "design_hash",
    "intent_hash",
    "site_descriptors",
    "tags",
)

#: ``status``: the consultants' vocabulary plus the two a batch run needs.
STATUSES: frozenset[str] = frozenset(
    {"rejected", "survived", "shown", "picked", "edited", "exported", "error", "crashed"}
)
#: ``source``: which producer wrote the record.
SOURCES: frozenset[str] = frozenset(
    {"conformance", "sweep", "rnd", "memory", "benchmark"}
)


def now_utc() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def sha(*parts: object) -> str:
    return hashlib.sha256("|".join("" if p is None else str(p) for p in parts).encode()).hexdigest()


def brief_hash(text: str) -> str:
    """Hash of the *normalised* brief text, so the same ask in different spacing shares a row."""
    return sha("brief", " ".join(str(text).strip().lower().split()))


def experiment_id(*parts: object) -> str:
    """A deterministic id: the same run, rerun, keeps its id (so compaction replaces, never
    duplicates)."""
    return sha("experiment", *parts)[:32]


# --------------------------------------------------------------------------------- the flat table

#: Intent parameters carried as their own columns. The pointer is the UPS path the optimiser and
#: the sweep both use, so a record's parameters line up with :mod:`.sweep`'s sample.
PARAM_POINTERS: tuple[str, ...] = (
    "/blocks/courtyard_presence",
    "/blocks/parcel_depth",
    "/blocks/parcel_frontage",
    "/blocks/shape_irregularity",
    "/blocks/size_max",
    "/blocks/size_min",
    "/blocks/corner_chamfer_m",
    "/massing/building_depth",
    "/massing/fsi_target",
    "/massing/ground_coverage",
    "/massing/height_max",
    "/massing/height_mean",
    "/massing/height_min",
    "/massing/height_variance",
    "/mobility/one_way_ratio",
    "/mobility/parking/ratio_per_100m2",
    "/mobility/pedestrian_only_share",
    "/mobility/transit_stops",
    "/network/block_perimeter_max",
    "/network/carriageway_split/arterial",
    "/network/carriageway_split/local",
    "/network/connectivity_index",
    "/network/dead_end_ratio",
    "/network/hierarchy_levels",
    "/network/intersection_spacing",
    "/network/organicness",
    "/network/row_width_by_level/arterial",
    "/network/row_width_by_level/collector",
    "/network/row_width_by_level/lane",
    "/network/row_width_by_level/local",
    "/network/row_width_by_level/pedestrian",
    "/open_space/ratio",
    "/open_space/tree_cover_target",
    "/street_edge/active_frontage_share",
    "/street_edge/build_to_line",
    "/street_edge/hw_ratio",
    "/street_edge/setback",
    "/street_edge/wall_continuity",
)


def param_column(pointer: str) -> str:
    return "p_" + pointer.strip("/").replace("/", "_")


#: Measurable outcomes a surrogate is trained on (their names in ``geometry_metrics``).
GEOMETRY_METRICS: tuple[str, ...] = (
    "fsi",
    "open_share",
    "height_max_m",
    "height_mean_m",
    "height_std_m",
    "floors_max",
    "coverage",
    "block_area_m2",
    "blocks",
    "buildings",
    "intersection_density",
    "street_continuity",
    "daylight_proxy",
    "breathability",
    "spacing_violations",
    "street_issues",
    "narrow_edges",
    "orientation_entropy",
    "pedestrian_share",
    "on_street_parking",
    "tower_share",
    "court_blocks",
    "tree_cover",
    "built_area_m2",
    "edges",
    # appended (not inserted) so the published column set only grows: every building has a height
    # and at least one floor. Kept as a measurement so the failure classes can be recomputed from
    # the record without re-running the kernel.
    "heights_ok",
)
GEOMETRY_LABELS: tuple[str, ...] = ("street_pattern", "typology_dominant", "typology")

CODE_METRICS: tuple[str, ...] = (
    "compliant",
    "violations",
    "code_fsi",
    "code_height_m",
    "code_height_fixed_m",
    "baseline_fsi_permissible",
    "fsi_vs_code",
)
CODE_LABELS: tuple[str, ...] = ("mode", "code_pack")

CONTEXT_METRICS: tuple[str, ...] = (
    "context_fit",
    "realism",
    "context_similarity",
    "ring_coverage",
)

JUDGE_METRICS: tuple[str, ...] = (
    "fidelity",
    "realism",
    "compliance",
    "continuity",
    "breathability",
    "liveability",
    "diversity",
    "metric_fit",
    "gated_total",
)

SITE_DESCRIPTORS: tuple[str, ...] = (
    "area_ha",
    "compactness",
    "elongation",
    "adjacent_roads",
    "widest_road_m",
    "neighbours",
    "neighbour_mean_height_m",
    "neighbour_tallest_m",
    "context_streets",
    "context_entropy",
    "code_fsi",
    "code_height_m",
)
SITE_LABELS: tuple[str, ...] = ("code_pack", "cap_set", "city")


def _cols() -> list[tuple[str, str]]:
    """(column, logical type) of the flat training table, in order."""
    out: list[tuple[str, str]] = [
        ("experiment_id", "str"),
        ("record_version", "str"),
        ("created_utc", "str"),
        ("source", "str"),
        ("run_group", "str"),
        ("scenario_id", "str"),
        ("view", "str"),
        ("status", "str"),
        ("wall_time_s", "float"),
        ("seed", "int"),
        ("brief_hash", "str"),
        ("site_hash", "str"),
        ("intent_hash", "str"),
        ("design_hash", "str"),
        ("kernel_version", "str"),
        ("schema_version", "str"),
        ("dataset_version", "str"),
        ("pipeline_version", "str"),
        ("checks_version", "str"),
        ("judge_version", "str"),
        ("reader_version", "str"),
        ("edit_reader_version", "str"),
        ("tier", "str"),
        ("split", "str"),
    ]
    out += [(param_column(p), "float") for p in PARAM_POINTERS]
    out += [(f"s_{n}", "float") for n in SITE_DESCRIPTORS]
    out += [(f"s_{n}", "str") for n in SITE_LABELS]
    out += [(f"g_{n}", "float") for n in GEOMETRY_METRICS]
    out += [(f"g_{n}", "str") for n in GEOMETRY_LABELS]
    out += [(f"c_{n}", "float") for n in CODE_METRICS]
    out += [(f"c_{n}", "str") for n in CODE_LABELS]
    out += [(f"x_{n}", "float") for n in CONTEXT_METRICS]
    out += [(f"j_{n}", "float") for n in JUDGE_METRICS]
    out += [
        ("failure_count", "int"),
        ("failure_class", "str"),
        ("failure_rule", "str"),
        ("failure_classes", "str"),
        ("fitness_total", "float"),
        ("mutation_param", "str"),
        ("mutation_delta", "float"),
        ("parent_ids", "str"),
        ("tags", "str"),
        ("parameters_json", "str"),
        ("surrogate_json", "str"),
        ("failures_json", "str"),
        ("fitness_json", "str"),
        ("extra_json", "str"),
    ]
    return out


COLUMNS: tuple[tuple[str, str], ...] = tuple(_cols())
COLUMN_NAMES: tuple[str, ...] = tuple(name for name, _ in COLUMNS)
COLUMN_TYPES: dict[str, str] = dict(COLUMNS)


def columns_digest() -> str:
    return sha("columns", json.dumps(list(COLUMNS)))[:16]


#: The consultants' Postgres schema, kept so the store can move without a migration of meaning.
POSTGRES_DDL = """
-- Pingala experiment records (the consultants' Day-1 schema, unchanged).
-- Local runs keep the same fields in SQLite + Parquet; this DDL is what a move to Postgres uses.
CREATE TABLE IF NOT EXISTS experiments (
  experiment_id     TEXT PRIMARY KEY,
  record_version    TEXT NOT NULL,
  created_utc       TIMESTAMPTZ NOT NULL,
  source            TEXT NOT NULL,
  run_group         TEXT NOT NULL,
  scenario_id       TEXT,
  view              TEXT,
  brief_hash        TEXT NOT NULL,
  site_hash         TEXT NOT NULL,
  intent_hash       TEXT,
  design_hash       TEXT,
  seed              BIGINT NOT NULL,
  kernel_version    TEXT NOT NULL,
  schema_version    TEXT NOT NULL,
  dataset_version   TEXT,
  model_versions    JSONB NOT NULL DEFAULT '{}'::jsonb,
  parameters        JSONB NOT NULL DEFAULT '{}'::jsonb,
  geometry_metrics  JSONB NOT NULL DEFAULT '{}'::jsonb,
  code_metrics      JSONB NOT NULL DEFAULT '{}'::jsonb,
  context_metrics   JSONB NOT NULL DEFAULT '{}'::jsonb,
  surrogate_scores  JSONB NOT NULL DEFAULT '{}'::jsonb,
  judge_scores      JSONB NOT NULL DEFAULT '{}'::jsonb,
  failures          JSONB NOT NULL DEFAULT '[]'::jsonb,
  fitness           JSONB NOT NULL DEFAULT '{}'::jsonb,
  parent_ids        TEXT[] NOT NULL DEFAULT '{}',
  mutation          JSONB NOT NULL DEFAULT '{}'::jsonb,
  status            TEXT NOT NULL,
  wall_time_s       DOUBLE PRECISION,
  failure_class     TEXT,
  site_descriptors  JSONB NOT NULL DEFAULT '{}'::jsonb,
  tags              TEXT[] NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS experiments_brief_hash_idx     ON experiments (brief_hash);
CREATE INDEX IF NOT EXISTS experiments_site_hash_idx      ON experiments (site_hash);
CREATE INDEX IF NOT EXISTS experiments_kernel_version_idx ON experiments (kernel_version);
CREATE INDEX IF NOT EXISTS experiments_status_idx         ON experiments (status);
CREATE INDEX IF NOT EXISTS experiments_failure_class_idx  ON experiments (failure_class);
CREATE INDEX IF NOT EXISTS experiments_source_group_idx   ON experiments (source, run_group);
""".strip()

SQLITE_DDL = """
CREATE TABLE IF NOT EXISTS experiments (
  experiment_id TEXT PRIMARY KEY,
  record_version TEXT NOT NULL,
  created_utc TEXT NOT NULL,
  source TEXT NOT NULL,
  run_group TEXT NOT NULL,
  scenario_id TEXT,
  view TEXT,
  brief_hash TEXT NOT NULL,
  site_hash TEXT NOT NULL,
  intent_hash TEXT,
  design_hash TEXT,
  seed INTEGER NOT NULL,
  kernel_version TEXT NOT NULL,
  schema_version TEXT NOT NULL,
  dataset_version TEXT,
  model_versions TEXT NOT NULL DEFAULT '{}',
  parameters TEXT NOT NULL DEFAULT '{}',
  geometry_metrics TEXT NOT NULL DEFAULT '{}',
  code_metrics TEXT NOT NULL DEFAULT '{}',
  context_metrics TEXT NOT NULL DEFAULT '{}',
  surrogate_scores TEXT NOT NULL DEFAULT '{}',
  judge_scores TEXT NOT NULL DEFAULT '{}',
  failures TEXT NOT NULL DEFAULT '[]',
  fitness TEXT NOT NULL DEFAULT '{}',
  parent_ids TEXT NOT NULL DEFAULT '[]',
  mutation TEXT NOT NULL DEFAULT '{}',
  status TEXT NOT NULL,
  wall_time_s REAL,
  failure_class TEXT,
  site_descriptors TEXT NOT NULL DEFAULT '{}',
  tags TEXT NOT NULL DEFAULT '[]'
);
CREATE INDEX IF NOT EXISTS experiments_brief_hash_idx     ON experiments (brief_hash);
CREATE INDEX IF NOT EXISTS experiments_site_hash_idx      ON experiments (site_hash);
CREATE INDEX IF NOT EXISTS experiments_kernel_version_idx ON experiments (kernel_version);
CREATE INDEX IF NOT EXISTS experiments_status_idx         ON experiments (status);
CREATE INDEX IF NOT EXISTS experiments_failure_class_idx  ON experiments (failure_class);
CREATE INDEX IF NOT EXISTS experiments_source_group_idx   ON experiments (source, run_group);
CREATE TABLE IF NOT EXISTS shards (
  shard_key TEXT PRIMARY KEY, run_group TEXT NOT NULL, source TEXT NOT NULL,
  jsonl_bytes INTEGER NOT NULL, jsonl_lines INTEGER NOT NULL, rows INTEGER NOT NULL,
  parquet TEXT, compacted_utc TEXT NOT NULL
);
""".strip()

_SQL_FIELDS: tuple[str, ...] = (
    "experiment_id", "record_version", "created_utc", "source", "run_group", "scenario_id",
    "view", "brief_hash", "site_hash", "intent_hash", "design_hash", "seed", "kernel_version",
    "schema_version", "dataset_version", "model_versions", "parameters", "geometry_metrics",
    "code_metrics", "context_metrics", "surrogate_scores", "judge_scores", "failures", "fitness",
    "parent_ids", "mutation", "status", "wall_time_s", "failure_class", "site_descriptors", "tags",
)
_JSON_FIELDS = frozenset({
    "model_versions", "parameters", "geometry_metrics", "code_metrics", "context_metrics",
    "surrogate_scores", "judge_scores", "failures", "fitness", "parent_ids", "mutation",
    "site_descriptors", "tags",
})


# ------------------------------------------------------------------------------------ making one


def make_record(
    *,
    source: str,
    run_group: str,
    status: str,
    seed: int,
    brief_hash: str,
    site_hash: str,
    kernel_version: str,
    schema_version: str,
    scenario_id: str | None = None,
    view: str | None = None,
    dataset_version: str | None = None,
    model_versions: Mapping[str, Any] | None = None,
    parameters: Mapping[str, Any] | None = None,
    geometry_metrics: Mapping[str, Any] | None = None,
    code_metrics: Mapping[str, Any] | None = None,
    context_metrics: Mapping[str, Any] | None = None,
    surrogate_scores: Mapping[str, Any] | None = None,
    judge_scores: Mapping[str, Any] | None = None,
    failures: Sequence[Mapping[str, Any]] | None = None,
    fitness: Mapping[str, Any] | None = None,
    parent_ids: Sequence[str] | None = None,
    mutation: Mapping[str, Any] | None = None,
    wall_time_s: float | None = None,
    design_hash: str | None = None,
    intent_hash: str | None = None,
    site_descriptors: Mapping[str, Any] | None = None,
    tags: Sequence[str] | None = None,
    identity: Sequence[object] | None = None,
) -> dict[str, Any]:
    """One immutable experiment record (the consultants' body plus our envelope).

    ``identity`` fixes ``experiment_id``: the same run, rerun under the same versions, keeps its
    id. It defaults to (source, run_group, scenario_id, view, seed, kernel version, design hash).
    """
    if source not in SOURCES:
        raise ValueError(f"unknown source {source!r} (expected one of {sorted(SOURCES)})")
    if status not in STATUSES:
        raise ValueError(f"unknown status {status!r} (expected one of {sorted(STATUSES)})")
    ident = identity if identity is not None else (
        source, run_group, scenario_id, view, seed, kernel_version, design_hash,
    )
    fails = [dict(f) for f in failures or []]
    record: dict[str, Any] = {
        "experiment_id": experiment_id(*ident),
        "brief_hash": brief_hash,
        "site_hash": site_hash,
        "seed": int(seed),
        "kernel_version": kernel_version,
        "schema_version": schema_version,
        "dataset_version": dataset_version,
        "model_versions": dict(model_versions or {}),
        "parameters": dict(parameters or {}),
        "geometry_metrics": dict(geometry_metrics or {}),
        "code_metrics": dict(code_metrics or {}),
        "context_metrics": dict(context_metrics or {}),
        "surrogate_scores": dict(surrogate_scores or {}),
        "judge_scores": dict(judge_scores or {}),
        "failures": fails,
        "fitness": dict(fitness or {}),
        "parent_ids": [str(p) for p in parent_ids or []],
        "mutation": dict(mutation or {}),
        "status": status,
        "wall_time_s": None if wall_time_s is None else round(float(wall_time_s), 3),
        "record_version": RECORD_VERSION,
        "created_utc": now_utc(),
        "source": source,
        "run_group": run_group,
        "scenario_id": scenario_id,
        "view": view,
        "design_hash": design_hash,
        "intent_hash": intent_hash,
        "site_descriptors": dict(site_descriptors or {}),
        "tags": [str(t) for t in tags or []],
    }
    return record


def primary_failure(record: Mapping[str, Any]) -> tuple[str | None, str | None]:
    """The failure a gate or a predictor keys on: the first of the record's failures."""
    for f in record.get("failures") or []:
        return (str(f.get("class") or "") or None, str(f.get("rule") or "") or None)
    return (None, None)


def validate(record: Mapping[str, Any]) -> None:
    """Raise if the record is not a well-formed experiment record."""
    missing = [k for k in BODY_KEYS if k not in record]
    if missing:
        raise ValueError(f"experiment record missing {missing}")
    if record["status"] not in STATUSES:
        raise ValueError(f"bad status {record['status']!r}")
    if record.get("source") not in SOURCES:
        raise ValueError(f"bad source {record.get('source')!r}")
    for key in ("model_versions", "parameters", "geometry_metrics", "code_metrics",
                "context_metrics", "surrogate_scores", "judge_scores", "fitness", "mutation"):
        if not isinstance(record[key], dict):
            raise ValueError(f"{key} must be an object")
    if not isinstance(record["failures"], list):
        raise ValueError("failures must be a list")
    for f in record["failures"]:
        if not isinstance(f, dict) or "class" not in f:
            raise ValueError("every failure needs a class")


# ------------------------------------------------------------------------------------ flattening


def _f(x: Any) -> float | None:
    if isinstance(x, bool):
        return 1.0 if x else 0.0
    if isinstance(x, int | float):
        value = float(x)
        return value if math.isfinite(value) else None
    return None


def _s(x: Any) -> str | None:
    if x is None or isinstance(x, dict | list):
        return None
    text = str(x)
    return text or None


def flatten(record: Mapping[str, Any]) -> dict[str, Any]:
    """The record as one row of :data:`COLUMNS` (the training table)."""
    models = record.get("model_versions") or {}
    params = record.get("parameters") or {}
    geo = record.get("geometry_metrics") or {}
    code = record.get("code_metrics") or {}
    ctx = record.get("context_metrics") or {}
    judge = record.get("judge_scores") or {}
    site = record.get("site_descriptors") or {}
    fitness = record.get("fitness") or {}
    fcls, frule = primary_failure(record)
    tags = record.get("tags") or []
    tag_map = dict(t.split(":", 1) for t in tags if isinstance(t, str) and ":" in t)
    row: dict[str, Any] = {
        "experiment_id": record["experiment_id"],
        "record_version": record.get("record_version", RECORD_VERSION),
        "created_utc": record.get("created_utc"),
        "source": record.get("source"),
        "run_group": record.get("run_group"),
        "scenario_id": record.get("scenario_id"),
        "view": record.get("view"),
        "status": record["status"],
        "wall_time_s": _f(record.get("wall_time_s")),
        "seed": int(record.get("seed") or 0),
        "brief_hash": record.get("brief_hash"),
        "site_hash": record.get("site_hash"),
        "intent_hash": record.get("intent_hash"),
        "design_hash": record.get("design_hash"),
        "kernel_version": record.get("kernel_version"),
        "schema_version": record.get("schema_version"),
        "dataset_version": record.get("dataset_version"),
        "pipeline_version": _s(models.get("pipeline")),
        "checks_version": _s(models.get("checks")),
        "judge_version": _s(models.get("judge")),
        "reader_version": _s(models.get("reader")),
        "edit_reader_version": _s(models.get("edit_reader")),
        "tier": tag_map.get("tier"),
        "split": tag_map.get("split"),
        "failure_count": len(record.get("failures") or []),
        "failure_class": fcls,
        "failure_rule": frule,
        "failure_classes": ",".join(
            sorted({str(f.get("class")) for f in record.get("failures") or []})
        )
        or None,
        "fitness_total": _f(fitness.get("total")),
        "mutation_param": _s((record.get("mutation") or {}).get("param")),
        "mutation_delta": _f((record.get("mutation") or {}).get("delta")),
        "parent_ids": ",".join(record.get("parent_ids") or []) or None,
        "tags": ",".join(str(t) for t in tags) or None,
        "parameters_json": json.dumps(params, sort_keys=True) if params else None,
        "surrogate_json": json.dumps(record.get("surrogate_scores") or {}, sort_keys=True)
        if record.get("surrogate_scores") else None,
        "failures_json": json.dumps(record.get("failures") or [], sort_keys=True)
        if record.get("failures") else None,
        "fitness_json": json.dumps(fitness, sort_keys=True) if fitness else None,
        "extra_json": None,
    }
    for pointer in PARAM_POINTERS:
        row[param_column(pointer)] = _f(params.get(pointer))
    for name in SITE_DESCRIPTORS:
        row[f"s_{name}"] = _f(site.get(name))
    for name in SITE_LABELS:
        row[f"s_{name}"] = _s(site.get(name))
    for name in GEOMETRY_METRICS:
        row[f"g_{name}"] = _f(geo.get(name))
    for name in GEOMETRY_LABELS:
        row[f"g_{name}"] = _s(geo.get(name))
    for name in CODE_METRICS:
        row[f"c_{name}"] = _f(code.get(name))
    for name in CODE_LABELS:
        row[f"c_{name}"] = _s(code.get(name))
    for name in CONTEXT_METRICS:
        row[f"x_{name}"] = _f(ctx.get(name))
    for name in JUDGE_METRICS:
        row[f"j_{name}"] = _f(judge.get(name))
    unknown = {k: v for k, v in record.items() if k not in BODY_KEYS and k not in ENVELOPE_KEYS}
    if unknown:
        row["extra_json"] = json.dumps(unknown, sort_keys=True, default=str)
    return {name: row.get(name) for name in COLUMN_NAMES}


def arrow_schema() -> Any:
    import pyarrow as pa

    kinds = {"str": pa.string(), "float": pa.float64(), "int": pa.int64()}
    return pa.schema([pa.field(name, kinds[kind]) for name, kind in COLUMNS])


def table(records: Sequence[Mapping[str, Any]]) -> Any:
    """A pyarrow table of :data:`COLUMNS` from records (already flat rows are passed through)."""
    import pyarrow as pa

    rows = [r if "g_fsi" in r and "geometry_metrics" not in r else flatten(r) for r in records]
    data = {name: [r.get(name) for r in rows] for name in COLUMN_NAMES}
    return pa.table(data, schema=arrow_schema())


# ------------------------------------------------------------------------------------ the writer


class RecordWriter:
    """Append-only JSONL writer, one file per (run group, shard). Crash-safe by construction: a
    record is one line, written and flushed; a native crash loses at most the line in flight."""

    def __init__(self, root: Path, run_group: str, shard: str) -> None:
        self.root = Path(root)
        self.run_group = run_group
        self.shard = shard
        self.path = self.root / "jsonl" / run_group / f"{shard}.jsonl"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.written = 0

    def write(self, record: Mapping[str, Any]) -> None:
        validate(record)
        line = json.dumps(record, sort_keys=True, default=str, ensure_ascii=False)
        with self.path.open("a", encoding="utf-8", newline="\n") as fh:
            fh.write(line + "\n")
            fh.flush()
        self.written += 1

    def write_all(self, records: Iterable[Mapping[str, Any]]) -> int:
        n = 0
        for record in records:
            self.write(record)
            n += 1
        return n


def read_jsonl(path: Path) -> Iterator[dict[str, Any]]:
    """Records of a shard, skipping a truncated last line (the cost of a native crash)."""
    if not path.is_file():
        return
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                item = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(item, dict) and "experiment_id" in item:
                yield item


# ------------------------------------------------------------------------------------- the store


class ExperimentStore:
    """The record store: JSONL shards in, Parquet + a SQLite index out."""

    def __init__(self, root: Path) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        (self.root / "schema").mkdir(parents=True, exist_ok=True)
        self.db_path = self.root / "experiments.db"
        self.conn = sqlite3.connect(self.db_path, timeout=120)
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.executescript(SQLITE_DDL)
        self.conn.commit()
        self._write_schema_files()

    def close(self) -> None:
        with suppress(Exception):
            self.conn.close()

    def __enter__(self) -> ExperimentStore:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def _write_schema_files(self) -> None:
        (self.root / "schema" / "postgres.sql").write_text(POSTGRES_DDL + "\n", encoding="utf-8")
        (self.root / "schema" / "parquet-columns.json").write_text(
            json.dumps(
                {
                    "record_version": RECORD_VERSION,
                    "columns_digest": columns_digest(),
                    "columns": [{"name": n, "type": t} for n, t in COLUMNS],
                    "param_pointers": list(PARAM_POINTERS),
                    "geometry_metrics": list(GEOMETRY_METRICS),
                    "note": "one row per kernel run; p_* intent parameters, s_* site descriptors, "
                            "g_* measured outcomes, c_* code, x_* context, j_* judge",
                },
                indent=1,
            )
            + "\n",
            encoding="utf-8",
        )

    def writer(self, run_group: str, shard: str) -> RecordWriter:
        return RecordWriter(self.root, run_group, shard)

    # ------------------------------------------------------------------ compaction

    def jsonl_shards(self, run_group: str | None = None) -> list[Path]:
        base = self.root / "jsonl"
        if not base.is_dir():
            return []
        groups = ([base / run_group] if run_group
                  else sorted(p for p in base.iterdir() if p.is_dir()))
        return [p for g in groups if g.is_dir() for p in sorted(g.glob("*.jsonl"))]

    def compact(self, run_group: str | None = None, *, force: bool = False) -> dict[str, Any]:
        """Turn JSONL shards into Parquet parts and SQLite rows. Idempotent; a shard whose size
        and line count have not changed is skipped unless ``force``.

        A shard that *replaces* records already in the store (a rerun, or a reclassification) would
        leave the superseded rows behind in their old Parquet part, so a consumer reading every part
        would see the same ``experiment_id`` twice with different derived columns. When that happens
        the run group's Parquet is rebuilt from the SQLite index, which holds exactly one row per
        experiment, into a single part.
        """
        import pyarrow.parquet as pq

        done: list[dict[str, Any]] = []
        rebuild: set[str] = set()
        for path in self.jsonl_shards(run_group):
            group = path.parent.name
            key = f"{group}/{path.stem}"
            records = list(read_jsonl(path))
            size = path.stat().st_size
            row = self.conn.execute(
                "SELECT jsonl_bytes, jsonl_lines FROM shards WHERE shard_key=?", (key,)
            ).fetchone()
            if row and not force and int(row[0]) == size and int(row[1]) == len(records):
                continue
            if not records:
                continue
            if self._replaces_existing(records, key):
                rebuild.add(group)
            out = self.root / "parquet" / group / f"part-{path.stem}.parquet"
            out.parent.mkdir(parents=True, exist_ok=True)
            pq.write_table(table(records), out, compression="zstd")
            self._index(records)
            source = str(records[0].get("source") or "")
            with self.conn:
                self.conn.execute(
                    "INSERT OR REPLACE INTO shards(shard_key, run_group, source, jsonl_bytes, "
                    "jsonl_lines, rows, parquet, compacted_utc) VALUES (?,?,?,?,?,?,?,?)",
                    (key, group, source, size, len(records), len(records),
                     str(out.relative_to(self.root).as_posix()), now_utc()),
                )
            done.append({"shard": key, "rows": len(records), "parquet": out.name})
        rebuilt = [{"run_group": g, "rows": self.rebuild_parquet(g)} for g in sorted(rebuild)]
        self.write_manifest()
        return {"shards": done, "rows": sum(int(d["rows"]) for d in done),
                "rebuilt": rebuilt, "total": self.count()}

    def _replaces_existing(self, records: Sequence[Mapping[str, Any]], shard_key: str) -> bool:
        """True when a record's experiment already has a row from a *different* shard."""
        ids = [str(r["experiment_id"]) for r in records]
        for start in range(0, len(ids), 500):
            chunk = ids[start:start + 500]
            marks = ",".join("?" for _ in chunk)
            row = self.conn.execute(
                f"SELECT COUNT(*) FROM experiments WHERE experiment_id IN ({marks})", chunk
            ).fetchone()
            if int(row[0]):
                return True
        # a shard that was compacted before and has grown replaces nothing new, but a shard that
        # was rewritten in place (same ids, new content) does
        row = self.conn.execute(
            "SELECT rows FROM shards WHERE shard_key=?", (shard_key,)
        ).fetchone()
        return bool(row) and int(row[0]) > len(ids)

    def rebuild_parquet(self, run_group: str) -> int:
        """Rewrite one run group's Parquet as a single part from the SQLite index (one row per
        experiment). Returns the row count."""
        import pyarrow.parquet as pq

        records = self.records(run_group=run_group)
        folder = self.root / "parquet" / run_group
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / "part-000.parquet"
        pq.write_table(table(records), target, compression="zstd")
        for path in sorted(folder.glob("*.parquet")):
            if path != target:
                path.unlink(missing_ok=True)
        with self.conn:
            self.conn.execute(
                "UPDATE shards SET parquet=? WHERE run_group=?",
                (str(target.relative_to(self.root).as_posix()), run_group),
            )
        return len(records)

    def _index(self, records: Sequence[Mapping[str, Any]]) -> None:
        marks = ",".join("?" for _ in _SQL_FIELDS)
        rows = []
        for record in records:
            fcls, _ = primary_failure(record)
            values = []
            for field in _SQL_FIELDS:
                if field == "failure_class":
                    values.append(fcls)
                elif field in _JSON_FIELDS:
                    values.append(json.dumps(record.get(field) or ({} if field != "parent_ids"
                                                                   and field != "tags" else []),
                                             sort_keys=True, default=str))
                else:
                    values.append(record.get(field))
            rows.append(tuple(values))
        with self.conn:
            self.conn.executemany(
                f"INSERT OR REPLACE INTO experiments({','.join(_SQL_FIELDS)}) VALUES ({marks})",
                rows,
            )

    # ------------------------------------------------------------------ queries

    def count(self, **where: Any) -> int:
        clause, args = _where(where)
        row = self.conn.execute(f"SELECT COUNT(*) FROM experiments{clause}", args).fetchone()
        return int(row[0])

    def counts_by(self, column: str, **where: Any) -> dict[str, int]:
        if column not in _SQL_FIELDS:
            raise ValueError(f"not an indexed column: {column}")
        clause, args = _where(where)
        rows = self.conn.execute(
            f"SELECT {column}, COUNT(*) FROM experiments{clause} GROUP BY {column} "
            f"ORDER BY COUNT(*) DESC",
            args,
        ).fetchall()
        return {("" if r[0] is None else str(r[0])): int(r[1]) for r in rows}

    def records(self, *, limit: int | None = None, **where: Any) -> list[dict[str, Any]]:
        clause, args = _where(where)
        sql = f"SELECT {','.join(_SQL_FIELDS)} FROM experiments{clause} ORDER BY experiment_id"
        if limit:
            sql += f" LIMIT {int(limit)}"
        out = []
        for row in self.conn.execute(sql, args):
            item = dict(zip(_SQL_FIELDS, row, strict=True))
            for field in _JSON_FIELDS:
                with suppress(Exception):
                    item[field] = json.loads(item[field] or "{}")
            out.append(item)
        return out

    def parquet_paths(self, run_group: str | None = None) -> list[Path]:
        base = self.root / "parquet"
        if not base.is_dir():
            return []
        pattern = f"{run_group}/*.parquet" if run_group else "*/*.parquet"
        return sorted(base.glob(pattern))

    def dataset(self, run_group: str | None = None) -> Any:
        """Every Parquet part as one pyarrow table (the training corpus)."""
        import pyarrow as pa
        import pyarrow.parquet as pq

        paths = self.parquet_paths(run_group)
        if not paths:
            return table([])
        return pa.concat_tables([pq.read_table(p) for p in paths], promote_options="default")

    def write_manifest(self) -> dict[str, Any]:
        manifest = {
            "record_version": RECORD_VERSION,
            "columns_digest": columns_digest(),
            "written_utc": now_utc(),
            "rows": self.count(),
            "by_source": self.counts_by("source"),
            "by_status": self.counts_by("status"),
            "by_run_group": self.counts_by("run_group"),
            "by_kernel_version": self.counts_by("kernel_version"),
            "by_failure_class": self.counts_by("failure_class"),
            "parquet_parts": [str(p.relative_to(self.root).as_posix())
                              for p in self.parquet_paths()],
        }
        (self.root / "manifest.json").write_text(
            json.dumps(manifest, indent=1) + "\n", encoding="utf-8"
        )
        return manifest


def reclassify(
    store: ExperimentStore,
    *,
    run_group: str | None = None,
    source: str | None = None,
    shard: str = "reclassified",
) -> dict[str, Any]:
    """Recompute ``failures`` and ``status`` from each record's stored measurements.

    The measurements never change; only the classification derived from them does. A correction to
    the failure taxonomy is applied here rather than by re-running the kernel: each corrected record
    keeps its ``experiment_id``, so compaction replaces its row. Only records whose failures come
    from the measurements alone are touched — a conformance record also carries classes derived from
    its check results, which this cannot recompute, so those keep the failures they have and only
    the metric-derived ones are refreshed.
    """
    from pingala_rnd.lab import failures as fx

    rows = store.records(run_group=run_group, source=source)
    changed: list[dict[str, Any]] = []
    for row in rows:
        if str(row.get("status")) in ("error", "crashed"):
            continue
        geometry = dict(row.get("geometry_metrics") or {})
        code = dict(row.get("code_metrics") or {})
        if not geometry:
            continue
        measured = {
            **geometry,
            "violations": code.get("violations", 0.0),
            "passed": bool(code.get("compliant", True)),
            # the stored measurement, not a reconstruction; older records without it fall back to
            # "there is at least one building", which is all they can support
            "heights_ok": geometry["heights_ok"] if "heights_ok" in geometry
            else float(geometry.get("buildings") or 0) > 0,
        }
        derived = fx.from_metrics(measured, mode=str(code.get("mode") or "explore"))
        kept = [f for f in row.get("failures") or []
                if str(f.get("class")) not in _METRIC_CLASSES]
        failures = [*derived, *kept]
        status = fx.status_for(failures, shown=str(row.get("status")) == "shown")
        before = json.dumps(row.get("failures") or [], sort_keys=True)
        after = json.dumps(failures, sort_keys=True)
        if before == after and status == row.get("status"):
            continue
        record = {k: row[k] for k in (*BODY_KEYS, *ENVELOPE_KEYS) if k in row}
        record["failures"] = failures
        record["status"] = status
        record["record_version"] = RECORD_VERSION
        changed.append(record)
    if changed:
        writer = store.writer(str(run_group or "reclassified"), shard)
        writer.write_all(changed)
    return {"examined": len(rows), "rewritten": len(changed),
            "run_group": run_group, "source": source}


#: Classes :func:`pingala_rnd.lab.failures.from_metrics` produces, and only those, are recomputed.
_METRIC_CLASSES: frozenset[str] = frozenset(
    {"spacing", "streets", "heights", "geometry", "compliance", "honesty"}
)


def _where(where: Mapping[str, Any]) -> tuple[str, tuple[Any, ...]]:
    parts, args = [], []
    for key, value in sorted(where.items()):
        if value is None:
            continue
        if key not in _SQL_FIELDS:
            raise ValueError(f"not an indexed column: {key}")
        if isinstance(value, list | tuple | set):
            values = sorted(value)
            parts.append(f"{key} IN ({','.join('?' for _ in values)})")
            args.extend(values)
        else:
            parts.append(f"{key} = ?")
            args.append(value)
    return (" WHERE " + " AND ".join(parts) if parts else "", tuple(args))


__all__ = [
    "BODY_KEYS",
    "COLUMNS",
    "COLUMN_NAMES",
    "GEOMETRY_METRICS",
    "PARAM_POINTERS",
    "POSTGRES_DDL",
    "RECORD_VERSION",
    "SOURCES",
    "SQLITE_DDL",
    "STATUSES",
    "ExperimentStore",
    "RecordWriter",
    "arrow_schema",
    "brief_hash",
    "columns_digest",
    "experiment_id",
    "flatten",
    "make_record",
    "param_column",
    "primary_failure",
    "read_jsonl",
    "reclassify",
    "sha",
    "table",
    "validate",
]
