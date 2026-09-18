"""Minimal hybrid precedent search and weighted blending (M4 ``/search`` and ``/blend``).

Ranking: metadata filters first, then a weighted mean of per-modality similarities over the
modalities supplied in the query (text, feel, form). Candidates are the union of each modality's
top ``candidates``; every candidate is then scored on every supplied modality.

Similarity mapping to [0, 1]:
- text: max(0, cosine) (hashed text vectors are signed; unrelated text ~ 0)
- feel / form: (cosine + 1) / 2 on centred vectors (anti-correlated -> 0, unrelated -> 0.5)

Output shapes (UPS 1.3.0, RFC-0004): ``search`` returns ``PrecedentMatch`` dicts; each carries the
compact ``headline`` precomputed at index time and ``vector_origins`` (so placeholder feel is never
shown as measured); ``components`` only for the queried modalities; the full ``metrics`` only with
``include=["metrics"]``. ``search_result`` wraps them as a storable ``PrecedentSearchResult``.
``blend`` returns a ``BlendResult`` whose ``vector_origins`` lists the origin of every input.
"""

from __future__ import annotations

import math
from collections.abc import Collection, Mapping, Sequence
from typing import Any, Final

from pingala_schema import validate
from pingala_schema.invariants import check_blend, check_precedent_headline, check_search_result

from pingala_knowledge.embedding import FEEL_KEYS, feel_embedding, form_embedding, text_embedding
from pingala_knowledge.headline import empty_headline
from pingala_knowledge.store import Filters, SampleRecord, VectorKind, VectorStore
from pingala_knowledge.synthetic import SYNTHETIC_PROVENANCE, feel_scores_of, vector_origin

DEFAULT_WEIGHTS: dict[VectorKind, float] = {"text": 0.4, "feel": 0.3, "form": 0.3}
WEIGHT_TOLERANCE = 1e-3
MODALITY_ORDER: Final[tuple[VectorKind, ...]] = ("text", "feel", "form")
INCLUDE_OPTIONS: Final = frozenset({"metrics"})


class BlendError(ValueError):
    pass


class SearchError(ValueError):
    pass


def _to_unit(kind: VectorKind, cos: float) -> float:
    if kind == "text":
        return max(0.0, cos)
    return (cos + 1.0) / 2.0


def record_vector_origins(rec: SampleRecord) -> dict[str, str]:
    """``MatchVectorOrigins`` of an indexed sample (from index metadata; records indexed before
    UPS 1.3.0 fall back to their per-modality provenance)."""
    origins = rec.metadata.get("vector_origins")
    if isinstance(origins, Mapping) and {"form", "feel"} <= set(origins):
        return {"form": str(origins["form"]), "feel": str(origins["feel"])}
    base = rec.vectors_provenance
    return {
        "form": str(rec.metadata.get("form_provenance", base)),
        "feel": str(rec.metadata.get("feel_provenance", base)),
    }


def _check_include(include: Collection[str]) -> list[str]:
    unknown = set(include) - INCLUDE_OPTIONS
    if unknown:
        raise SearchError(f"unknown include option(s): {sorted(unknown)}")
    return sorted(set(include))


def _queries(
    query_text: str | None,
    feel: Mapping[str, Any] | None,
    form: Mapping[str, Any] | Sequence[float] | None,
) -> dict[VectorKind, Any]:
    queries: dict[VectorKind, Any] = {}
    if query_text and query_text.strip():
        queries["text"] = text_embedding(query_text, expand_synonyms=True)
    if feel:
        queries["feel"] = feel_embedding(feel_scores_of(feel))
    if form is not None:
        features = form["features"] if isinstance(form, Mapping) else form
        queries["form"] = form_embedding(list(features))
    return queries


def precedent_match(
    rec: SampleRecord,
    similarity: float,
    components: Mapping[VectorKind, float],
    *,
    include_metrics: bool = False,
) -> dict[str, Any]:
    """One UPS ``PrecedentMatch`` from an indexed record (no extra lookups)."""
    match: dict[str, Any] = {
        "sample_id": rec.id,
        "name": rec.name,
        "similarity": round(min(1.0, max(0.0, similarity)), 6),
        "key": rec.key,
        "region": rec.region,
        "climate_zone": rec.climate_zone,
    }
    if components:
        match["components"] = {kind: round(v, 6) for kind, v in sorted(components.items())}
    match["vector_origins"] = record_vector_origins(rec)
    match["headline"] = dict(rec.metadata.get("headline") or empty_headline())
    if include_metrics:
        match["metrics"] = [dict(m) for m in rec.metadata.get("metrics", [])]
    return match


