"""How much one measured place's number counts: the evidence weight, in one place.

Every statistic the intent takes from the library is a weighted quantile, and this module is the
only place the weights are decided. The rule, in full, is documented for readers in
``docs/research/data-weighting/README.md``; the four factors multiply:

======================  ============================================================
factor                  what it says
======================  ============================================================
``trust``               is the dataset validated? Since the owner's attestation of
                        2026-09-25 (``docs/data/validation-attestation.md``) the
                        collected datasets are validated and carry full trust. Data
                        ingested after that date is provisional again until attested
                        or reviewed, and counts at :data:`PROVISIONAL_TRUST`.
``measure``             was the value *measured* or *modelled*? The analysis records
                        both ``estimated`` and a ``confidence``; a modelled value
                        keeps its confidence and is then discounted by
                        :data:`MODELLED`. Trust and precision are separate: an
                        attestation says a dataset is believed, not that a modelled
                        height became a survey.
``size``               how much was measured. A place whose metrics rest on tens of
                        buildings says less than one resting on hundreds:
                        ``log1p(n) / log1p(FULL_SAMPLE)``, capped at 1, floored at
                        :data:`THIN`.
``currency``            is the analysis current? A metric computed by an analysis
                        version the registry has moved past counts at
                        :data:`STALE` until the library is re-indexed.
======================  ============================================================

Nothing here invents a number: a place with no measurement of a metric gets no weight at all and
is left out of the statistic, counted as "not mapped" in provenance (``estimate.py``,
``layer_stats.py``). Weights are deterministic and are written into every ``data_ref`` so a
reader can see which places carried the result.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping, Sequence
from typing import Any, Final

from pingala_knowledge.store import SampleRecord

#: the owner's attestation: the collected datasets are validated (dataset-level, dated, carried as
#: provenance; no per-item reviewer records are fabricated).
ATTESTATION: Final = {
    "source": "owner_attestation",
    "date": "2026-09-25",
    "record": "docs/data/validation-attestation.md",
}
#: weight of data that is provisional *and* outside the attestation (ingested after its date)
PROVISIONAL_TRUST: Final = 0.6
#: a modelled (estimated) value keeps its confidence and is discounted by this
MODELLED: Final = 0.6
#: buildings behind a place's metrics at which its sample counts in full
FULL_SAMPLE: Final = 300
#: a very thin sample still carries this much (it is evidence, just little of it)
THIN: Final = 0.25
#: a metric from an analysis version the registry has moved past
STALE: Final = 0.7


def _attested(record: SampleRecord) -> bool:
    """Within the owner's attestation: everything collected up to its date. A sample ingested
    later carries ``data_status`` and is provisional until attested or reviewed."""
    built = str(record.metadata.get("built_at") or "")
    if record.metadata.get("data_status") in (None, "", "verified"):
        return True
    return bool(built) and built[:10] <= str(ATTESTATION["date"])


def trust(record: SampleRecord) -> float:
    """The dataset-level trust factor (module doc)."""
    return 1.0 if _attested(record) else PROVISIONAL_TRUST


#: derived values carry the evidence of the analysis they are computed from
DERIVED_FROM: Final[dict[str, str]] = {"derived.height.upper": "form.height.mean"}


def _metric_row(record: SampleRecord, analysis_id: str) -> Mapping[str, Any] | None:
    wanted = DERIVED_FROM.get(analysis_id, analysis_id)
    for m in record.metadata.get("metrics") or []:
        if isinstance(m, Mapping) and m.get("analysis_id") == wanted:
            return m
    return None


#: "(328 buildings, 46% with measured heights)" in the analysed entry's description
_BUILDINGS: Final = re.compile(r"\((\d[\d,]*) buildings")


def measured_buildings(record: SampleRecord) -> int | None:
    """Buildings the place's form metrics were computed from, as the analysed entry records it."""
    m = _BUILDINGS.search(record.description or "")
    return int(m.group(1).replace(",", "")) if m else None


def size(n: int | None) -> float:
    """The sample-size factor: ``log1p(n) / log1p(FULL_SAMPLE)``, in ``[THIN, 1]``. An unknown
    sample size is neither rewarded nor punished (1.0): the confidence already carries it."""
    if n is None or n <= 0:
        return 1.0
    return max(THIN, min(1.0, math.log1p(n) / math.log1p(FULL_SAMPLE)))


def currency(record: SampleRecord, analysis_id: str) -> float:
    """1.0 while the analysis registry still runs the version this metric records, else
    :data:`STALE`. An id the registry no longer knows is not punished."""
    row = _metric_row(record, analysis_id)
    version = None if row is None else row.get("analysis_version")
    if not version:
        return 1.0
    try:
        from pingala_knowledge.headline import registry_version
    except ImportError:  # pragma: no cover - knowledge always ships with the intent service
        return 1.0
    current = registry_version(DERIVED_FROM.get(analysis_id, analysis_id))
    return 1.0 if current is None or str(current) == str(version) else STALE


def measure(record: SampleRecord, analysis_id: str, confidence: float) -> float:
    """The measured-before-modelled factor: the analysis confidence, discounted when the value is
    modelled rather than measured."""
    row = _metric_row(record, analysis_id)
    estimated = True if row is None else bool(row.get("estimated", True))
    return max(0.0, min(1.0, confidence)) * (MODELLED if estimated else 1.0)


def metric_weight(record: SampleRecord, analysis_id: str, confidence: float) -> float:
    """How much this place's value of ``analysis_id`` counts, in ``(0, 1]`` (module doc).

    ``confidence`` is the reliability the analysis recorded (for heights, the share of buildings
    whose height was measured). 0 means no evidence and the caller leaves the place out."""
    if confidence <= 0:
        return 0.0
    w = (
        trust(record)
        * measure(record, analysis_id, confidence)
        * size(measured_buildings(record))
        * currency(record, analysis_id)
    )
    return max(0.0, min(1.0, w))


def place_weight(record: SampleRecord) -> float:
    """How much a place counts when the statistic is not one analysis but the place itself (a
    layer statistic, whose layers are measured): trust x sample size."""
    return max(0.0, min(1.0, trust(record) * size(measured_buildings(record))))


def weights_ref(
    pairs: Sequence[tuple[str, float]], *, not_mapped: int = 0
) -> dict[str, Any]:
    """The weighting, for a ``data_ref``: the rule, the places that carried it and how many places
    had no measurement to contribute."""
    total = sum(w for _, w in pairs)
    out: dict[str, Any] = {
        "rule": "docs/research/data-weighting/README.md",
        "factors": ["trust", "measure", "size", "currency"],
        "attestation": dict(ATTESTATION),
        "n_weighted": len(pairs),
        "weight_total": round(total, 4),
    }
    if pairs:
        out["places"] = [
            {"sample_id": sid, "weight": round(w, 4)}
            for sid, w in sorted(pairs, key=lambda p: (-p[1], p[0]))[:12]
        ]
    if not_mapped:
        out["not_mapped"] = int(not_mapped)
    return out


__all__ = [
    "ATTESTATION",
    "FULL_SAMPLE",
    "MODELLED",
    "PROVISIONAL_TRUST",
    "STALE",
    "THIN",
    "currency",
    "measure",
    "measured_buildings",
    "metric_weight",
    "place_weight",
    "size",
    "trust",
    "weights_ref",
]
