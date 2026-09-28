"""What one measured place's blocks actually are: its typology mix, block size and block shape.

The typology dataset (``pingala_typology``, ``blocks.parquet``) labels every block of every
analysed area — 4,805 blocks across 141 areas, 105 of which are library places — with its typology,
a confidence, its area, elongation, coverage and heights. Until now the intent used only the
*aggregate* profiles (``typ:<typology>:region:<region>``) and threw the per-place labels away, so
"like the Eixample" could not reach the Eixample's own blocks: the design took a global block size
and let the kernel pick a typology from climate and coverage alone. It picked towers on a podium for
Cerdà's grid.

This module reads the labels per place and keeps, for each:

- **typology mix** — the share of built block *area* each typology holds, each block counted by its
  labelling confidence. ``open_or_undeveloped`` and ``mixed`` blocks are not a building type and are
  left out of the mix (their share is kept separately, as it says how much of the place is not
  built);
- **dominant typology** — the largest share, with that share, so a caller can require a clear lead;
- **block area** — q25 / median / q75 of the built blocks, the place's own grain;
- **block elongation, coverage and heights** — medians, for the same blocks.

The index is keyed by Data Hub ``area_id`` (which the library index records for every place) and by
``area_key``, built once and cached as ``<typology root>/place_form.json``; it is rebuilt when the
dataset's manifest changes. Everything is measured: a place with too few labelled blocks
(:data:`MIN_BLOCKS`) has no entry, and callers then say so rather than inventing a mix.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

FORMAT: Final = "pingala-place-form/0.1"
CACHE: Final = "place_form.json"
#: labelled blocks a place needs before its mix is used
MIN_BLOCKS: Final = 6
#: labels that are not a building type
NOT_A_TYPE: Final = frozenset({"open_or_undeveloped", "mixed", "", "none"})


def _median(values: Sequence[float]) -> float | None:
    vals = sorted(v for v in values if v is not None)
    if not vals:
        return None
    mid = len(vals) // 2
    return vals[mid] if len(vals) % 2 else (vals[mid - 1] + vals[mid]) / 2.0


def _quantile(values: Sequence[float], q: float) -> float | None:
    vals = sorted(v for v in values if v is not None)
    if not vals:
        return None
    return vals[int(q * (len(vals) - 1))]


@dataclass(frozen=True)
class PlaceForm:
    """One place's measured block form."""

    area_id: str
    area_key: str
    name: str
    #: typology -> share of built block area (sums to 1 over built blocks)
    typology_mix: Mapping[str, float]
    #: built blocks the mix rests on
    n_blocks: int
    #: share of all blocks that carry no building type (open or undeveloped)
    open_block_share: float
    block_area_q25: float | None
    block_area_m2: float | None
    block_area_q75: float | None
    elongation: float | None
    coverage: float | None
    height_median_m: float | None
    height_max_m: float | None
    #: share of the blocks' buildings whose height was measured rather than modelled
    height_measured_share: float | None

    @property
    def dominant(self) -> tuple[str, float] | None:
        """``(typology, share)`` of the largest share, or None when there is no mix."""
        if not self.typology_mix:
            return None
        return max(self.typology_mix.items(), key=lambda kv: (kv[1], kv[0]))

    def json(self) -> dict[str, Any]:
        return {
            "area_id": self.area_id,
            "area_key": self.area_key,
            "name": self.name,
            "typology_mix": {k: round(v, 4) for k, v in self.typology_mix.items()},
            "n_blocks": self.n_blocks,
            "open_block_share": round(self.open_block_share, 4),
            "block_area_q25": self.block_area_q25,
            "block_area_m2": self.block_area_m2,
            "block_area_q75": self.block_area_q75,
            "elongation": self.elongation,
            "coverage": self.coverage,
            "height_median_m": self.height_median_m,
            "height_max_m": self.height_max_m,
            "height_measured_share": self.height_measured_share,
        }


