"""Hybrid search, filters, blending and store backends."""

from __future__ import annotations

import numpy as np
import pytest
from pingala_knowledge import (
    BlendError,
    Filters,
    InMemoryStore,
    PgVectorStore,
    SearchError,
    blend,
    load_seed,
    open_store,
    sample_id,
    search,
    search_result,
)
from pingala_knowledge.embedding import (
    FEEL_KEYS,
    TEXT_DIM,
    cosine,
    feel_embedding,
    form_embedding,
    text_embedding,
    tokens,
)
from pingala_knowledge.search import wrap_search_result
from pingala_knowledge.store import nearest_sql, vector_literal
from pingala_schema import is_valid


@pytest.fixture(scope="module")
def store() -> InMemoryStore:
    s = InMemoryStore()
    load_seed(s)
    return s


def keys(results: list[dict[str, object]]) -> list[object]:
    return [r["key"] for r in results]


def test_text_embedding_is_deterministic_and_normalised() -> None:
    a = text_embedding("Narrow winding lanes")
    assert a.shape == (TEXT_DIM,)
    assert np.linalg.norm(a) == pytest.approx(1.0)
    assert (a == text_embedding("Narrow winding lanes")).all()
    assert cosine(a, text_embedding("narrow winding lanes")) == pytest.approx(1.0)
    assert tokens("dead-end lanes") == ["dead-end", "dead", "end", "lanes"]


def test_feel_and_form_embeddings_are_centred() -> None:
    v = feel_embedding({"enclosure": 1.0, "safety": 0.0})
    assert v[FEEL_KEYS.index("enclosure")] == 0.5
    assert v[FEEL_KEYS.index("safety")] == -0.5
    assert v[FEEL_KEYS.index("legibility")] == 0.0
    with pytest.raises(ValueError):
        feel_embedding({"vibes": 1.0})
    f = form_embedding([0.5, 1.0])
    assert f.shape == (256,) and f[1] == 0.5 and not f[2:].any()


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("pol houses with gated lanes in Ahmedabad", "ahmedabad-pol"),
        ("river ghats and temples", "varanasi-ghats"),
        ("modernist sector superblock with green belt", "chandigarh-sector-22"),
        ("canal ring houses", "amsterdam-grachtengordel"),
        ("hutong courtyard houses", "beijing-hutong"),
    ],
)
def test_text_search_top1(store: InMemoryStore, query: str, expected: str) -> None:
    results = search(store, query_text=query, k=5)
    assert results[0]["key"] == expected
    assert all(0.0 <= r["similarity"] <= 1.0 for r in results)
    assert [r["similarity"] for r in results] == sorted(
        (r["similarity"] for r in results), reverse=True
    )


def test_filters_apply(store: InMemoryStore) -> None:
    results = search(store, query_text="market streets", filters={"region": "africa"}, k=10)
    assert results and {r["region"] for r in results} == {"africa"}
    results = search(store, query_text="courtyard", filters=Filters(climates=("B",)), k=10)
    assert results and all(r["climate_zone"].startswith("B") for r in results)
    results = search(store, filters={"style_tags": ["ghat"]}, k=10)
    assert keys(results) == ["varanasi-ghats"]
    assert search(store, query_text="x", filters={"country": "ZZ"}) == []


def test_feel_and_form_search(store: InMemoryStore) -> None:
    target = store.get_vectors(sample_id("marrakech-medina"))
    assert target is not None
    by_feel = search(store, feel=target.feel, k=3)
    assert by_feel[0]["key"] == "marrakech-medina"
    assert by_feel[0]["similarity"] == pytest.approx(1.0)
    by_form = search(store, form=target.form, k=3)
    assert by_form[0]["key"] == "marrakech-medina"
    partial = search(store, feel={"enclosure": 0.9, "human_scale": 0.9}, k=5)
    assert len(partial) == 5 and set(partial[0]["components"]) == {"feel"}


def test_hybrid_combines_components(store: InMemoryStore) -> None:
    target = store.get_vectors(sample_id("siena"))
    assert target is not None
    results = search(
        store, query_text="medieval hill town with a civic piazza", feel=target.feel, k=3
    )
    assert results[0]["key"] == "siena"
    assert set(results[0]["components"]) == {"feel", "text"}
    expected = (
        0.4 * results[0]["components"]["text"] + 0.3 * results[0]["components"]["feel"]
    ) / 0.7
    assert results[0]["similarity"] == pytest.approx(expected, abs=1e-5)


def test_search_is_deterministic(store: InMemoryStore) -> None:
    q = {"query_text": "colonial arcades", "k": 8}
    assert search(store, **q) == search(store, **q)


