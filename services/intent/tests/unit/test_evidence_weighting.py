"""RFC-0021: a blank is not a zero, evidence is weighted, and comparable places beat a global
quantile.

Everything here runs on committed fixtures: no library on disk, no typology dataset, no model.
"""

from __future__ import annotations

from typing import Any

import pytest
from pingala_intent import evidence, place_form, retrieval
from pingala_intent.estimate import DataContext, Estimator, SiteWhere
from pingala_intent.layer_stats import (
    WALK_COVERAGE_Q,
    parse_layer_stats,
    sample_stats,
    walk_coverage_floor,
)
from pingala_knowledge.store import SampleRecord

# ------------------------------------------------------------------ measured zero vs not mapped


def _sample(key: str, *, ped_m: float, car_m: float, walk_m: float) -> dict[str, Any]:
    return {
        "sample_id": f"s:{key}",
        "city": "Testville",
        "region": "europe",
        "climate_zone": "Cfb",
        "length_m": {"arterial": 0.0, "collector": 0.0, "local": car_m, "lane": 0.0,
                     "pedestrian": ped_m},
        "walk_m": walk_m,
        "oneway_m": 0.0,
        "cycleway_m": 0.0,
        "open_space_features": 3,
        "green_share": 0.1,
        "widths": {},
        "splits": {},
    }


def _stats(rows: dict[str, dict[str, Any]]) -> Any:
    return parse_layer_stats({"samples": rows, "source": "fixture"})


def test_a_place_with_no_walking_network_reports_not_mapped_not_zero() -> None:
    """Two places have no pedestrian street. The one whose footways are mapped measured a zero;
    the one whose walking network was never surveyed has a blank, and says so."""
    rows = {
        "surveyed": _sample("surveyed", ped_m=0.0, car_m=1000.0, walk_m=900.0),
        "unsurveyed": _sample("unsurveyed", ped_m=0.0, car_m=1000.0, walk_m=5.0),
        "has-some": _sample("has-some", ped_m=120.0, car_m=1000.0, walk_m=5.0),
        "busy": _sample("busy", ped_m=300.0, car_m=1000.0, walk_m=1500.0),
        # enough places for the library's own walk-to-car quartile to mean something
        **{
            f"other{i}": _sample(f"other{i}", ped_m=10.0, car_m=1000.0, walk_m=600.0 + i)
            for i in range(6)
        },
    }
    stats = _stats(rows)
    assert stats.samples["surveyed"].share("pedestrian") == 0.0
    assert stats.samples["unsurveyed"].share("pedestrian") is None
    # a positive measurement is evidence in itself, however thin the footway mapping
    assert stats.samples["has-some"].share("pedestrian") == pytest.approx(120 / 1120)
    assert stats.not_mapped("pedestrian") == 1


def test_the_coverage_floor_is_read_off_the_library_not_typed_in() -> None:
    rows = {
        f"p{i}": _sample(f"p{i}", ped_m=0.0, car_m=1000.0, walk_m=float(i) * 100.0)
        for i in range(8)
    }
    stats = _stats(rows)
    ratios = sorted(s.walk_coverage for s in stats.samples.values())
    floor = walk_coverage_floor(stats.samples.values())
    assert floor == ratios[int(WALK_COVERAGE_Q * (len(ratios) - 1))]
    # places below the floor are the ones left out
    assert [k for k, s in stats.samples.items() if not s.ped_measured] == ["p0"]


def test_too_few_ratios_keeps_every_place_measured() -> None:
    rows = {"a": _sample("a", ped_m=0.0, car_m=100.0, walk_m=0.0)}
    stats = _stats(rows)
    assert walk_coverage_floor(stats.samples.values()) == 0.0
    assert stats.samples["a"].share("pedestrian") == 0.0


def test_the_pedestrian_share_is_also_offered_over_the_fine_network() -> None:
    """A site builds local streets, lanes and walkways: an arterial in the tile is not its scale."""
    row = _sample("mixed", ped_m=100.0, car_m=400.0, walk_m=500.0)
    row["length_m"]["arterial"] = 500.0
    stats = _stats({"mixed": row})
    s = stats.samples["mixed"]
    assert s.share("pedestrian") == pytest.approx(100 / 1000)
    assert s.share("pedestrian_fine") == pytest.approx(100 / 500)


def test_green_share_is_none_when_no_open_space_was_surveyed() -> None:
    layers = {"area_ha": 10.0, "streets": [], "open_space": [], "buildings": []}
    assert sample_stats(layers)["green_share"] is None
    ring = [[0.0, 0.0], [50.0, 0.0], [50.0, 50.0], [0.0, 50.0], [0.0, 0.0]]
    mapped = {
        "area_ha": 10.0,
        "streets": [],
        "buildings": [],
        "open_space": [{"kind": "amenity=parking", "geometry": {"type": "Polygon",
                                                               "coordinates": [ring]}}],
    }
    # open space was surveyed and none of it is green: a measured zero
    assert sample_stats(mapped)["green_share"] == 0.0


