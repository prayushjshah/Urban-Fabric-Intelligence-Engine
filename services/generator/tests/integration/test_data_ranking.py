"""W3 (audit row #23): options ranked against real distributions, weights from the brief.

The real places are a fixture library written to a temporary folder (tests never read the
analysed library, root ``conftest``): the loader, the level hierarchy, the positions, the
brief-derived weights and their provenance, and determinism are checked on it.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest
from pingala_generator import optimiser as opt
from pingala_generator.scoring import NO_DATA_METHOD, objectives, rank_key, score_option
from pingala_generator.scoring import reference as R
from pingala_generator.scoring.fidelity import Ask, asks_from_intent, score_ask
from pingala_generator.scoring.form import measure_form
from pingala_generator.scoring.ranking import brief_weights
from pingala_kernel import generate
from pingala_kernel.typology import site_lonlat
from pingala_schema import validate
from pingala_schema.factories import design_intent, fid, site_context

SEED = 5


def _metrics(sample_id: str, values: dict[str, float], conf: float = 1.0) -> list[dict]:
    return [
        {
            "subject_id": sample_id,
            "analysis_id": R.METRICS[k],
            "analysis_version": "0.1.0",
            "estimated": False,
            "confidence": conf,
            "scalar": v,
        }
        for k, v in values.items()
    ]


def write_library(root: Path, centre: tuple[float, float]) -> Path:
    """12 places: 6 in 'Testcity' at the site, 6 elsewhere; FSI 0.5..3.25, entropy 0.40..0.95."""
    index: dict[str, Any] = {"format": "pingala-library/0.1", "samples": {}}
    layers: dict[str, Any] = {"samples": {}}
    for i in range(12):
        key = f"place-{i:02d}"
        local = i % 2 == 0
        lon, lat = (centre[0] + 0.01 * i, centre[1]) if local else (10.0 + i, 50.0)
        sid = str(fid(f"sample:{key}"))
        d = root / "samples" / key
        d.mkdir(parents=True)
        values = {
            "fsi": 0.5 + 0.25 * i,
            "coverage": 0.2 + 0.04 * i,
            "intersection_density": 40.0 + 20 * i,
            "block_area_m2": 12_000.0 - 900 * i,
            "open_share": 0.02 + 0.02 * i,
            "orientation_entropy": 0.40 + 0.05 * i,
            "height_mean_m": 6.0 + 3 * i,
            "height_max_m": 12.0 + 8 * i,
            "height_std_m": 1.0 + 0.5 * i,
        }
        (d / "metrics.json").write_text(json.dumps(_metrics(sid, values)), "utf-8")
        (d / "knowledge.json").write_text(
            json.dumps(
                {
                    "city": "Testcity" if local else f"Elsewhere {i}",
                    "region": "south_asia" if local else "europe",
                    "climate_zone": "Aw" if local else "Cfb",
                }
            ),
            "utf-8",
        )
        index["samples"][key] = {
            "sample_id": sid,
            "dir": f"samples/{key}",
            "bbox_wgs84": [lon - 0.002, lat - 0.002, lon + 0.002, lat + 0.002],
        }
        layers["samples"][key] = {"length_m": {"local": 1000.0, "pedestrian": 50.0 * i}}
    (root / "index.json").write_text(json.dumps(index), "utf-8")
    (root / "layer_stats.json").write_text(json.dumps(layers), "utf-8")
    return root


@pytest.fixture(scope="module")
def gs01() -> tuple[dict[str, Any], dict[str, Any]]:
    return design_intent("GS-01", "confirmed"), site_context("GS-01")


@pytest.fixture(scope="module")
def places(
    tmp_path_factory: pytest.TempPathFactory, gs01: tuple[dict[str, Any], dict[str, Any]]
) -> tuple[R.Place, ...]:
    centre = site_lonlat(gs01[1])
    assert centre is not None
    root = write_library(tmp_path_factory.mktemp("library"), centre)
    return R.places_from_library(root)


@pytest.fixture(scope="module")
def variant(gs01: tuple[dict[str, Any], dict[str, Any]]) -> dict[str, Any]:
    intent, site = gs01
    return generate(intent, site, SEED)


def with_signals(intent: dict[str, Any], **signals: Any) -> dict[str, Any]:
    out = copy.deepcopy(intent)
    out["brief_reading"] = {
        "brief_id": str(fid("brief:w3-test")),
        "signals": signals,
        "reader": "rules:brief-reader-v1",
    }
    return out


# ------------------------------------------------------------------------------ distributions


def test_weighted_ecdf_positions_and_typicality() -> None:
    d = R.Distribution("fsi", (1.0, 2.0, 3.0, 4.0), (1.0, 1.0, 1.0, 1.0), "global", "all")
    assert d.position(0.5) == 0.0 and d.position(5.0) == 1.0
    assert d.position(1.0) == pytest.approx(0.125)
    assert d.position(2.5) == pytest.approx(0.5)
    assert d.typicality(2.5) == pytest.approx(1.0) and d.typicality(9.0) == 0.0
    # an estimated value weighs less: the position moves towards the reliable ones
    w = R.Distribution("fsi", (1.0, 2.0, 3.0, 4.0), (1.0, 1.0, 1.0, 0.1), "global", "all")
    assert w.position(3.0) > d.position(3.0)
    assert d.quantile(0.5) == 2.0 and d.ref()["n"] == 4


def test_loader_reads_places_and_the_level_hierarchy(
    places: tuple[R.Place, ...], gs01: tuple[dict[str, Any], dict[str, Any]]
) -> None:
    assert len(places) == 12
    assert places[2].values["pedestrian_share"] == (pytest.approx(0.1 / 1.1), 1.0)
    ref = R.locate(places, gs01[1])
    assert ref.city == "Testcity" and ref.region == "south_asia"
    assert "nearest library place" in ref.located_by
    fsi = ref.distribution("fsi")
    assert fsi is not None and fsi.level == "local" and fsi.n == 6
    assert set(fsi.places) == {f"place-{i:02d}" for i in range(0, 12, 2)}
    assert ref.distribution("fsi", global_only=True).n == 12  # type: ignore[union-attr]
    # fewer than MIN_PLACES in the city: the region, then all places
    few = R.Reference(places[:7], city="Testcity", region="nowhere")
    assert few.distribution("fsi").level == "global"  # type: ignore[union-attr]


# ------------------------------------------------------------------------------ ranking


def test_objectives_are_positions_among_comparable_places(
    places: tuple[R.Place, ...], gs01: Any, variant: dict[str, Any]
) -> None:
    intent, site = gs01
    ref = R.locate(places, site)
    scored = score_option(copy.deepcopy(variant), intent, site, reference=ref)
    ranking = scored["ranking"]
    form = measure_form(variant)
    fsi = ref.distribution("fsi")
    assert fsi is not None
    # RFC-0018: yield is closeness to the intent's FSI target; the position is kept as a fact
    goal = float(intent["massing"]["fsi_target"]["value"])
    assert scored["scores"]["yield"] == pytest.approx(
        max(0.0, 1 - abs(form["fsi"] - goal) / goal), abs=1e-3
    )
    assert ranking["detail"]["yield"]["position"] == pytest.approx(
        fsi.position(form["fsi"]), abs=1e-3
    )
    assert ranking["detail"]["yield"]["data"]["level"] == "local"
    assert ranking["detail"]["yield"]["data"]["n"] == 6
    walk = ranking["detail"]["walkability"]["position"]
    expected = (walk["intersection_density"] + 1 - walk["block_area_m2"]) / 2
    assert scored["scores"]["walkability"] == pytest.approx(expected, abs=1e-3)
    # the objective vector is the data-positioned objectives that apply
    assert objectives(scored) == tuple(ranking["scores"][k] for k in ranking["objectives"])
    assert ranking["overall"] == pytest.approx(
        sum(ranking["weights"][k]["weight"] * ranking["scores"][k] for k in ranking["objectives"]),
        abs=1e-3,
    )
    # a design closer to the FSI target scores higher (RFC-0018)
    closer = copy.deepcopy(variant)
    closer["metrics"]["fsi_achieved"] = (form["fsi"] + goal) / 2
    if abs(form["fsi"] - goal) > 1e-3:
        assert (
            score_option(closer, intent, site, reference=ref)["scores"]["yield"]
            > scored["scores"]["yield"]
        )


def test_weights_come_from_the_brief_with_provenance(gs01: Any) -> None:
    intent, _ = gs01
    silent = brief_weights(with_signals(intent), [], ["yield", "walkability", "open_space"])
    assert {w["source"] for w in silent.values()} == {"default"}
    assert [w["weight"] for w in silent.values()] == [pytest.approx(1 / 3, abs=1e-3)] * 3
    asked = with_signals(intent, car_access="none", green=True, style_keywords=["market"])
    asks = [Ask("cars", "car_free", "pedestrian_share", why="car-free")]
    w = brief_weights(asked, asks, ["yield", "character_match", "walkability", "open_space"])
    assert w["walkability"]["source"] == "brief"
    assert "car access none" in w["walkability"]["because"]
    assert "'market'" in w["walkability"]["because"]
    assert w["open_space"]["because"] == ["green"]
    assert w["yield"]["source"] == "default"
    assert w["character_match"]["because"] == ["car-free"]
    assert w["walkability"]["weight"] > w["yield"]["weight"]
    assert sum(x["weight"] for x in w.values()) == pytest.approx(1.0, abs=1e-3)


def test_no_library_is_flagged_and_keeps_the_pre_w3_scores(gs01: Any, variant: Any) -> None:
    intent, site = gs01
    scored = score_option(copy.deepcopy(variant), intent, site)  # tests: no library
    assert scored["ranking"]["method"] == NO_DATA_METHOD
    assert "no data" in scored["ranking"]["note"]


# ------------------------------------------------------------------------------ fidelity


def test_organic_brief_on_a_grid_scores_low(places: tuple[R.Place, ...], gs01: Any) -> None:
    _, site = gs01
    ref = R.locate(places, site)
    asks = asks_from_intent(with_signals({}, style_keywords=["medieval"]), site)
    organic = next(a for a in asks if a.topic == "street_pattern")
    grid = {"orientation_entropy": 0.39}  # a perfect grid: ln 4 / ln 36
    winding = {"orientation_entropy": 0.93}
    assert score_ask(organic, grid, ref)["score"] == 0.0
    assert score_ask(organic, winding, ref)["score"] > 0.9
    assert score_ask(organic, grid, ref)["data"]["level"] == "global"


def test_towers_brief_without_towers_scores_low(places: tuple[R.Place, ...], gs01: Any) -> None:
    _, site = gs01
    ref = R.locate(places, site)
    asks = asks_from_intent(with_signals({}, style_keywords=["high-rise"]), site)
    towers = next(a for a in asks if a.topic == "typology")
    height = next(a for a in asks if a.topic == "height_level")
    assert score_ask(towers, {"tower_share": 0.0}, ref)["score"] == 0.0
    assert score_ask(towers, {"tower_share": 0.9}, ref)["score"] == 0.9
    assert score_ask(height, {"height_max_m": 10.0}, ref)["score"] == 0.0  # below every place


# ------------------------------------------------------------------------------ determinism


def test_option_study_ranks_on_data_deterministically(
    places: tuple[R.Place, ...], gs01: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    intent, site = gs01
    intent = with_signals(intent, car_access="limited", style_keywords=["organic"])
    monkeypatch.setattr(R, "default_places", lambda: places)
    runs = []
    for _ in range(2):
        ranked, variants = opt.Optimiser(intent, site, 3, 11, generations=0).run()
        runs.append([(c.variant_id, variants[c.variant_id]["scores"]["overall"]) for c in ranked])
        for c in ranked:
            v = variants[c.variant_id]
            validate("DesignVariant", v)
            ranking = v["metrics"]["block_metrics"]["ranking"]
            assert ranking["method"] == "data-positioned-v1"
            assert v["metrics"]["block_metrics"]["character_match_method"] == (
                "brief-fidelity-on-measured-form"
            )
            assert c.objectives == tuple(ranking["scores"][k] for k in ranking["objectives"])
            card = opt.summary(v)  # the option cards read the same fields as before
            assert card["scores"]["overall"] == v["scores"]["overall"]
            assert set(card) >= {"variant_id", "label", "scores", "passed", "front"}
    assert runs[0] == runs[1]
    overall = [o for _, o in runs[0]]
    assert overall == sorted(overall, reverse=True)


def test_a_place_with_no_walking_network_is_left_out_of_the_pedestrian_reference(
    tmp_path: Path,
) -> None:
    """RFC-0021: a blank is not a zero. A place with no pedestrian street *and* no walking network
    mapped carries no pedestrian measurement, so designs are not ranked against its 0%."""
    root = tmp_path / "library"
    (root / "samples").mkdir(parents=True)
    index: dict[str, Any] = {"samples": {}}
    layers: dict[str, Any] = {"samples": {}}
    # ten well-surveyed places with a pedestrian share, two whose footways were never mapped
    walk = [1300.0, 1200.0, 1100.0, 1000.0, 900.0, 800.0, 700.0, 600.0, 500.0, 400.0, 2.0, 1.0]
    ped = [300.0, 260.0, 220.0, 200.0, 170.0, 150.0, 120.0, 90.0, 60.0, 30.0, 0.0, 0.0]
    surveyed = [f"p{i}" for i in range(10)]
    for i, (w, p) in enumerate(zip(walk, ped, strict=True)):
        key = f"p{i}"
        sid = fid(f"sample:{key}")
        d = root / "samples" / key
        d.mkdir()
        (d / "metrics.json").write_text(
            json.dumps(_metrics(sid, {"fsi": 1.0 + 0.1 * i})), "utf-8"
        )
        (d / "knowledge.json").write_text(
            json.dumps({"city": f"C{i}", "region": "europe", "climate_zone": "Cfb"}), "utf-8"
        )
        index["samples"][key] = {"sample_id": sid, "dir": f"samples/{key}"}
        layers["samples"][key] = {
            "length_m": {"local": 1000.0, "pedestrian": p},
            "walk_m": w,
        }
    (root / "index.json").write_text(json.dumps(index), "utf-8")
    (root / "layer_stats.json").write_text(json.dumps(layers), "utf-8")
    got = R.places_from_library(root)
    assert [p.key for p in got if R.PEDESTRIAN in p.values] == surveyed
    # without walk_m the statistics cannot say, so nothing is dropped (old files keep working)
    for stats in layers["samples"].values():
        stats.pop("walk_m")
    (root / "layer_stats.json").write_text(json.dumps(layers), "utf-8")
    again = R.places_from_library(root)
    assert len([p for p in again if R.PEDESTRIAN in p.values]) == 12


def test_an_option_with_no_building_is_never_the_headline() -> None:
    """RFC-0021: a design that placed nothing breaks no rule precisely because it built nothing,
    so compliance alone would rank it first. It is ordered last instead."""
    empty = {
        "scores": {"overall": 0.99},
        "passed": True,
        "violations": 0,
        "has_buildings": False,
    }
    real = {"scores": {"overall": 0.41}, "passed": True, "violations": 0, "has_buildings": True}
    assert rank_key(real, 1) < rank_key(empty, 1)
    # an option that does not say (an older variant) is taken at face value, as before
    legacy = {"scores": {"overall": 0.41}, "passed": True, "violations": 0}
    assert rank_key(legacy, 1) == rank_key(real, 1)
