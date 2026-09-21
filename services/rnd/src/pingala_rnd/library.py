"""The R&D precedent library: built from the Data Hub copy, searched by the intent builder.

In the R&D working mode (``PINGALA_RND_TREAT_PROVISIONAL_AS_VALIDATED=true``) the library is built
with ``include_provisional=True`` (the Data Hub's own ``sync_library``), so every collected area
is a precedent. Samples keep their true ``data_status`` and the "(provisional data)" label the
knowledge index adds: nothing in the Data Hub's review records changes.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np

from pingala_rnd.judge import RealismReference, RealSample


def build_library(
    database_url: str,
    library_dir: Path,
    storage_root: Path,
    *,
    treat_provisional_as_validated: bool,
    progress: Callable[[Any], None] | None = None,
) -> list[Any]:
    from pingala_datahub.db import Database
    from pingala_datahub.precedents import sync_library

    db = Database(database_url)
    try:
        with db.session() as session:
            return sync_library(
                session,
                library_dir=library_dir,
                storage_root=storage_root,
                include_provisional=treat_provisional_as_validated,
                progress=progress,
            )
    finally:
        db.engine.dispose()


def open_store(library_dir: Path) -> Any:
    """The knowledge index over the seed library plus the R&D library (as the product loads it)."""
    from pingala_knowledge.live import LiveLibrary

    return LiveLibrary(library_dir).current().store


def realism_reference(library_dir: Path) -> RealismReference:
    """Real samples (12 scalar form features) with city and archetype, for the realism criterion,
    and (judge v2) every place's measured form metrics for fidelity and typicality."""
    from pingala_generator.scoring.reference import places_from_library
    from pingala_intent.builder import archetype_for

    samples: list[RealSample] = []
    for sample_dir in sorted((library_dir / "samples").iterdir()):
        fv_path, meta_path = sample_dir / "form_vector.json", sample_dir / "sample.json"
        if not fv_path.is_file() or not meta_path.is_file():
            continue
        fv = json.loads(fv_path.read_text(encoding="utf-8"))
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        tags = list(meta.get("style_tags") or [])
        kpath = sample_dir / "knowledge.json"
        if kpath.is_file():
            k = json.loads(kpath.read_text(encoding="utf-8"))
            tags = list(dict.fromkeys([*tags, *((k.get("record") or k).get("style_tags") or [])]))
        samples.append(
            RealSample(
                key=sample_dir.name,
                city=str(meta.get("city") or ""),
                archetype=archetype_for(tags),
                vector=np.asarray(fv["features"][:12], dtype=np.float64),
            )
        )
    ref = RealismReference.build(samples)
    if (library_dir / "index.json").is_file():  # judge v2: measured form metrics per place
        ref.places = places_from_library(library_dir)
    return ref


__all__ = ["build_library", "open_store", "realism_reference"]