def test_the_walking_network_counts_ways_that_carry_no_cars() -> None:
    line = {"type": "LineString", "coordinates": [[0.0, 0.0], [100.0, 0.0]]}
    layers = {
        "area_ha": 10.0,
        "open_space": [],
        "buildings": [],
        "streets": [
            {"class": "footway", "geometry": line},
            {"class": "steps", "geometry": line},
            {"class": "residential", "geometry": line},
        ],
    }
    got = sample_stats(layers)
    assert got["walk_m"] == pytest.approx(200.0)
    assert got["length_m"]["local"] == pytest.approx(100.0)


# ------------------------------------------------------------------ the weight


def _record(key: str, *, buildings: int | None, estimated: bool, version: str = "0.2.0",
            status: str = "verified", built: str = "2026-09-01T00:00:00+00:00") -> SampleRecord:
    desc = f"A place ({buildings:,} buildings, 50% with measured heights)." if buildings else "A."
    return SampleRecord(
        id=f"id:{key}",
        key=key,
        name=f"City - {key}",
        city="City",
        country="ES",
        region="europe",
        climate_zone="Csa",
        style_tags=(),
        era_tags=(),
        description=desc,
        licences=(),
        vectors_provenance="analysed",
        metadata={
            "metrics": [
                {"analysis_id": "form.fsi", "scalar": 2.0, "confidence": 1.0,
                 "estimated": estimated, "analysis_version": version}
            ],
            "data_status": status,
            "built_at": built,
        },
    )


def test_a_measured_value_outweighs_a_modelled_one_of_the_same_confidence() -> None:
    measured = _record("m", buildings=300, estimated=False)
    modelled = _record("x", buildings=300, estimated=True)
    wm = evidence.metric_weight(measured, "form.fsi", 1.0)
    wx = evidence.metric_weight(modelled, "form.fsi", 1.0)
    assert wm == pytest.approx(1.0)
    assert wx == pytest.approx(evidence.MODELLED)
    assert wm > wx


def test_a_thin_sample_counts_less_but_still_counts() -> None:
    big = evidence.metric_weight(_record("b", buildings=900, estimated=False), "form.fsi", 1.0)
    small = evidence.metric_weight(_record("s", buildings=12, estimated=False), "form.fsi", 1.0)
    assert big > small >= evidence.THIN
    assert evidence.size(None) == 1.0  # unknown is neither rewarded nor punished


def test_a_stale_analysis_counts_less_until_the_library_is_reindexed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import pingala_knowledge.headline as headline

    monkeypatch.setattr(headline, "registry_version", lambda aid: "0.3.0")
    current = _record("c", buildings=300, estimated=False, version="0.3.0")
    stale = _record("s", buildings=300, estimated=False, version="0.2.0")
    assert evidence.currency(current, "form.fsi") == 1.0
    assert evidence.currency(stale, "form.fsi") == evidence.STALE


def test_the_attestation_gives_full_trust_and_later_data_is_provisional_again() -> None:
    attested = _record("a", buildings=300, estimated=False, status="provisional",
                       built="2026-09-01T00:00:00+00:00")
    later = _record("l", buildings=300, estimated=False, status="provisional",
                    built="2026-10-01T00:00:00+00:00")
    assert evidence.trust(attested) == 1.0
    assert evidence.trust(later) == evidence.PROVISIONAL_TRUST


def test_no_evidence_gets_no_weight_so_the_caller_leaves_the_place_out() -> None:
    record = _record("z", buildings=300, estimated=False)
    assert evidence.metric_weight(record, "form.fsi", 0.0) == 0.0


def test_the_weighting_is_written_into_provenance_with_the_gap() -> None:
    ref = evidence.weights_ref([("a", 0.8), ("b", 0.4)], not_mapped=3)
    assert ref["factors"] == ["trust", "measure", "size", "currency"]
    assert ref["attestation"]["source"] == "owner_attestation"
    assert ref["n_weighted"] == 2 and ref["not_mapped"] == 3
    assert ref["places"][0] == {"sample_id": "a", "weight": 0.8}
    assert ref["rule"].endswith("data-weighting/README.md")


# ------------------------------------------------------------------ retrieval


