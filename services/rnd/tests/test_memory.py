"""Design memory: feature vectors, deterministic kNN, priors, genome inversion, parquet I/O."""

from __future__ import annotations

import math

import numpy as np
import pytest
from pingala_generator.optimiser import apply_genome
from pingala_rnd import dataset
from pingala_rnd.memory import (
    BRIEF_FEATURES,
    CONTEXT_FEATURES,
    PARAM_PATHS,
    DesignMemory,
    Prior,
    brief_vector,
    context_vector,
    genome_for,
    param_value,
    prior_genomes,
)
from pingala_schema.factories import design_intent, site_context


def test_brief_vector_reads_signals() -> None:
    v = brief_vector({"style_keywords": ["grid", "central-park"], "density": "high",
                      "storeys_max": 6, "car_access": "none", "uses": ["residential"]})
    assert v.shape == (len(BRIEF_FEATURES),)
    on = {name for name, x in zip(BRIEF_FEATURES, v, strict=True) if x}
    assert {"kw:grid", "kw:central-park", "density:high", "has_storeys", "car:none",
            "use:residential"} <= on
    assert math.isclose(v[BRIEF_FEATURES.index("storeys_max")], 0.2)
    assert brief_vector({})[BRIEF_FEATURES.index("said_nothing")] == 1.0


def test_context_vector_from_a_site_context() -> None:
    site = site_context("GS-01")
    v = context_vector(site)
    assert v.shape == (len(CONTEXT_FEATURES),)
    assert np.all(np.isfinite(v))


def _memory() -> DesignMemory:
    brief = np.eye(4, len(BRIEF_FEATURES))
    context = np.zeros((4, len(CONTEXT_FEATURES)))
    options = [
        [
            {"variant_id": f"v{i}a", "gated_total": 0.8,
             "params": {"/massing/height_mean": 10.0 + 10 * i, "/open_space/ratio": 0.1 * (i + 1)}},
            {"variant_id": f"v{i}b", "gated_total": 0.0,  # non-compliant: never teaches
             "params": {"/massing/height_mean": 99.0, "/open_space/ratio": 0.9}},
        ]
        for i in range(4)
    ]
    return DesignMemory(brief, context, ["S1", "S2", "S3", "S4"], options)


def test_query_is_deterministic_and_nearest_first() -> None:
    mem = _memory()
    b = np.eye(4, len(BRIEF_FEATURES))[2]
    first = mem.query(b, np.zeros(len(CONTEXT_FEATURES)), k=2)
    again = mem.query(b, np.zeros(len(CONTEXT_FEATURES)), k=2)
    assert first == again
    assert first[0][0] == "S3"
    assert first[0][2][0]["variant_id"] == "v2a"  # best option first
    hits = mem.best(b, np.zeros(len(CONTEXT_FEATURES)), k=1)
    assert hits[0].scenario_id == "S3" and hits[0].option["gated_total"] == 0.8


def test_predict_ignores_gated_out_options_and_leans_to_the_nearest() -> None:
    mem = _memory()
    b = np.eye(4, len(BRIEF_FEATURES))[3]
    prior = mem.predict(b, np.zeros(len(CONTEXT_FEATURES)), k=4)
    assert prior is not None
    assert prior.params["/massing/height_mean"] < 99.0
    assert prior.params["/massing/height_mean"] > 25.0  # pulled towards S4 (40 m)
    assert 0.0 <= prior.confidence <= 1.0
    assert all(h.option["gated_total"] > 0 for h in prior.sources)


def test_empty_memory_predicts_nothing() -> None:
    mem = DesignMemory.from_records([])
    assert len(mem) == 0
    assert mem.predict(np.zeros(len(BRIEF_FEATURES)), np.zeros(len(CONTEXT_FEATURES))) is None


def test_genome_for_inverts_apply_genome() -> None:
    intent = design_intent("GS-01", "confirmed")
    genome = {"height": 0.8, "coverage": 0.3, "organicness": 0.65, "open_space": 0.2}
    _, changed = apply_genome(intent, genome)
    targets = {p: v for p, v in changed.items() if p in PARAM_PATHS}
    back = genome_for(intent, targets)
    for name, u in genome.items():
        assert back[name] == pytest.approx(u, abs=0.02), name


def test_prior_genomes_are_distinct_and_capped() -> None:
    intent = design_intent("GS-01", "confirmed")
    h = param_value(intent, "/massing/height_mean") or 10.0
    prior = Prior({"/massing/height_mean": h * 1.2}, 0.9, ())
    genomes = prior_genomes(intent, prior, limit=3)
    assert len(genomes) == 1 and genomes[0]["height"] > 0.5
    assert prior_genomes(intent, None) == []


def test_dataset_round_trip(tmp_path) -> None:
    rows = []
    for i in range(3):
        for rank in range(2):
            rows.append({
                "scenario_id": f"S{i}", "split": "train" if i < 2 else "eval", "rank": rank,
                "variant_id": f"v{i}{rank}", "gated_total": 0.5 + 0.1 * rank,
                "params": '{"/massing/height_mean": 12.0}', "genome": "{}",
                "brief_vec": [float(i == j) for j in range(len(BRIEF_FEATURES))],
                "context_vec": [0.0] * len(CONTEXT_FEATURES),
            })
    meta = dataset.write(rows, tmp_path)
    assert meta["rows"] == 6 and meta["training_scenarios"] == 2
    mem = DesignMemory.load(tmp_path)
    assert mem.scenario_ids == ["S0", "S1"]
    index = np.load(tmp_path / "index.npz")
    assert index["matrix"].shape[0] == 2
