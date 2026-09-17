"""Minimal hybrid precedent search and weighted blending (M4 ``/search`` and ``/blend``).

Ranking: metadata filters first, then a weighted mean of per-modality similarities over the
modalities supplied in the query (text, feel, form). Candidates are the union of each modality's
top ``candidates``; every candidate is then scored on every supplied modality.

Similarity mapping to [0, 1]:
- text: max(0, cosine) (hashed text vectors are signed; unrelated text ~ 0)
- feel / form: (cosine + 1) / 2 on centred vectors (anti-correlated -> 0, unrelated -> 0.5)
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any

from pingala_schema import validate

from pingala_knowledge.embedding import FEEL_KEYS, feel_embedding, form_embedding, text_embedding
from pingala_knowledge.store import Filters, VectorKind, VectorStore
from pingala_knowledge.synthetic import feel_scores_of

DEFAULT_WEIGHTS: dict[VectorKind, float] = {"text": 0.4, "feel": 0.3, "form": 0.3}
WEIGHT_TOLERANCE = 1e-3


class BlendError(ValueError):
    pass


def _to_unit(kind: VectorKind, cos: float) -> float:
    if kind == "text":
        return max(0.0, cos)
    return (cos + 1.0) / 2.0


def search(
    store: VectorStore,
    query_text: str | None = None,
    feel: Mapping[str, Any] | None = None,
    form: Mapping[str, Any] | Sequence[float] | None = None,
    filters: Filters | Mapping[str, Any] | None = None,
    k: int = 5,
    weights: Mapping[VectorKind, float] | None = None,
    candidates: int = 50,
) -> list[dict[str, Any]]:
    """Return up to ``k`` precedent matches, best first.

    ``feel`` may be a FeelVector or a partial ``{dimension: score}`` mapping (e.g. DesignIntent
    feel_targets values); ``form`` may be a FormVector or a feature list. With no modality, results
    are the filtered samples in key order with similarity 0.
    """
    if k <= 0:
        return []
    flt = filters if isinstance(filters, Filters) else Filters.from_mapping(filters)
    queries: dict[VectorKind, Any] = {}
    if query_text and query_text.strip():
        queries["text"] = text_embedding(query_text, expand_synonyms=True)
    if feel:
        queries["feel"] = feel_embedding(feel_scores_of(feel))
    if form is not None:
        features = form["features"] if isinstance(form, Mapping) else form
        queries["form"] = form_embedding(list(features))

    w = {kind: float((weights or DEFAULT_WEIGHTS).get(kind, 0.0)) for kind in queries}
    total_w = sum(w.values())

    scored: dict[str, tuple[dict[VectorKind, float], float]]
    if not queries or total_w <= 0:
        scored = {sid: ({}, 0.0) for sid in store.list_ids(flt)[:k]}
    else:
        pool: set[str] = set()
        for kind, q in queries.items():
            pool.update(sid for sid, _ in store.nearest(kind, q, flt, max(k, candidates)))
        ordered = sorted(pool)
        per_kind = {kind: store.similarities(kind, q, ordered) for kind, q in queries.items()}
        scored = {}
        for sid in ordered:
            comps = {kind: _to_unit(kind, per_kind[kind].get(sid, 0.0)) for kind in queries}
            scored[sid] = (comps, sum(w[kd] * comps[kd] for kd in queries) / total_w)

    results: list[dict[str, Any]] = []
    for sid, (comps, sim) in scored.items():
        rec = store.get(sid)
        if rec is None:
            continue
        results.append(
            {
                "sample_id": sid,
                "key": rec.key,
                "name": rec.name,
                "region": rec.region,
                "climate_zone": rec.climate_zone,
                "similarity": round(min(1.0, max(0.0, sim)), 6),
                "components": {kind: round(v, 6) for kind, v in sorted(comps.items())},
                "vectors_provenance": rec.vectors_provenance,
            }
        )
    results.sort(key=lambda r: (-r["similarity"], r["key"]))
    return results[:k]


def validate_weights(matches: Sequence[Mapping[str, Any]]) -> None:
    """Weights must be in [0, 1], ids unique, and sum to 1 +/- 0.001 (UPS Provenance invariant)."""
    if not matches:
        raise BlendError("blend needs at least one match")
    seen: set[str] = set()
    for m in matches:
        sid, weight = m.get("sample_id"), m.get("weight")
        if not isinstance(sid, str):
            raise BlendError("every match needs a sample_id")
        if sid in seen:
            raise BlendError(f"duplicate sample_id in blend: {sid}")
        seen.add(sid)
        if not isinstance(weight, int | float) or not math.isfinite(weight) or not 0 <= weight <= 1:
            raise BlendError(f"weight for {sid} must be a number in [0, 1]")
    total = sum(float(m["weight"]) for m in matches)
    if abs(total - 1.0) > WEIGHT_TOLERANCE:
        raise BlendError(f"blend weights must sum to 1 (got {total:.6f})")


def blend(store: VectorStore, matches: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Weighted average of precedent vectors.

    Returns ``{"form": {features, feature_index_version, estimated_mask}, "feel": {"scores"},
    "provenance": Provenance, "vectors_provenance": [...]}``.
    """
    validate_weights(matches)
    rows = []
    for m in matches:
        vec = store.get_vectors(m["sample_id"])
        rec = store.get(m["sample_id"])
        if vec is None or rec is None:
            raise BlendError(f"unknown sample: {m['sample_id']}")
        rows.append((float(m["weight"]), vec, rec))

    versions = {vec.form["feature_index_version"] for _, vec, _ in rows}
    if len(versions) != 1:
        raise BlendError(
            f"cannot blend form vectors with different feature indexes: {sorted(versions)}"
        )
    n = {len(vec.form["features"]) for _, vec, _ in rows}
    if len(n) != 1:
        raise BlendError("form vectors differ in length")

    total = sum(wt for wt, _, _ in rows)
    features = [
        round(sum(wt * float(vec.form["features"][i]) for wt, vec, _ in rows) / total, 6)
        for i in range(n.pop())
    ]
    mask = [
        any(
            bool((vec.form.get("estimated_mask") or [False] * len(features))[i])
            for wt, vec, _ in rows
            if wt > 0
        )
        for i in range(len(features))
    ]
    scores = {
        key: round(sum(wt * float(vec.feel["scores"][key]) for wt, vec, _ in rows) / total, 6)
        for key in FEEL_KEYS
    }
    provenance = {
        "source": "precedent",
        "precedent_refs": [{"sample_id": rec.id, "weight": wt} for wt, _, rec in rows],
    }
    validate("Provenance", provenance)
    return {
        "form": {
            "features": features,
            "feature_index_version": versions.pop(),
            "estimated_mask": mask,
        },
        "feel": {"scores": scores},
        "provenance": provenance,
        "vectors_provenance": sorted({rec.vectors_provenance for _, _, rec in rows}),
    }