def _from_json(raw: Mapping[str, Any]) -> PlaceForm:
    return PlaceForm(
        area_id=str(raw.get("area_id") or ""),
        area_key=str(raw.get("area_key") or ""),
        name=str(raw.get("name") or ""),
        typology_mix={str(k): float(v) for k, v in (raw.get("typology_mix") or {}).items()},
        n_blocks=int(raw.get("n_blocks") or 0),
        open_block_share=float(raw.get("open_block_share") or 0.0),
        block_area_q25=raw.get("block_area_q25"),
        block_area_m2=raw.get("block_area_m2"),
        block_area_q75=raw.get("block_area_q75"),
        elongation=raw.get("elongation"),
        coverage=raw.get("coverage"),
        height_median_m=raw.get("height_median_m"),
        height_max_m=raw.get("height_max_m"),
        height_measured_share=raw.get("height_measured_share"),
    )


def _num(value: Any) -> float | None:
    if isinstance(value, int | float) and value == value:  # not NaN
        return float(value)
    return None


def build(rows: Sequence[Mapping[str, Any]]) -> dict[str, PlaceForm]:
    """The index from the typology dataset's block rows, keyed by ``area_id``."""
    by_area: dict[str, list[Mapping[str, Any]]] = {}
    for r in rows:
        key = str(r.get("area_id") or r.get("area_key") or "")
        if key:
            by_area.setdefault(key, []).append(r)
    out: dict[str, PlaceForm] = {}
    for area, blocks in sorted(by_area.items()):
        # a sliver is a clipped edge of the tile, not a block of the place: it would drag the
        # grain down (the Eixample's blocks look like 1,200 m2 at the quartile with slivers in)
        built = [
            b
            for b in blocks
            if str(b.get("typology") or "") not in NOT_A_TYPE and not b.get("sliver")
        ]
        if len(built) < MIN_BLOCKS:
            continue
        weight: dict[str, float] = {}
        for b in built:
            conf = _num(b.get("typology_confidence"))
            area_m2 = _num(b.get("area_m2")) or 0.0
            w = area_m2 * (conf if conf is not None else 1.0)
            if w > 0:
                key = str(b["typology"])
                weight[key] = weight.get(key, 0.0) + w
        total = sum(weight.values())
        if total <= 0:
            continue
        areas = [a for b in built if (a := _num(b.get("area_m2"))) is not None]
        out[area] = PlaceForm(
            area_id=str(built[0].get("area_id") or ""),
            area_key=str(built[0].get("area_key") or ""),
            name=str(built[0].get("area_name") or ""),
            typology_mix=dict(
                sorted(((k, v / total) for k, v in weight.items()), key=lambda kv: (-kv[1], kv[0]))
            ),
            n_blocks=len(built),
            open_block_share=round(1.0 - len(built) / len(blocks), 4),
            block_area_q25=_quantile(areas, 0.25),
            block_area_m2=_median(areas),
            block_area_q75=_quantile(areas, 0.75),
            elongation=_median([v for b in built if (v := _num(b.get("elongation"))) is not None]),
            coverage=_median([v for b in built if (v := _num(b.get("coverage"))) is not None]),
            height_median_m=_median(
                [v for b in built if (v := _num(b.get("height_median_m"))) is not None]
            ),
            height_max_m=_median(
                [v for b in built if (v := _num(b.get("height_max_m"))) is not None]
            ),
            height_measured_share=_median(
                [v for b in built if (v := _num(b.get("height_measured_share"))) is not None]
            ),
        )
    return out


