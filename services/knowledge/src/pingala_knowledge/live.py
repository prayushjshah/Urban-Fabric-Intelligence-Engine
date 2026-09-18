"""The live precedent library behind the real M4 service (``pingala_knowledge.app``).

``LiveLibrary`` holds an in-memory index of the seed library merged with the analysed library in
``LIBRARY_DIR`` (``load_seed(..., analysed_dir=...)``: analysed samples replace same-key seeds), and
rebuilds it when ``<library_dir>/index.json`` changes (modification time and size), so a
``pingala library build`` shows up on the next request without a restart. A half-written index
never takes the service down: the previous snapshot keeps serving and the next request retries.

Besides search it answers, per sample:

- ``place``: where it is and what it is for the "Explore cities" map (``PLACE_FIELDS``), with its
  data status reduced to the two states people see: ``validated`` (Data Hub, merged by professional
  validators) or ``provisional`` (everything else: Data Hub previews, unreviewed OSM tiles and
  seed descriptions). ``measured`` is false for seed samples, whose vectors are placeholders.
- ``detail``: the UPS ``PrecedentMatch`` with its full metrics, the place, and a small plan preview.
- ``fingerprint``: a UPS ``FabricFingerprint`` from the measured metrics (analysed samples only).
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any, Final

from pingala_schema import validate
from pingala_schema.invariants import check_precedent_headline

from pingala_knowledge.analysed import (
    ANALYSED_PROVENANCE,
    PROVISIONAL_LABEL,
    default_library_dir,
    read_index,
)
from pingala_knowledge.headline import build_headline
from pingala_knowledge.preview import read_preview
from pingala_knowledge.search import precedent_match
from pingala_knowledge.seed import load_seed
from pingala_knowledge.store import Filters, InMemoryStore, SampleRecord

log = logging.getLogger(__name__)

DATA_STATUSES: Final = ("validated", "provisional")
FINGERPRINT_GROUPS: Final = frozenset(
    {"form", "environment", "spatial", "access", "socioeconomic", "perception"}
)
PLACE_FIELDS: Final = (
    "sample_id",
    "key",
    "name",
    "display_name",
    "city",
    "country",
    "region",
    "climate_zone",
    "style_tags",
    "era_tags",
    "data_status",
    "measured",
    "center",
    "bbox_wgs84",
)


def data_status_of(record: SampleRecord) -> str:
    """``validated`` only for data merged by professional validators; everything else is
    ``provisional`` (designers are always told, owner rule)."""
    return "validated" if record.metadata.get("data_status") == "verified" else "provisional"


def _bbox(value: Any) -> list[float] | None:
    if isinstance(value, list | tuple) and len(value) == 4:
        try:
            box = [round(float(v), 6) for v in value]
        except (TypeError, ValueError):
            return None
        if -180 <= box[0] <= box[2] <= 180 and -90 <= box[1] <= box[3] <= 90:
            return box
    return None


def _center(bbox: list[float] | None, centroid: Any) -> list[float] | None:
    if bbox is not None:
        return [round((bbox[0] + bbox[2]) / 2, 6), round((bbox[1] + bbox[3]) / 2, 6)]
    if isinstance(centroid, list | tuple) and len(centroid) == 2:
        lon, lat = float(centroid[0]), float(centroid[1])
        if -180 <= lon <= 180 and -90 <= lat <= 90:
            return [round(lon, 6), round(lat, 6)]
    return None


def place_of(record: SampleRecord, index_meta: dict[str, Any] | None) -> dict[str, Any]:
    bbox = _bbox((index_meta or {}).get("bbox_wgs84"))
    display = record.name.removesuffix(PROVISIONAL_LABEL)
    return {
        "sample_id": record.id,
        "key": record.key,
        "name": record.name,
        "display_name": display,
        "city": record.city,
        "country": record.country,
        "region": record.region,
        "climate_zone": record.climate_zone,
        "style_tags": list(record.style_tags),
        "era_tags": list(record.era_tags),
        "data_status": data_status_of(record),
        "measured": record.vectors_provenance == ANALYSED_PROVENANCE,
        "center": _center(bbox, record.metadata.get("approx_centroid_wgs84")),
        "bbox_wgs84": bbox,
    }


@dataclass(frozen=True)
class Snapshot:
    """One consistent view of the library (swapped whole on reload)."""

    store: InMemoryStore
    places: dict[str, dict[str, Any]]
    sample_dirs: dict[str, Path] = field(default_factory=dict)
    version: str = "empty"

    def place(self, sample_id: str) -> dict[str, Any] | None:
        return self.places.get(sample_id)


def build_snapshot(
    library_dir: Path, seed_path: Path | None = None, *, version: str = "0"
) -> Snapshot:
    store = InMemoryStore()
    load_seed(store, seed_path, analysed_dir=library_dir)
    index = read_index(library_dir)["samples"] if library_dir.is_dir() else {}
    by_id = {str(meta.get("sample_id")): meta for meta in index.values() if meta.get("sample_id")}
    places: dict[str, dict[str, Any]] = {}
    dirs: dict[str, Path] = {}
    for sid in store.list_ids(Filters()):
        record = store.get(sid)
        if record is None:
            continue
        meta = by_id.get(sid)
        places[sid] = place_of(record, meta)
        if meta and meta.get("dir"):
            dirs[sid] = library_dir / str(meta["dir"])
    return Snapshot(store=store, places=places, sample_dirs=dirs, version=version)


@lru_cache(maxsize=32)
def _cached_preview(path: str, mtime_ns: int, size: int) -> dict[str, Any] | None:
    return read_preview(Path(path))


def sample_preview(sample_dir: Path | None) -> dict[str, Any] | None:
    """Plan preview from the sample's ``layers.json`` (cached per file version)."""
    if sample_dir is None:
        return None
    layers = sample_dir / "layers.json"
    try:
        stat = layers.stat()
    except OSError:
        return None
    return _cached_preview(str(layers), stat.st_mtime_ns, stat.st_size)


