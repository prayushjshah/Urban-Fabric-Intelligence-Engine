"""Methods catalogue: dataset validity, size limits, deterministic ranking, budget, CLI."""

from __future__ import annotations

import json

import pytest
from pingala_methods import (
    STAGES,
    estimate_tokens,
    load_records,
    load_sources,
    parse_context,
    query,
    stats,
    validate,
)


def test_dataset_is_valid() -> None:
    assert validate() == []


def test_every_stage_has_methods_and_sources_are_used() -> None:
    records = load_records()
    assert {r["stage"] for r in records} >= {
        "network",
        "plots",
        "use_density",
        "massing",
        "open_space",
        "evaluation",
        "optimisation",
    }
    used = {k for r in records for k in r["sources"]}
    assert used == set(load_sources()), "sources.json lists exactly the cited sources"


def test_records_stay_small() -> None:
    sizes = [
        estimate_tokens(json.dumps(r, ensure_ascii=False, separators=(",", ":")))
        for r in load_records()
    ]
    assert max(sizes) <= 290, "a record grew past ~250 tokens"
    assert sum(sizes) / len(sizes) <= 250
    assert all(estimate_tokens(r["card"]) <= 60 for r in load_records())


def test_general_knowledge_is_marked() -> None:
    for r in load_records():
        kinds = {k.split(":")[0] for k in r["sources"]}
        if r["id"].startswith("gen."):
            assert kinds == {"general"} and r["source"] == "general"
        else:
            assert "cept" in kinds


def test_validate_reports_problems() -> None:
    bad = load_records()[:1]
    bad[0]["stage"] = "roofs"
    bad[0]["sources"] = ["cept:nope"]
    problems = validate(bad, load_sources())
    assert any("stage" in p for p in problems)
    assert any("unknown source" in p for p in problems)


def test_parse_context_from_text() -> None:
    ctx = parse_context("organic, waterfront, 12 ha, existing stubs, FSI 3.5")
    assert {"organic", "waterfront", "existing_stubs", "high_density"} <= ctx.tags
    assert ctx.site_ha == 12.0 and ctx.density == "high"
    assert parse_context({"tags": ["grid"], "site_ha": 40}).tags == {"grid"}


def test_network_query_prefers_context_connection() -> None:
    result = query(stage="network", context="organic, waterfront, 12 ha, existing stubs", k=5)
    assert result.hits and all(h.record["stage"] == "network" for h in result.hits)
    top = result.ids[:3]
    assert {"gen.stub-extension", "net.connector-junctions", "net.stub-voronoi"} & set(top)
    assert result.tokens <= 400


def test_query_is_deterministic() -> None:
    a = query(stage="open_space", context="walkable, brownfield, 30 ha", k=4)
    b = query(stage="open_space", context="walkable, brownfield, 30 ha", k=4)
    assert a.ids == b.ids and a.text == b.text
    shuffled = list(reversed(load_records()))
    c = query(stage="open_space", context="walkable, brownfield, 30 ha", k=4, records=shuffled)
    assert c.ids == a.ids


def test_budget_limits_cards() -> None:
    small = query(context="flood, slope", k=10, budget_tokens=80)
    assert small.tokens <= 80
    assert len(small.cards) < len(query(context="flood, slope", k=10, budget_tokens=2000).cards)
    assert query(context="x", budget_tokens=5).cards == []


def test_full_records_expand_sources() -> None:
    result = query(stage="plots", context="organic", k=2, full=True)
    assert len(result.records) == len(result.hits)
    src = result.records[0]["sources"][0]
    assert src["kind"] in ("cept", "general") and ("url" in src or "ref" in src)


def test_stage_aliases_and_errors() -> None:
    assert query(stage="streets", k=1).stage == "network"
    with pytest.raises(ValueError):
        query(stage="roofs")
    assert set(stats()["stage"]) <= set(STAGES)


def test_cli_query_and_stats() -> None:
    from pingala_common import cli
    from typer.testing import CliRunner

    runner = CliRunner()
    out = runner.invoke(
        cli.app,
        [
            "methods",
            "query",
            "--stage",
            "network",
            "--context",
            "organic, waterfront, 12 ha, existing stubs",
        ],
    )
    assert out.exit_code == 0, out.output
    assert "stage=network" in out.output
    assert "- net." in out.output or "- gen." in out.output
    out = runner.invoke(cli.app, ["methods", "stats"])
    assert out.exit_code == 0 and "Dataset valid." in out.output
    out = runner.invoke(cli.app, ["methods", "query", "--stage", "roofs"])
    assert out.exit_code == 1