def search(
    store: VectorStore,
    query_text: str | None = None,
    feel: Mapping[str, Any] | None = None,
    form: Mapping[str, Any] | Sequence[float] | None = None,
    filters: Filters | Mapping[str, Any] | None = None,
    k: int = 5,
    weights: Mapping[VectorKind, float] | None = None,
    candidates: int = 50,
    include: Collection[str] = (),
) -> list[dict[str, Any]]:
    """Return up to ``k`` UPS ``PrecedentMatch`` dicts, best first.

    ``feel`` may be a FeelVector or a partial ``{dimension: score}`` mapping (e.g. DesignIntent
    feel_targets values); ``form`` may be a FormVector or a feature list. With no modality, results
    are the filtered samples in key order with similarity 0 (and no ``components``).
    ``include=["metrics"]`` adds each sample's full metric set.
    """
    include_metrics = "metrics" in _check_include(include)
    if k <= 0:
        return []
    flt = filters if isinstance(filters, Filters) else Filters.from_mapping(filters)
    queries = _queries(query_text, feel, form)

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

    # Only candidates that can make the top k (ties at the cut-off included, for the key
    # tie-break) are looked up and turned into matches.
    rounded = {sid: round(min(1.0, max(0.0, sim)), 6) for sid, (_, sim) in scored.items()}
    cutoff = sorted(rounded.values(), reverse=True)[k - 1] if len(rounded) > k else -1.0
    results: list[dict[str, Any]] = []
    for sid, (comps, sim) in scored.items():
        if rounded[sid] < cutoff:
            continue
        rec = store.get(sid)
        if rec is None:
            continue
        results.append(precedent_match(rec, sim, comps, include_metrics=include_metrics))
    results.sort(key=lambda r: (-r["similarity"], r["key"]))
    results = results[:k]
    validate_matches(results)
    return results


def search_modalities(
    query_text: str | None = None,
    feel: Mapping[str, Any] | None = None,
    form: Mapping[str, Any] | Sequence[float] | None = None,
) -> list[str]:
    """The ``SearchModality`` values a query uses (in a fixed order)."""
    present = {
        "text": bool(query_text and query_text.strip()),
        "feel": bool(feel),
        "form": form is not None,
    }
    return [m for m in MODALITY_ORDER if present[m]]


def wrap_search_result(
    matches: Sequence[Mapping[str, Any]],
    modalities: Sequence[str],
    include: Collection[str] = (),
    searched_at: str | None = None,
) -> dict[str, Any]:
    """A validated UPS ``PrecedentSearchResult`` (no brief text is stored, by construction).

    UPS requires at least one modality, so a filter-only browse cannot be wrapped."""
    if not modalities:
        raise SearchError("a stored search result needs at least one query modality")
    result: dict[str, Any] = {"modalities": list(modalities), "matches": [dict(m) for m in matches]}
    inc = _check_include(include)
    if inc:
        result["include"] = inc
    if searched_at:
        result["searched_at"] = searched_at
    validate("PrecedentSearchResult", result)
    check_search_result(result)
    return result


def validate_matches(matches: Sequence[Mapping[str, Any]]) -> None:
    """Each match is a UPS ``PrecedentMatch`` whose headline names its analysis versions."""
    for m in matches:
        validate("PrecedentMatch", m)
        check_precedent_headline(dict(m))


def search_result(
    store: VectorStore,
    query_text: str | None = None,
    feel: Mapping[str, Any] | None = None,
    form: Mapping[str, Any] | Sequence[float] | None = None,
    filters: Filters | Mapping[str, Any] | None = None,
    k: int = 5,
    include: Collection[str] = (),
    searched_at: str | None = None,
) -> dict[str, Any]:
    """``search`` wrapped and validated as a UPS ``PrecedentSearchResult``."""
    matches = search(store, query_text, feel, form, filters, k=k, include=include)
    return wrap_search_result(
        matches, search_modalities(query_text, feel, form), include, searched_at
    )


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


def blend_vector_origins(
    form_origins: Sequence[str], feel_origins: Sequence[str]
) -> dict[str, list[str]]:
    """``BlendVectorOrigins``: every distinct origin among the inputs, synthetic-seed first."""

    def ordered(values: Sequence[str]) -> list[str]:
        return sorted(set(values), key=lambda v: (v != SYNTHETIC_PROVENANCE, v))

    return {"form": ordered(form_origins), "feel": ordered(feel_origins)}


def blend(store: VectorStore, matches: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Weighted average of precedent vectors, as a validated UPS ``BlendResult``.

    ``vector_origins`` lists the origin of EVERY input vector, including zero-weight ones, so a
    synthetic-seed input is never silently dropped from the provenance.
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
    # A vector's own origin wins; vectors read back without one (pgvector rows) use the index
    # metadata recorded with them.
    form_origins, feel_origins = [], []
    for _, vec, rec in rows:
        meta = record_vector_origins(rec)
        form_origins.append(str(vec.form.get("origin") or meta["form"]))
        feel_origins.append(vector_origin(vec.feel) if "origin" in vec.feel else meta["feel"])
    result = {
        "form": {
            "features": features,
            "feature_index_version": versions.pop(),
            "estimated_mask": mask,
        },
        "feel": {"scores": scores},
        "provenance": provenance,
        "vector_origins": blend_vector_origins(form_origins, feel_origins),
    }
    validate("BlendResult", result)
    check_blend(result)
    return result
