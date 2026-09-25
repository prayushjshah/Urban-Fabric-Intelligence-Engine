"""What the engine actually delivered, from the shared experiment records.

Another strand of the R&D loop writes one row per design to
``D:/pingala-data/experiments/`` (Parquet, ``experiment-record/1.0.0``): the parameters an intent
carried (``p_*``) and the numbers the kernel then delivered (``g_*``), per scenario and view.

That gives the expectation student a far better baseline than "predict the training median":
**what the engine delivers today**. The question a prior has to answer is not "can you beat a
constant" but "are you closer to what a competent designer would do than the engine currently is" —
and that is the only honest way to ask it, because it compares the student against the thing it
would replace.

Reading is optional: no Parquet, no ``pyarrow``, or a missing run group simply means no engine
baseline, and the student is still scored against the median.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Mapping
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

DEFAULT_ROOT = Path("D:/pingala-data/experiments")
#: the run group to compare against: the best conformance run the harness has
DEFAULT_RUN_GROUP = "conformance-final"
#: the view a designer is shown first: the top-ranked option for the original brief
DEFAULT_VIEW = "original_top"

#: the expectation student's targets, and the delivered column that answers each
DELIVERED: dict[str, str] = {
    "fsi": "g_fsi",
    "height_max_m": "g_height_max_m",
    "block_area_m2": "g_block_area_m2",
    "open_share": "g_open_share",
    "pedestrian_share": "g_pedestrian_share",
    "typology": "g_typology_dominant",
    "street_pattern": "g_street_pattern",
}


def manifest(root: Path = DEFAULT_ROOT) -> dict[str, Any]:
    try:
        return dict(json.loads((root / "manifest.json").read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return {}


def load(root: Path = DEFAULT_ROOT, *, run_group: str = DEFAULT_RUN_GROUP,
         view: str = DEFAULT_VIEW) -> dict[str, dict[str, Any]]:
    """``{scenario id: {target: delivered value}}`` for one run group and view.

    Returns ``{}`` and logs why when the records are not there — the engine baseline is a bonus, not
    a dependency.
    """
    folder = root / "parquet" / run_group
    if not folder.is_dir():
        log.info("no experiment records at %s: no engine baseline", folder)
        return {}
    try:
        import pyarrow.parquet as pq
    except ImportError:  # pragma: no cover - pyarrow is a pingala-rnd dependency
        log.info("pyarrow is not installed: no engine baseline")
        return {}
    wanted = ["scenario_id", "view", *DELIVERED.values()]
    out: dict[str, dict[str, Any]] = {}
    for part in sorted(folder.glob("*.parquet")):
        try:
            table = pq.read_table(part, columns=list(wanted))
        except (OSError, ValueError, KeyError) as exc:
            log.info("experiment part %s not read (%s)", part.name, exc)
            continue
        rows = table.to_pylist()
        for row in rows:
            if row.get("view") != view or not row.get("scenario_id"):
                continue
            got = {name: row.get(column) for name, column in DELIVERED.items()
                   if row.get(column) is not None}
            if got:
                out[str(row["scenario_id"])] = got
    return out


def for_corpus(items: Any,
               delivered: Mapping[str, Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
    """Re-key the delivered numbers by **corpus item id**, following each item's ``site_ref``.

    Only an item built on a conformance scenario can have one (an extra brief paired with that same
    site was never run through the engine), so the baseline covers the imported half of the corpus.
    """
    out: dict[str, dict[str, Any]] = {}
    for item in items:
        if not item.get("from_conformance"):
            continue
        got = delivered.get(str(item.get("site_ref") or ""))
        if got:
            out[item["id"]] = dict(got)
    return out


__all__ = [
    "DEFAULT_ROOT",
    "DEFAULT_RUN_GROUP",
    "DEFAULT_VIEW",
    "DELIVERED",
    "for_corpus",
    "load",
    "manifest",
]