def test_comparable_places_put_the_site_s_own_city_first_and_are_deterministic() -> None:
    here = _record("here", buildings=300, estimated=False)
    region = _record("region", buildings=300, estimated=False)
    object.__setattr__(region, "city", "Elsewhere")
    far = _record("far", buildings=300, estimated=False)
    object.__setattr__(far, "city", "Faraway")
    object.__setattr__(far, "region", "east_asia")
    object.__setattr__(far, "climate_zone", "Dwa")
    site = SiteWhere(city="City", region="europe", climate_group="temperate", how="test")
    pool = retrieval.comparables([far, region, here], None, "", site)
    assert [c.record.key for c in pool] == ["here", "region", "far"]
    assert pool[0].context == retrieval.SAME_CITY
    assert pool[1].context == retrieval.SAME_REGION
    assert retrieval.comparables([far, region, here], None, "", site) == pool


def test_a_place_that_measured_nothing_is_counted_not_zeroed() -> None:
    pool = [
        retrieval.Comparable(_record("a", buildings=300, estimated=False), 1.0, 1.0, 0.5),
        retrieval.Comparable(_record("b", buildings=300, estimated=False), 0.5, 1.0, 0.5),
    ]
    obs, blank = retrieval.pool_values(pool, lambda r: 0.3 if r.key == "a" else None)
    assert obs == [(0.3, 1.0, "id:a")]
    assert blank == 1
    assert "did not measure it" in retrieval.describe(pool, len(obs), blank)


def test_a_pool_statistic_needs_enough_measurements_before_it_is_used() -> None:
    records = [_record(f"p{i}", buildings=300, estimated=False) for i in range(retrieval.POOL_K)]
    site = SiteWhere(city="City", region="europe", climate_group="temperate", how="test")
    pool = retrieval.comparables(records, None, "", site)
    est = Estimator(DataContext(library=records, comparables=pool, site=site))
    thin = est.comparable_stat("Floor space index", 0.5, analysis_id="missing.metric")
    assert thin is None
    got = est.comparable_stat("Floor space index", 0.5, analysis_id="form.fsi")
    assert got is not None
    assert got.value == pytest.approx(2.0)
    assert got.n == retrieval.POOL_K
    assert got.weighting is not None and got.weighting["n_weighted"] == retrieval.POOL_K


# ------------------------------------------------------------------ a place's own blocks


def _block(**kw: Any) -> dict[str, Any]:
    row = {
        "area_id": "A1",
        "area_key": "testville-centre-abc123",
        "area_name": "Testville - Centre",
        "typology": "closed_perimeter_block",
        "typology_confidence": 1.0,
        "area_m2": 6000.0,
        "elongation": 1.4,
        "coverage": 0.6,
        "height_median_m": 18.0,
        "height_max_m": 22.0,
        "height_measured_share": 0.5,
        "sliver": False,
    }
    row.update(kw)
    return row


def test_a_place_s_typology_mix_comes_from_its_own_labelled_blocks() -> None:
    rows = [_block() for _ in range(7)] + [
        _block(typology="terrace_row", area_m2=2000.0),
        _block(typology="open_or_undeveloped", area_m2=50000.0),
    ]
    index = place_form.build(rows)
    form = index["A1"]
    assert form.dominant is not None and form.dominant[0] == "closed_perimeter_block"
    # the undeveloped block is not a building type and is kept out of the mix
    assert "open_or_undeveloped" not in form.typology_mix
    assert form.open_block_share == pytest.approx(1 / 9, abs=1e-3)
    assert sum(form.typology_mix.values()) == pytest.approx(1.0)
    assert form.n_blocks == 8


def test_slivers_do_not_drag_a_place_s_grain_down() -> None:
    rows = [_block(area_m2=6000.0) for _ in range(6)] + [
        _block(area_m2=80.0, sliver=True) for _ in range(6)
    ]
    form = place_form.build(rows)["A1"]
    assert form.block_area_m2 == pytest.approx(6000.0)
    assert form.n_blocks == 6


def test_a_place_with_too_few_labelled_blocks_has_no_entry() -> None:
    assert place_form.build([_block() for _ in range(place_form.MIN_BLOCKS - 1)]) == {}


def test_a_pooled_mix_weights_each_place() -> None:
    a = place_form.build([_block() for _ in range(6)])["A1"]
    b = place_form.build(
        [_block(area_id="A2", typology="terrace_row") for _ in range(6)]
    )["A2"]
    mix = place_form.pooled_mix([(a, 1.0), (b, 0.25)])
    assert list(mix) == ["closed_perimeter_block", "terrace_row"]
    assert mix["closed_perimeter_block"] == pytest.approx(0.8)


def test_a_missing_typology_dataset_is_said_not_invented(tmp_path: Any) -> None:
    forms = place_form.load(tmp_path)
    assert forms is place_form.EMPTY
    assert forms.of("A1") is None