@dataclass(frozen=True)
class PlaceForms:
    by_area_id: Mapping[str, PlaceForm]
    by_area_key: Mapping[str, PlaceForm]
    dataset: str = ""

    def of(self, area_id: str | None, area_key: str | None = None) -> PlaceForm | None:
        if area_id and area_id in self.by_area_id:
            return self.by_area_id[area_id]
        if area_key and area_key in self.by_area_key:
            return self.by_area_key[area_key]
        return None

    def for_record(self, record: Any) -> PlaceForm | None:
        """The measured block form of a library place (a ``SampleRecord``). The analysed entry
        records the Data Hub ``area_id`` under ``metadata["datahub"]``; the entry key is the
        fallback (the typology dataset's ``area_key`` is that key plus a short suffix)."""
        meta = getattr(record, "metadata", None) or {}
        datahub = meta.get("datahub")
        area_id = meta.get("area_id")
        if not area_id and isinstance(datahub, Mapping):
            area_id = datahub.get("area_id")
        key = str(getattr(record, "key", "") or "")
        found = self.of(area_id, key)
        if found is not None:
            return found
        # the dataset keys places as "<library key without the dh- prefix>-<suffix>"
        stem = key.removeprefix("dh-")
        if stem:
            for area_key, form in self.by_area_key.items():
                if area_key.rsplit("-", 1)[0] == stem:
                    return form
        return None


EMPTY: Final = PlaceForms({}, {})


def _fingerprint(root: Path) -> str:
    manifest = root / "manifest.json"
    if not manifest.is_file():
        return "none"
    try:
        raw = json.loads(manifest.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return "none"
    return str(raw.get("fingerprint") or raw.get("built_at") or raw.get("blocks") or "none")


def load(root: Path | None = None, *, build_missing: bool = True) -> PlaceForms:
    """The cached per-place block form; built from ``blocks.parquet`` when missing or stale.
    :data:`EMPTY` when the typology dataset is not there (callers then say "no data")."""
    if root is None:
        try:
            from pingala_typology.store import default_root
        except ImportError:  # pragma: no cover
            return EMPTY
        root = default_root()
    stamp = _fingerprint(root)
    path = root / CACHE
    cached: dict[str, Any] | None = None
    if path.is_file():
        try:
            cached = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            cached = None
    stale = (
        cached is None
        or cached.get("format") != FORMAT
        or cached.get("dataset_fingerprint") != stamp
    )
    if stale and build_missing:
        blocks = root / "blocks.parquet"
        if not blocks.is_file():
            return EMPTY
        try:
            from pingala_typology.store import read_parquet

            rows = read_parquet(blocks)
        except (ImportError, OSError, ValueError):  # pragma: no cover
            return EMPTY
        index = build(rows)
        cached = {
            "format": FORMAT,
            "dataset_fingerprint": stamp,
            "source": "typology dataset (per-block typology labels, measured)",
            "places": {k: v.json() for k, v in index.items()},
        }
        try:
            tmp = path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(cached, separators=(",", ":")), encoding="utf-8")
            tmp.replace(path)
        except OSError:
            pass  # read-only dataset: use it without caching
    if cached is None:
        return EMPTY
    places = {k: _from_json(v) for k, v in (cached.get("places") or {}).items()}
    return PlaceForms(
        places,
        {p.area_key: p for p in places.values() if p.area_key},
        str(cached.get("source") or ""),
    )


def pooled_mix(forms: Sequence[tuple[PlaceForm, float]]) -> dict[str, float]:
    """The typology mix of several places, each weighted (its evidence weight). Empty when none."""
    total: dict[str, float] = {}
    for form, weight in forms:
        if weight <= 0:
            continue
        for typ, share in form.typology_mix.items():
            total[typ] = total.get(typ, 0.0) + share * weight
    whole = sum(total.values())
    if whole <= 0:
        return {}
    return dict(sorted(((k, v / whole) for k, v in total.items()), key=lambda kv: (-kv[1], kv[0])))


__all__ = [
    "CACHE",
    "EMPTY",
    "FORMAT",
    "MIN_BLOCKS",
    "NOT_A_TYPE",
    "PlaceForm",
    "PlaceForms",
    "build",
    "load",
    "pooled_mix",
]
