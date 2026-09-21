"""Build and incrementally update the unified typology dataset.

Units of work:

- one Data Hub area -> ``areas/<key>/{blocks,plots}.parquet`` (skipped when the area's data
  fingerprint and the extraction version are unchanged, unless ``force``);
- one OpenGen city -> ``opengen/<city>.parquet`` (skipped when the raster hash and extraction
  version are unchanged);
- CEPT records, clusters, profiles and the manifest are recomputed from the stored rows every time
  (cheap).

Policy (owner rule, same as the precedent library): validated areas always; provisional areas only
with ``include_provisional`` (CLI ``--include-provisional``, or the R&D working mode
``PINGALA_RND_TREAT_PROVISIONAL_AS_VALIDATED``). Records keep their true ``data_status`` and say
``treated_as_validated``. Areas that are no longer usable (not ready, or provisional without the
flag) are removed from the dataset when an update touches them.
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pingala_typology import cept as cept_mod
from pingala_typology import cluster, profiles
from pingala_typology.extract import EXTRACTION_VERSION, extract_area
from pingala_typology.store import (
    Store,
    read_json,
    read_parquet,
    write_json,
    write_jsonl,
    write_parquet,
)

log = logging.getLogger(__name__)
GEOMETRY = "geometry_wkb"
DEFAULT_OPENGEN_ROOT = Path("D:/pingala-data/external/urban-opengen")


@dataclass
class AreaOutcome:
    area_id: str
    key: str
    name: str
    action: str  # built | unchanged | skipped | removed | failed
    data_status: str | None = None
    blocks: int = 0
    plots: int = 0
    seconds: float = 0.0
    message: str = ""


@dataclass
class BuildReport:
    areas: list[AreaOutcome] = field(default_factory=list)
    opengen: dict[str, str] = field(default_factory=dict)
    cept_records: int = 0
    cept_problems: list[str] = field(default_factory=list)
    blocks: int = 0
    plots: int = 0
    opengen_blocks: int = 0
    profiles: int = 0
    seconds: dict[str, float] = field(default_factory=dict)

    def counts(self) -> dict[str, int]:
        return dict(Counter(a.action for a in self.areas))


Progress = Callable[[AreaOutcome], None]


def build_areas(
    session: Any,
    store: Store,
    *,
    storage_root: Path,
    area_ids: Sequence[str] | None = None,
    include_provisional: bool = False,
    force: bool = False,
    progress: Progress | None = None,
) -> list[AreaOutcome]:
    """Extract (or refresh) the selected Data Hub areas into ``store`` (reads ``session`` only)."""
    from pingala_datahub.precedents import area_state

    from pingala_typology.datahub import area_input, area_key, data_status, list_areas, usable

    outcomes = []
    for area in list_areas(session, list(area_ids) if area_ids else None):
        key = area_key(area)
        t0 = time.perf_counter()
        state = area_state(session, area).status
        out = AreaOutcome(area.id, key, area.name, "skipped", data_status(state))
        try:
            if not usable(state, include_provisional):
                if store.area_meta(key):
                    store.remove_area(key)
                    out.action, out.message = "removed", f"area is {state}"
                else:
                    out.message = f"area is {state}"
            else:
                inp = area_input(session, area, storage_root, key=key)
                meta = store.area_meta(key)
                if (
                    not force
                    and meta.get("fingerprint") == inp.data_state
                    and meta.get("extraction_version") == EXTRACTION_VERSION
                    and meta.get("treated_as_validated") == inp.treated_as_validated
                ):
                    out.action = "unchanged"
                    out.blocks, out.plots = meta.get("blocks", 0), meta.get("plots", 0)
                else:
                    ex = extract_area(inp)
                    out.action = "built"
                    out.blocks, out.plots = len(ex.blocks), len(ex.plots)
                    store.write_area(
                        key,
                        ex.blocks,
                        ex.plots,
                        buildings=ex.buildings,
                        meta={
                            "area_id": area.id,
                            "area_key": key,
                            "name": area.name,
                            "city": inp.city,
                            "fingerprint": inp.data_state,
                            "extraction_version": EXTRACTION_VERSION,
                            "data_status": inp.data_status,
                            "treated_as_validated": inp.treated_as_validated,
                            "climate_zone": inp.climate_zone,
                            "climate_source": inp.climate_source,
                            "licence_refs": list(inp.licence_refs),
                            "blocks": out.blocks,
                            "plots": out.plots,
                            "official_lots": len(inp.lots),
                            "built_at": datetime.now(UTC).isoformat(timespec="seconds"),
                        },
                    )
        except Exception as exc:  # one bad area never stops the rest
            log.exception("typology extraction failed for %s", area.name)
            out.action, out.message = "failed", f"{type(exc).__name__}: {exc}"
        out.seconds = round(time.perf_counter() - t0, 3)
        outcomes.append(out)
        if progress:
            progress(out)
    return outcomes


def build_opengen(store: Store, root: Path, *, force: bool = False) -> dict[str, str]:
    from pingala_typology import opengen

    actions: dict[str, str] = {}
    for city_dir in opengen.opengen_cities(root):
        city = city_dir.name
        path = store.root / "opengen" / f"{city}.parquet"
        meta_path = store.root / "opengen" / f"{city}.json"
        sha = hashlib.sha256((city_dir / f"{city}_raster.png").read_bytes()).hexdigest()
        meta = read_json(meta_path)
        if (
            not force
            and path.exists()
            and meta.get("raster_sha256") == sha
            and meta.get("extraction_version") == EXTRACTION_VERSION
        ):
            actions[city] = "unchanged"
            continue
        try:
            rows = opengen.city_blocks(city_dir)
        except Exception as exc:
            log.exception("OpenGen city %s failed", city)
            actions[city] = f"failed: {type(exc).__name__}"
            continue
        write_parquet(path, rows)
        write_json(
            meta_path,
            {
                "city": city,
                "raster_sha256": sha,
                "blocks": len(rows),
                "extraction_version": EXTRACTION_VERSION,
                "source": opengen.SOURCE_ID,
                "precision": "coarse",
            },
        )
        actions[city] = "built"
    return actions


def _combine_opengen(store: Store) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    base = store.root / "opengen"
    if base.is_dir():
        for p in sorted(base.glob("*.parquet")):
            rows.extend(read_parquet(p))
    if rows:
        write_parquet(store.root / "opengen_blocks.parquet", rows)
    return rows


def finalize(
    store: Store, report: BuildReport, *, cept_path: Path | None = None, clusters_k: int = 12
) -> None:
    """Combine the per-area files, attach clusters, write CEPT, profiles and the manifest."""
    t = time.perf_counter()
    report.blocks, report.plots = store.combine()
    blocks_path, plots_path = store.root / "blocks.parquet", store.root / "plots.parquet"
    import pyarrow.parquet as pq

    block_cols = [
        c
        for c in (pq.read_schema(blocks_path).names if blocks_path.exists() else [])
        if c != GEOMETRY
    ]
    plot_cols = [
        c
        for c in (pq.read_schema(plots_path).names if plots_path.exists() else [])
        if c != GEOMETRY
    ]
    blocks = read_parquet(blocks_path, block_cols)
    plots = read_parquet(plots_path, plot_cols)
    report.seconds["combine"] = round(time.perf_counter() - t, 2)

    t = time.perf_counter()
    assign, summaries = cluster.discover(blocks, clusters_k)
    if assign and blocks_path.exists():
        import pyarrow as pa

        table = pq.read_table(blocks_path)
        ids = table.column("block_id").to_pylist()
        col = pa.array([assign.get(i) for i in ids], pa.int64())
        table = table.set_column(table.schema.get_field_index("cluster"), "cluster", col)
        pq.write_table(table, blocks_path, compression="zstd")
        for b in blocks:
            b["cluster"] = assign.get(b["block_id"])
    write_json(
        store.root / "clusters.json",
        {
            "note": "k-means sub-types for discovery only; typology labels are rule-based",
            "k": clusters_k,
            "features": [name for name, _ in cluster.FEATURES],
            "clusters": summaries,
        },
    )
    report.seconds["clusters"] = round(time.perf_counter() - t, 2)

    og = _combine_opengen(store)
    report.opengen_blocks = len(og)
    cept_records, problems = cept_mod.load(cept_path)
    report.cept_records, report.cept_problems = len(cept_records), problems
    cept_file = store.root / "cept_casestudies.parquet"
    if cept_records:
        cols = [
            "id",
            "name",
            "city",
            "country",
            "region",
            "climate_zone",
            "climate_group",
            "typology",
            "cept_typology",
            "subtype",
            "era_text",
            "courtyard",
            "source_url",
            "notes",
            "data_status",
            "licence_refs",
            *cept_mod.RANGE_FIELDS,
            "record_json",
        ]
        flat = [
            {
                **{k: r.get(k) for k in cols if k != "record_json"},
                "era_text": r.get("era"),
                "record_json": json.dumps(r, sort_keys=True, ensure_ascii=False),
            }
            for r in cept_records
        ]
        write_parquet(cept_file, flat, cols)
    else:
        cept_file.unlink(missing_ok=True)

    t = time.perf_counter()
    profs = profiles.build_profiles(blocks, plots, og, cept_records)
    write_jsonl(store.root / "profiles.jsonl", profs)
    report.profiles = len(profs)
    report.seconds["profiles"] = round(time.perf_counter() - t, 2)

    vector = [b for b in blocks if b.get("precision") == "vector"]
    write_json(
        store.root / "manifest.json",
        {
            "dataset": "pingala-typology",
            "extraction_version": EXTRACTION_VERSION,
            "built_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "areas": len(store.area_keys()),
            "blocks": len(blocks),
            "plots": len(plots),
            "plots_by_origin": dict(sorted(Counter(p["plot_origin"] for p in plots).items())),
            "blocks_by_typology": dict(sorted(Counter(b["typology"] for b in vector).items())),
            "plots_by_typology": dict(sorted(Counter(p["typology"] for p in plots).items())),
            "data_status": dict(sorted(Counter(b["data_status"] for b in vector).items())),
            "treated_as_validated_blocks": sum(1 for b in vector if b.get("treated_as_validated")),
            "opengen_blocks": len(og),
            "opengen_by_typology": dict(sorted(Counter(o["typology"] for o in og).items())),
            "cept_records": len(cept_records),
            "cept_problems": problems[:50],
            "profiles": len(profs),
            "licence_refs": sorted(
                {r for b in [*vector, *og, *cept_records] for r in (b.get("licence_refs") or [])}
            ),
            "timings_s": report.seconds,
        },
    )


def build(
    root: Path,
    *,
    database: str | Path,
    storage_root: Path,
    area_ids: Sequence[str] | None = None,
    include_provisional: bool = False,
    force: bool = False,
    opengen_root: Path | None = None,
    cept_path: Path | None = None,
    progress: Progress | None = None,
) -> BuildReport:
    """Full or incremental build from a Data Hub database opened read-only."""
    from pingala_typology.datahub import ReadOnlyHub

    store = Store(root)
    report = BuildReport()
    t = time.perf_counter()
    hub = ReadOnlyHub(database)
    try:
        with hub.session() as session:
            report.areas = build_areas(
                session,
                store,
                storage_root=storage_root,
                area_ids=area_ids,
                include_provisional=include_provisional,
                force=force,
                progress=progress,
            )
    finally:
        hub.dispose()
    report.seconds["areas"] = round(time.perf_counter() - t, 2)
    if opengen_root is not None:
        t = time.perf_counter()
        report.opengen = build_opengen(store, opengen_root, force=force)
        report.seconds["opengen"] = round(time.perf_counter() - t, 2)
    finalize(store, report, cept_path=cept_path)
    return report
