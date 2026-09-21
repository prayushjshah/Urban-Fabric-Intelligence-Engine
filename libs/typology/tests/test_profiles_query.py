"""Profile aggregation (median / IQR, groups, source separation), cards and the query budget."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pingala_typology import cept
from pingala_typology.extract import extract_area
from pingala_typology.profiles import CARD_MAX_TOKENS, build_profiles, estimate_tokens
from pingala_typology.query import parse_context, query


def block(
    i: int, typ: str, climate: str = "hot_humid", region: str = "south_asia", **kw: object
) -> dict[str, object]:
    return {
        "block_id": f"a{i}:b0000",
        "area_key": f"a{i}",
        "city": f"City{i % 2}",
        "typology": typ,
        "typology_confidence": 0.5 + i / 100,
        "climate_group": climate,
        "region": region,
        "building_count": 10,
        "sliver": False,
        "edge": False,
        "coverage": 0.4 + i / 100,
        "frontage_continuity": 0.5,
        "area_m2": 5000.0 + i,
        "courtyard_count": i % 2,
        "data_status": "provisional",
        "treated_as_validated": True,
        "licence_refs": ["osm_overpass"],
        **kw,
    }


def plot(i: int, typ: str, bid: str, **kw: object) -> dict[str, object]:
    return {
        "plot_id": f"{bid}:p{i:03d}",
        "block_id": bid,
        "typology": typ,
        "building_count": 1,
        "cut_m": 0.0,
        "landlocked": False,
        "climate_group": "hot_humid",
        "region": "south_asia",
        "setback_front_m": float(i),
        "setback_side_min_m": 1.0,
        "setback_side_max_m": 2.0,
        "setback_rear_m": 3.0,
        "coverage": 0.5,
        "height_m": 9.0,
        "far": 1.5,
        "plot_origin": "inferred_voronoi",
        "area_m2": 200.0,
        **kw,
    }


def rows() -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    blocks = [block(i, "terrace_row") for i in range(4)]
    blocks.append(block(9, "terrace_row", climate="temperate_oceanic", region="europe"))
    plots = [plot(i, "terrace_row", f"a{i % 4}:b0000") for i in range(12)]
    return blocks, plots


def test_median_and_iqr_per_group() -> None:
    blocks, plots = rows()
    profs = {p["id"]: p for p in build_profiles(blocks, plots)}
    allp = profs["typ:terrace_row:all"]
    assert allp["n_blocks"] == 5 and allp["n_plots"] == 12
    front = allp["metrics"]["setback_front_m"]
    assert front["median"] == pytest.approx(5.5) and front["q25"] == pytest.approx(2.75)
    assert front["q75"] == pytest.approx(8.25) and front["n"] == 12
    assert "typ:terrace_row:climate:hot_humid" in profs
    assert "typ:terrace_row:region:south_asia" in profs
    # one temperate block is below the group minimum
    assert "typ:terrace_row:climate:temperate_oceanic" not in profs
    assert allp["source_mix"]["inferred_plots"] == 12
    assert allp["data_status_mix"] == {"provisional": 5}
    assert allp["examples"][0] == "a9:b0000"  # most confident first
    assert allp["courtyard_share"] == pytest.approx(0.6)  # blocks 1, 3 and 9


def test_cut_and_landlocked_plots_do_not_count() -> None:
    blocks, plots = rows()
    plots.append(plot(50, "terrace_row", "a0:b0000", cut_m=12.0))
    plots.append(plot(51, "terrace_row", "a0:b0000", landlocked=True))
    allp = next(p for p in build_profiles(blocks, plots) if p["id"] == "typ:terrace_row:all")
    assert allp["n_plots"] == 12


def test_opengen_and_cept_stay_separate() -> None:
    blocks, plots = rows()
    og = [
        {**block(100 + i, "terrace_row"), "precision": "coarse", "gap_median_m": 3.0}
        for i in range(40)
    ]
    ce = [
        {
            "id": "cept:x",
            "city": "Ahmedabad",
            "typology": "terrace_row",
            "climate_group": "hot_dry",
            "region": "south_asia",
            "setback_front_m": [0, 1.5],
            "coverage": [0.6, 0.9],
            "licence_refs": ["cept_portfolio"],
            "data_status": "provisional",
        }
    ]
    allp = next(
        p for p in build_profiles(blocks, plots, og, ce) if p["id"] == "typ:terrace_row:all"
    )
    assert allp["metrics"]["setback_front_m"]["n"] == 12  # no raster or CEPT setbacks mixed in
    assert allp["coarse_opengen"]["n_blocks"] == 40
    assert allp["coarse_opengen"]["precision"] == "coarse"
    assert allp["cept"]["ranges"]["setback_front_m"] == [0, 1.5]
    assert set(allp["licence_refs"]) == {"osm_overpass", "cept_portfolio"}


def test_cards_fit_sixty_tokens() -> None:
    blocks, plots = rows()
    for p in build_profiles(blocks, plots):
        assert estimate_tokens(p["card"]) <= CARD_MAX_TOKENS
        assert p["card"].startswith("terrace / row")


def test_profiles_are_deterministic(terrace_area) -> None:  # type: ignore[no-untyped-def]
    ex = extract_area(terrace_area)
    blocks = [{k: v for k, v in b.items() if k != "geometry_wkb"} for b in ex.blocks]
    plots = [{k: v for k, v in p.items() if k != "geometry_wkb"} for p in ex.plots]
    a = json.dumps(build_profiles(blocks, plots), sort_keys=True)
    b = json.dumps(build_profiles(list(reversed(blocks)), list(reversed(plots))), sort_keys=True)
    assert a == b


# ---------------------------------------------------------------------------------- query


def profiles_fixture() -> list[dict[str, object]]:
    blocks = [block(i, "terrace_row") for i in range(4)]
    blocks += [
        block(10 + i, "closed_perimeter_block", "temperate_oceanic", "europe") for i in range(4)
    ]
    blocks += [block(20 + i, "detached_pavilion", "hot_humid", "southeast_asia") for i in range(4)]
    plots = [plot(i, b["typology"], b["block_id"]) for i, b in enumerate(blocks)]  # type: ignore[misc]
    return build_profiles(blocks, plots)  # type: ignore[arg-type]


def test_context_parsing() -> None:
    ctx = parse_context("hot humid, dense, residential row houses in Mumbai")
    assert "hot_humid" in ctx.climates and "south_asia" in ctx.regions
    assert "terrace_row" in ctx.typologies and "high_density" in ctx.tags


def test_query_prefers_matching_climate_and_typology() -> None:
    result = query(profiles_fixture(), "hot humid, dense, residential", k=3)
    assert len(result.hits) == 3
    assert result.hits[0].profile["group"]["value"] in ("hot_humid", "south_asia", "southeast_asia")
    europe = query(profiles_fixture(), "temperate perimeter blocks in Amsterdam", k=1)
    assert europe.hits[0].profile["typology"] == "closed_perimeter_block"


def test_query_respects_token_budget_and_is_stable() -> None:
    profs = profiles_fixture()
    small = query(profs, "hot humid", k=10, budget_tokens=70)
    assert small.tokens <= 70 and len(small.cards) >= 1
    assert query(profs, "hot humid", k=3).ids == query(list(reversed(profs)), "hot humid", k=3).ids


# ---------------------------------------------------------------------------------- CEPT


def test_cept_missing_file_is_skipped(tmp_path: Path) -> None:
    assert cept.load(tmp_path / "none.jsonl") == ([], [])


def test_cept_records_are_validated_and_normalised(tmp_path: Path) -> None:
    good = {
        "id": "cept.ahd-pol",
        "typology": "courtyard_house",
        "subtype": "pol houses on a gated lane",
        "place": {"city": "Ahmedabad", "neighbourhood": "Khadia", "country": "India"},
        "climate": "BSh",
        "metrics": {
            "setback_front_m": 0,
            "coverage": [0.7, 0.9],
            "fsi": 2.0,
            "courtyard": "chowk per house",
        },
        "card": "Attached courtyard houses sharing party walls along a narrow pol lane.",
        "source": {"url": "https://portfolio.cept.ac.in/2023/M/fp/example"},
    }
    other = {**good, "id": "cept.other", "typology": "other"}
    bad_url = {**good, "id": "cept.bad-url", "source": {"url": "https://example.com/x"}}
    reversed_range = {**good, "id": "cept.reversed", "metrics": {"coverage": [0.9, 0.5]}}
    path = tmp_path / "cept.jsonl"
    rows = (good, other, bad_url, reversed_range)
    path.write_text("".join(json.dumps(r) + chr(10) for r in rows), encoding="utf-8")
    records, problems = cept.load(path)
    assert [r["id"] for r in records] == ["cept.ahd-pol", "cept.other"]
    rec = records[0]
    assert rec["typology"] == "courtyard_house" and rec["subtype"]
    assert rec["setback_front_m"] == [0.0, 0.0] and rec["far"] == [2.0, 2.0]
    assert rec["courtyard"] is True and rec["climate_group"] == "hot_dry"
    assert rec["region"] == "south_asia" and rec["licence_refs"] == ["cept_portfolio"]
    assert records[1]["typology"] is None  # kept, not profiled
    assert any("cept.bad-url" in p for p in problems)
    assert any("range reversed" in p for p in problems)
    profs = build_profiles([], [], [], records)
    assert [p["id"] for p in profs][:1] == ["typ:courtyard_house:all"]


def test_committed_cept_file_is_valid() -> None:
    records, problems = cept.load()
    if not cept.default_path().exists():
        pytest.skip("no CEPT file")
    assert problems == [] and len(records) >= 1


def test_cli_query_prints_cards_within_budget(tmp_path: Path) -> None:
    from pingala_common import cli
    from pingala_typology.store import write_jsonl
    from typer.testing import CliRunner

    write_jsonl(tmp_path / "profiles.jsonl", profiles_fixture())
    runner = CliRunner()
    out = runner.invoke(
        cli.app,
        [
            "typology",
            "query",
            "--context",
            "hot humid, dense, residential",
            "--k",
            "3",
            "--budget",
            "120",
            "--out",
            str(tmp_path),
        ],
    )
    assert out.exit_code == 0, out.output
    header, *cards = out.output.strip().splitlines()
    assert header.startswith("# climates=hot_humid")
    assert 1 <= len(cards) <= 3
    assert estimate_tokens("\n".join(cards)) <= 120
    listed = runner.invoke(cli.app, ["typology", "profiles", "--out", str(tmp_path)])
    assert listed.exit_code == 0 and "typ:terrace_row:all" in listed.output


def test_kernel_snapshot_keeps_all_and_climate_groups_with_provenance() -> None:
    from pingala_typology.profiles import kernel_snapshot, snapshot_json

    blocks, plots = rows()
    profs = build_profiles(blocks, plots)
    snap = kernel_snapshot(profs, {"built_at": "2026-09-21T00:00:00+00:00"})
    groups = snap["profiles"]["terrace_row"]
    assert set(groups) == {"all", "hot_humid"}  # regions are not exported
    assert groups["all"]["setback_front_m"] == [2.75, 5.5, 8.25]
    assert snap["built_at"].startswith("2026-09-21") and "osm_overpass" in snap["licence_refs"]
    text = snapshot_json(snap)
    assert "[2.75, 5.5, 8.25]" in text and json.loads(text) == snap
    assert (
        snapshot_json(kernel_snapshot(list(reversed(profs)), {"built_at": snap["built_at"]}))
        == text
    )
