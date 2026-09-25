"""The fast genome path must agree with ``apply_genome`` exactly — it is the same rule twice."""

from __future__ import annotations

import numpy as np
import pytest
from pingala_generator.fastgenome import build_plan, feature_rows, param_values
from pingala_generator.optimiser import CENTRE, active_genes, apply_genome
from pingala_schema.factories import design_intent, site_context


def _genomes(intent: dict, n: int = 40) -> list[dict[str, float]]:
    names = [g.name for g in active_genes(intent)]
    rng = np.random.default_rng(11)
    out = [dict.fromkeys(names, CENTRE)]
    for row in rng.random((n, len(names))):
        out.append({name: float(u) for name, u in zip(names, row, strict=True)})
    return out


def test_the_fast_path_matches_apply_genome_on_random_genomes() -> None:
    intent = design_intent()
    plan = build_plan(intent)
    for genome in _genomes(intent):
        expected_intent, changed = apply_genome(intent, genome)
        values = param_values(plan, genome)
        for pointer, value in changed.items():
            assert values[pointer] == pytest.approx(value), (pointer, genome)
        # and the values the genome did not change must equal the intent's own
        for pointer, value in values.items():
            _, group, name = pointer.split("/")
            node = expected_intent[group][name]
            assert value == pytest.approx(float(node["value"])), pointer


def test_the_centre_genome_changes_nothing() -> None:
    intent = design_intent()
    plan = build_plan(intent)
    values = param_values(plan, dict.fromkeys(plan.genes, CENTRE))
    assert values == plan.base


def test_a_user_bound_parameter_is_not_in_the_plan() -> None:
    intent = design_intent()
    intent["massing"]["height_mean"]["provenance"] = {"source": "user"}
    plan = build_plan(intent)
    assert "/massing/height_mean" not in plan.base


def test_bounds_from_the_intent_clamp_the_fast_path() -> None:
    intent = design_intent()
    intent["massing"]["height_max"]["value"] = 20.0
    plan = build_plan(intent)
    values = param_values(plan, {**dict.fromkeys(plan.genes, CENTRE), "height": 1.0})
    assert values["/massing/height_mean"] <= 20.0


def test_feature_rows_carry_the_candidate_values_and_share_the_site() -> None:
    from pingala_surrogate.features import FEATURE_NAMES, intent_features, site_features

    intent, site = design_intent(), site_context()
    plan = build_plan(intent)
    genomes = _genomes(intent, 5)
    rows = feature_rows(plan, genomes, intent_features(intent), site_features(site))
    assert len(rows) == len(genomes)
    assert set(rows[0]) == set(FEATURE_NAMES)
    assert rows[0]["site_area_m2"] == rows[1]["site_area_m2"]
    heights = {row["p_massing_height_mean"] for row in rows}
    assert len(heights) > 1  # the candidates really differ