def test_blend_weighted_average(store: InMemoryStore) -> None:
    a, b = sample_id("siena"), sample_id("pune-kasba")
    va, vb = store.get_vectors(a), store.get_vectors(b)
    assert va is not None and vb is not None
    out = blend(store, [{"sample_id": a, "weight": 0.7}, {"sample_id": b, "weight": 0.3}])
    assert is_valid("Provenance", out["provenance"])
    assert out["form"]["features"][0] == pytest.approx(
        0.7 * va.form["features"][0] + 0.3 * vb.form["features"][0], abs=1e-6
    )
    assert out["feel"]["scores"]["enclosure"] == pytest.approx(
        0.7 * va.feel["scores"]["enclosure"] + 0.3 * vb.feel["scores"]["enclosure"], abs=1e-6
    )
    assert out["vector_origins"] == {"form": ["synthetic-seed"], "feel": ["synthetic-seed"]}
    assert is_valid("BlendResult", out)
    single = blend(store, [{"sample_id": a, "weight": 1.0}])
    assert single["feel"]["scores"] == pytest.approx(va.feel["scores"])


@pytest.mark.parametrize(
    "matches",
    [
        [],
        [{"sample_id": "A", "weight": 0.5}],
        [{"sample_id": "A", "weight": 0.7}, {"sample_id": "B", "weight": 0.2}],
        [{"sample_id": "A", "weight": 1.2}, {"sample_id": "B", "weight": -0.2}],
        [{"sample_id": "A", "weight": 0.5}, {"sample_id": "A", "weight": 0.5}],
        [{"sample_id": "A", "weight": float("nan")}],
    ],
)
def test_blend_rejects_bad_weights(store: InMemoryStore, matches: list[dict[str, object]]) -> None:
    with pytest.raises(BlendError):
        blend(store, matches)


def test_blend_unknown_sample(store: InMemoryStore) -> None:
    with pytest.raises(BlendError):
        blend(store, [{"sample_id": "0" * 26, "weight": 1.0}])


def test_open_store_falls_back_without_database(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert isinstance(open_store(), InMemoryStore)
    s = open_store("not a valid dsn")
    assert s.backend == "memory"


def test_pgvector_sql_shape() -> None:
    sql = nearest_sql("form")
    assert "knowledge.form_vectors" in sql and "<=>" in sql and "LIMIT %(k)s" in sql
    assert vector_literal([0.5, -1.0]) == "[0.5,-1.0]"
    assert PgVectorStore.backend == "pgvector"


def test_query_dimension_checked(store: InMemoryStore) -> None:
    with pytest.raises(ValueError):
        store.nearest("feel", np.zeros(3), Filters(), 3)


# ---- RFC-0004 shapes


def test_matches_are_ups_precedent_matches(store: InMemoryStore) -> None:
    results = search(store, query_text="courtyard houses", k=5)
    for m in results:
        assert is_valid("PrecedentMatch", m)
        assert set(m["components"]) == {"text"}  # only the queried modality
        assert m["vector_origins"] == {"form": "synthetic-seed", "feel": "synthetic-seed"}
        assert m["headline"] == {"metrics": [], "analysis_versions": {}}  # seeds: nothing measured
        assert "metrics" not in m and "vectors_provenance" not in m
    browse = search(store, filters={"region": "south_asia"}, k=3)
    assert browse and all("components" not in m for m in browse)


def test_full_metrics_only_on_request(store: InMemoryStore) -> None:
    with_metrics = search(store, query_text="courtyard", k=2, include=["metrics"])
    assert all(m["metrics"] == [] for m in with_metrics)  # seeds have no measured metrics
    with pytest.raises(SearchError):
        search(store, query_text="courtyard", include=["everything"])


def test_search_result_wraps_and_validates(store: InMemoryStore) -> None:
    target = store.get_vectors(sample_id("siena"))
    assert target is not None
    result = search_result(store, query_text="hill town", feel=target.feel, k=3)
    assert result["modalities"] == ["text", "feel"]
    assert is_valid("PrecedentSearchResult", result) and len(result["matches"]) == 3
    assert "query" not in result  # never stores brief text
    with_metrics = search_result(store, query_text="hill town", k=1, include=["metrics"])
    assert with_metrics["include"] == ["metrics"] and "metrics" in with_metrics["matches"][0]
    with pytest.raises(SearchError):  # UPS needs at least one modality to store a result
        search_result(store, filters={"region": "europe"})
    with pytest.raises(SearchError):
        wrap_search_result([], [])
