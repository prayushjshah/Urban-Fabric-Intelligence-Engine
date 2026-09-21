"""On-disk layout of the typology dataset (``<data_root>/typology`` unless configured).

::

    typology/
      areas/<area_key>/blocks.parquet   per Data Hub area (incremental unit)
      areas/<area_key>/plots.parquet
      areas/<area_key>/buildings.parquet  footprints with height, plot and block ids
      areas/<area_key>/meta.json        area id, data fingerprint, extraction version, counts
      opengen/<city>.parquet            coarse OpenGen block stats per city
      blocks.parquet  plots.parquet     all areas (rebuilt from the per-area files)
      opengen_blocks.parquet            all OpenGen cities
      cept_casestudies.parquet          the valid CEPT records used
      profiles.jsonl                    typology profiles (one JSON per line, with card)
      clusters.json                     optional k-means sub-types (reported, never labels)
      manifest.json                     versions, counts, sources, timings

Columns get fixed Arrow types by name (so every area file has the same schema and all-null
columns stay typed). Files are written atomically (temp file + replace).
"""

from __future__ import annotations

import json
import os
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

STRING_COLS = {
    "block_id",
    "plot_id",
    "area_key",
    "area_id",
    "area_name",
    "city",
    "country",
    "region",
    "climate_zone",
    "climate_group",
    "data_status",
    "source",
    "extraction_version",
    "crs",
    "precision",
    "plot_origin",
    "setbacks_basis",
    "lot_id",
    "lot_source",
    "typology",
    "typology_secondary",
    "typology_scores",
    "typology_reasons",
    "block_typology",
    "grain",
    "raster_sha256_16",
    "name",
    "typology_local",
    "use",
    "source_url",
    "source_title",
    "retrieved",
    "notes",
    "licence_ref",
    "id",
    "building_id",
    "ref",
    "height_source",
}
STRING_COLS |= {"cept_typology", "subtype", "era_text", "record_json"}
BOOL_COLS = {
    "treated_as_validated",
    "edge",
    "sliver",
    "plots_inferred",
    "podium_tower",
    "block_edge",
    "landlocked",
    "corner",
    "courtyard",
    "height_estimated",
    "through",
}
INT_COLS = {
    "building_count",
    "street_sides",
    "sides_walled",
    "courtyard_count",
    "plot_count",
    "attached_sides",
    "year_built",
    "cluster",
    "party_walls",
}
LIST_STR_COLS = {"era", "licence_refs"}
BINARY_COLS = {"geometry_wkb"}


def column_type(name: str, sample: Any = None) -> pa.DataType:
    if name in STRING_COLS:
        return pa.string()
    if name in BOOL_COLS:
        return pa.bool_()
    if name in INT_COLS:
        return pa.int64()
    if name in LIST_STR_COLS:
        return pa.list_(pa.string())
    if name in BINARY_COLS:
        return pa.binary()
    if isinstance(sample, list):
        return pa.list_(pa.float64())
    return pa.float64()


def to_table(rows: Sequence[Mapping[str, Any]], columns: Sequence[str] | None = None) -> pa.Table:
    cols = list(columns) if columns else list(dict.fromkeys(k for r in rows for k in r))
    fields = []
    for c in cols:
        sample = next((r.get(c) for r in rows if r.get(c) is not None), None)
        fields.append(pa.field(c, column_type(c, sample)))
    schema = pa.schema(fields)
    data = {c: [r.get(c) for r in rows] for c in cols}
    return pa.Table.from_pydict(data, schema=schema)


def write_parquet(
    path: Path, rows: Sequence[Mapping[str, Any]], columns: Sequence[str] | None = None
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    pq.write_table(to_table(rows, columns), tmp, compression="zstd")
    os.replace(tmp, path)


def read_parquet(path: Path, columns: Sequence[str] | None = None) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    rows: list[dict[str, Any]] = pq.read_table(path, columns=columns).to_pylist()
    return rows


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(
        json.dumps(data, indent=1, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    os.replace(tmp, path)


def write_jsonl(path: Path, rows: Iterable[Mapping[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    text = "".join(json.dumps(r, sort_keys=True, ensure_ascii=False) + "\n" for r in rows)
    tmp.write_text(text, encoding="utf-8", newline="\n")
    os.replace(tmp, path)


def read_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    loaded: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return loaded


def default_root() -> Path:
    """``PINGALA_TYPOLOGY_DIR``, else ``<data_root>/typology``, else ``data/typology``."""
    env = os.environ.get("PINGALA_TYPOLOGY_DIR")
    if env:
        return Path(env)
    try:
        from pingala_common.config import get_settings

        settings = get_settings()
        configured = getattr(settings, "pingala_typology_dir", None)
        if configured:
            return Path(configured)
        return Path(settings.data_root) / "typology"
    except Exception:  # settings unavailable (bare package use)
        return Path("data/typology")


class Store:
    def __init__(self, root: Path) -> None:
        self.root = Path(root)

    def area_dir(self, key: str) -> Path:
        return self.root / "areas" / key

    def area_meta(self, key: str) -> dict[str, Any]:
        return read_json(self.area_dir(key) / "meta.json")

    def area_keys(self) -> list[str]:
        base = self.root / "areas"
        if not base.is_dir():
            return []
        return sorted(p.name for p in base.iterdir() if (p / "meta.json").exists())

    def write_area(
        self,
        key: str,
        blocks: Sequence[Mapping[str, Any]],
        plots: Sequence[Mapping[str, Any]],
        meta: Mapping[str, Any],
        buildings: Sequence[Mapping[str, Any]] = (),
    ) -> None:
        d = self.area_dir(key)
        write_parquet(d / "blocks.parquet", blocks)
        write_parquet(d / "plots.parquet", plots)
        write_parquet(d / "buildings.parquet", buildings)
        write_json(d / "meta.json", dict(meta))

    def remove_area(self, key: str) -> None:
        d = self.area_dir(key)
        for name in ("blocks.parquet", "plots.parquet", "buildings.parquet", "meta.json"):
            (d / name).unlink(missing_ok=True)
        if d.is_dir() and not any(d.iterdir()):
            d.rmdir()

    def combine(self) -> tuple[int, int]:
        """Rebuild ``blocks`` / ``plots`` / ``buildings.parquet`` from the per-area files;
        returns the block and plot counts."""
        counts = []
        for name in ("blocks", "plots", "buildings"):
            tables = [
                pq.read_table(self.area_dir(k) / f"{name}.parquet")
                for k in self.area_keys()
                if (self.area_dir(k) / f"{name}.parquet").exists()
            ]
            tables = [t for t in tables if t.num_rows]
            path = self.root / f"{name}.parquet"
            if tables:
                table = pa.concat_tables(tables, promote_options="default")
                tmp = path.with_suffix(".parquet.tmp")
                pq.write_table(table, tmp, compression="zstd")
                os.replace(tmp, path)
                counts.append(table.num_rows)
            else:
                path.unlink(missing_ok=True)
                counts.append(0)
        return counts[0], counts[1]