class LiveLibrary:
    """The library index, rebuilt when ``index.json`` changes (see the module docstring)."""

    def __init__(self, library_dir: Path | None = None, seed_path: Path | None = None) -> None:
        self.library_dir = Path(library_dir) if library_dir is not None else default_library_dir()
        self.seed_path = seed_path
        self._lock = threading.Lock()
        self._stamp: tuple[int, int] | None = None
        self._snapshot: Snapshot | None = None
        self.reloads = 0

    def _index_stamp(self) -> tuple[int, int] | None:
        try:
            stat = (self.library_dir / "index.json").stat()
        except OSError:
            return None
        return stat.st_mtime_ns, stat.st_size

    def current(self) -> Snapshot:
        stamp = self._index_stamp()
        snapshot = self._snapshot
        if snapshot is not None and stamp == self._stamp:
            return snapshot
        with self._lock:
            if self._snapshot is not None and stamp == self._stamp:
                return self._snapshot
            version = f"{stamp[0]}-{stamp[1]}" if stamp else "seed-only"
            try:
                fresh = build_snapshot(self.library_dir, self.seed_path, version=version)
            except (OSError, ValueError, KeyError) as exc:
                if self._snapshot is None:
                    raise
                # e.g. index.json caught mid-write: keep serving, retry on the next request.
                log.warning("precedent library reload failed, keeping the previous index: %s", exc)
                return self._snapshot
            self._snapshot = fresh
            self._stamp = stamp
            self.reloads += 1
            return self._snapshot

    # -- per-sample answers --------------------------------------------------------------------

    def detail(self, sample_id: str) -> dict[str, Any] | None:
        snap = self.current()
        record = snap.store.get(sample_id)
        place = snap.place(sample_id)
        if record is None or place is None:
            return None
        # A lookup is the sample itself: similarity 1, no query components.
        match = precedent_match(record, 1.0, {}, include_metrics=True)
        validate("PrecedentMatch", match)
        check_precedent_headline(match)
        return {
            "match": match,
            "place": place,
            "preview": sample_preview(snap.sample_dirs.get(sample_id)),
        }

    def fingerprint(self, sample_id: str) -> dict[str, Any] | None:
        """UPS ``FabricFingerprint`` of an analysed sample; ``None`` for unknown or unmeasured
        ones: seed placeholders have no metrics, and a fingerprint needs 4-6 headline values."""
        snap = self.current()
        record = snap.store.get(sample_id)
        vectors = snap.store.get_vectors(sample_id)
        if record is None or vectors is None:
            return None
        if record.vectors_provenance != ANALYSED_PROVENANCE:
            return None
        metrics = [dict(m) for m in record.metadata.get("metrics", [])]
        headline = _fingerprint_headline(record.metadata.get("headline_metrics") or [], metrics)
        if len(headline) < 4:
            return None
        groups: dict[str, list[dict[str, Any]]] = {}
        for m in metrics:
            group = str(m.get("analysis_id", "")).split(".", 1)[0]
            groups.setdefault(group if group in FINGERPRINT_GROUPS else "form", []).append(m)
        fingerprint = {
            "subject_id": record.id,
            "name": record.name,
            "headline_metrics": headline,
            "groups": groups or {"form": []},
            "form": dict(vectors.form),
            "feel": dict(vectors.feel),
        }
        validate("FabricFingerprint", fingerprint)
        return fingerprint


HEADLINE_KEYS: Final = ("analysis_id", "label", "value", "unit", "estimated")


def _fingerprint_headline(
    stored: list[dict[str, Any]], metrics: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """4-6 headline values: the entry's report headline, else the search headline's picks."""
    chosen = [
        {k: item[k] for k in HEADLINE_KEYS}
        for item in stored
        if all(k in item for k in HEADLINE_KEYS)
    ]
    if len(chosen) < 4:
        chosen = [
            {k: item[k] for k in HEADLINE_KEYS} for item in build_headline(metrics)["metrics"]
        ]
    return chosen[:6]


def load_places_json(library: LiveLibrary) -> dict[str, Any]:
    """``GET /samples`` body: every sample with a place, ordered by key."""
    snap = library.current()
    return {"version": snap.version, "samples": list(snap.places.values())}
