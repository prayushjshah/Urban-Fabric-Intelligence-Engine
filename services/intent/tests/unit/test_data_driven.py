"""W1 guard: brief + precedents -> DesignIntent numbers come from data, never presets.

Against the committed fixture library (36 places with their real measured metrics and layer
statistics) and typology profile subset (``tests/conftest.py``):

1. For 13 briefs (the three demo briefs and ten varied ones), on a Mumbai site and on a site with
   no known location, no W1 parameter carries ``default`` or ``precedent`` (preset) provenance:
   every one is ``data`` (with a valid RFC-0014 ``data_ref``), the brief (``user``) or the code.
2. Three different precedents (Patan, Mumbai Fort, Amsterdam Canal Ring: the audit showed them
   giving near-identical numbers) now give measurably different parameters.
3. The hierarchy: precedents -> local -> region -> global, and "not considered: no data" only when
   no level has data.
4. "Why?" reads the provenance: the note, the level and the range; a code cap keeps what the data
   suggested.
"""

from __future__ import annotations

import json
import math
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from pingala_codepacks import evaluate
from pingala_intent import app
from pingala_intent.app import retrieve
from pingala_intent.builder import Builder, Precedent, data_context
from pingala_intent.conflicts import apply_limits, collect_limits
from pingala_intent.estimate import (
    NOT_CONSIDERED,
    DataContext,
    Estimator,
    locate_site,
    seeded_unit,
    site_lonlat,
    utm_to_wgs84,
    weighted_quantiles,
)
from pingala_intent.layer_stats import (
    STATS_FILE,
    LayerStats,
    load_layer_stats,
    sample_stats,
)
from pingala_intent.mock import explain
from pingala_intent.signals import read_brief_rules
from pingala_knowledge.store import Filters
from pingala_schema import iter_errors, validate
from pingala_schema.factories import fid
from pingala_schema.invariants import check_provenance_weights

BRIEFS = {
    "A": "medieval European city, modern twist, cars",
    "B": (
        "Dense tower district, 40-storey residential towers on a strict grid, big central park, "
        "no cars, lots of trees"
    ),
    "C": (
        "Low-rise courtyard housing, three floors maximum, narrow shaded lanes, pedestrian only, "
        "markets on every corner"
    ),
    "walkable": "A walkable neighbourhood with shops and homes",
    "bazaar": "A dense bazaar district near the metro with arcades",
    "barcelona": "six-storey perimeter blocks like Barcelona",
    "fsi": "FSI 2.5 housing with 30% green space",
    "garden": "a green garden suburb with detached houses and cycling",
    "waterfront": "mid-rise mixed-use waterfront with a promenade",
    "tod": "transit oriented development around a new metro station, 12 storey mixed-use",
    "pols": "heritage pol houses with courtyards like Ahmedabad",
    "grid": "a strict grid of mid-rise apartment blocks",
    "plain": "something nice",
}
#: The W1 parameters (audit rows #2-#9, #12, #13): every one must come from data, the brief or
#: the code. Parking supply is not in the list: no dataset measures it (reported as no data).
W1_PARAMS = (
    *(f"/network/row_width_by_level/{lv}" for lv in ("arterial", "collector", "local", "lane")),
    "/network/row_width_by_level/pedestrian",
    *(f"/network/carriageway_split/{lv}" for lv in ("arterial", "collector", "local")),
    "/network/intersection_spacing",
    "/network/block_perimeter_max",
    "/network/organicness",
    "/network/hierarchy_levels",
    "/mobility/one_way_ratio",
    "/mobility/pedestrian_only_share",
    "/blocks/size_min",
    "/blocks/size_max",
    "/blocks/shape_irregularity",
    "/blocks/parcel_frontage",
    "/blocks/parcel_depth",
    "/blocks/courtyard_presence",
    "/blocks/grain",
    "/massing/fsi_target",
    "/massing/ground_coverage",
    "/massing/height_min",
    "/massing/height_mean",
    "/massing/height_max",
    "/massing/height_variance",
    "/massing/height_field_type",
    "/massing/building_depth",
    "/street_edge/wall_continuity",
    "/street_edge/setback",
    "/street_edge/hw_ratio",
    "/open_space/ratio",
    "/open_space/tree_cover_target",
)
#: A Mumbai site (UTM 43N, a few hundred metres across) and a site whose place is unknown.
MUMBAI_SITE: dict[str, Any] = {
    "crs": "EPSG:32643",
    "boundary": {
        "type": "Polygon",
        "coordinates": [
            [[272600, 2115300], [272950, 2115300], [272950, 2115650], [272600, 2115300]]
        ],
    },
    "code_pack": {"id": "dcpr", "version": "2034"},
}
NOWHERE_SITE: dict[str, Any] = {
    "crs": "EPSG:3857",
    "boundary": {"type": "Polygon", "coordinates": [[[0, 0], [300, 0], [300, 300], [0, 0]]]},
}


def node(intent: dict[str, Any], pointer: str) -> dict[str, Any]:
    out: Any = intent
    for part in pointer.strip("/").split("/"):
        out = out[part]
    return dict(out)


def build(
    brief: str,
    site: dict[str, Any] | None = MUMBAI_SITE,
    *,
    precedents: list[Precedent] | None = None,
    brief_id: str | None = None,
) -> tuple[dict[str, Any], DataContext]:
    signals = read_brief_rules(brief)
    store = app.knowledge_store()
    chosen = retrieve(store, brief, signals) if precedents is None else precedents
    data = data_context(chosen, signals, store=store, brief_text=brief, site_context=site)
    intent = Builder(chosen, signals, None, data=data).build(
        project_id=fid("p"),
        brief_id=brief_id or fid(f"brief:{brief}"),
        site_context_id=fid("s"),
        model_id="rules:test",
    )
    assert [
        f"{list(e.absolute_path)}: {e.message}" for e in iter_errors("DesignIntent", intent)
    ] == []
    check_provenance_weights(intent)
    return intent, data


def only(key: str) -> list[Precedent]:
    store = app.knowledge_store()
    record = store.get(fid(f"sample:{key}"))
    assert record is not None, key
    return [Precedent(record.id, record.name, 1.0, 1.0, tuple(record.style_tags), record)]


# ------------------------------------------------------------------------------ 1. the guard


@pytest.mark.parametrize("site", [MUMBAI_SITE, NOWHERE_SITE], ids=["mumbai", "unknown-place"])
@pytest.mark.parametrize("key", sorted(BRIEFS))
def test_no_preset_or_default_where_data_exists(key: str, site: dict[str, Any]) -> None:
    intent, data = build(BRIEFS[key], site)
    assert data.has_data
    offenders = []
    for pointer in W1_PARAMS:
        prov = node(intent, pointer)["provenance"]
        if prov["source"] not in ("data", "user", "code"):
            offenders.append(f"{pointer}: {prov['source']} ({prov.get('note', '')})")
        if prov["source"] == "data":
            validate("DataRef", prov["data_ref"])
            assert prov["data_ref"]["n"] >= 1 and prov.get("note"), pointer
    assert offenders == [], offenders
    # the archetype presets are gone as a source anywhere in the intent
    assert '"source": "precedent"' not in json.dumps(intent)


def test_levels_follow_the_site() -> None:
    mumbai, _ = build(BRIEFS["walkable"], MUMBAI_SITE)
    nowhere, _ = build(BRIEFS["walkable"], NOWHERE_SITE)
    levels = {node(mumbai, p)["provenance"].get("data_ref", {}).get("level") for p in W1_PARAMS}
    assert {"local", "region"} & levels  # Mumbai streets / south-asian typology profiles
    for pointer in W1_PARAMS:  # no place known: nothing can be local or regional
        ref = node(nowhere, pointer)["provenance"].get("data_ref")
        assert ref is None or ref["level"] == "global", pointer
    assert any("Mumbai" in a for a in mumbai["assumptions"])


# ------------------------------------------------------------------------ 2. precedents matter

COMPARED = (
    "/massing/fsi_target",
    "/massing/height_mean",
    "/massing/ground_coverage",
    "/network/organicness",
    "/network/intersection_spacing",
    "/blocks/size_max",
    "/open_space/ratio",
)


def _differs(a: float, b: float, rel: float = 0.1) -> bool:
    return abs(a - b) > rel * max(abs(a), abs(b), 1e-9)


def test_three_precedents_give_measurably_different_parameters() -> None:
    """The audit's example: Patan, Mumbai Fort and Amsterdam gave FSI 2.45, plots 11.6 x 22.4 m
    whichever led. Now each one's measurements set its own numbers."""
    keys = ("dh-lalitpur-patan-durbar-and-bahals", "mumbai-fort", "dh-amsterdam-canal-ring")
    # RFC-0018: the precedents set the density when the brief names a character ("fine-grain");
    # a brief naming none takes it from the surroundings and local data instead
    brief = "A walkable fine-grain neighbourhood with shops and homes"
    intents = {k: build(brief, precedents=only(k), brief_id=fid("brief:same"))[0] for k in keys}
    values = {k: [node(i, p)["value"] for p in COMPARED] for k, i in intents.items()}
    for i, a in enumerate(keys):
        for b in keys[i + 1 :]:
            differing = [
                p for p, x, y in zip(COMPARED, values[a], values[b], strict=True) if _differs(x, y)
            ]
            assert len(differing) >= 4, (a, b, differing)
    # the typology behind plot numbers follows the precedent too
    typologies = {k: build(brief, precedents=only(k))[1].typology for k in keys}
    assert len(set(typologies.values())) >= 2, typologies


def test_the_demo_briefs_differ_where_they_should() -> None:
    a, b, c = (build(BRIEFS[k])[0] for k in "ABC")
    h = lambda i: node(i, "/massing/height_mean")["value"]  # noqa: E731
    assert h(b) > h(a) > h(c)
    assert node(b, "/massing/fsi_target")["value"] > node(c, "/massing/fsi_target")["value"]
    assert node(a, "/network/organicness")["value"] > node(b, "/network/organicness")["value"]
    assert (
        node(c, "/network/intersection_spacing")["value"]
        < node(b, "/network/intersection_spacing")["value"]
    )


# ---------------------------------------------------------------------- 3. hierarchy, no data


def test_hierarchy_falls_back_level_by_level(data_sources: tuple[Any, Any, Any]) -> None:
    store, layers, profiles = data_sources
    library = [r for sid in store.list_ids(Filters()) if (r := store.get(sid)) is not None]
    site = locate_site(MUMBAI_SITE, layers)
    assert site is not None and site.city == "Mumbai" and site.region == "south_asia"
    # a precedent that measured nothing (a seed sample): its numbers come from the next level
    khadia = next(r for r in library if r.key == "dh-ahmedabad-khadia-pols")
    bare = [(replace(khadia, metadata={**khadia.metadata, "metrics": []}), 1.0)]
    est = Estimator(DataContext(precedents=bare, library=library, layers=layers, site=site))
    coverage = est.metric("form.building.coverage", "Coverage")
    assert coverage is not None and coverage.level == "local"  # Mumbai's measured places
    assert "Mumbai" in coverage.note
    # heights: Mumbai's heights are modelled (under 10% measured), so the region and then the
    # global library, weighted by the measured share, set them
    height = est.metric("form.height.mean", "Mean height")
    assert height is not None and height.level == "global"
    # the precedent's own modelled heights count only by their measured share
    modelled = Estimator(DataContext(precedents=[(khadia, 1.0)], library=library, site=site))
    assert modelled.precedents_metric("form.height.mean", "Mean height") is None
    widths = est.streets("arterial", "Arterial", "widths")
    assert widths is not None and widths.level == "local"  # Mumbai's measured arterials
    # no site: the global library
    none = Estimator(DataContext(precedents=[], library=library, layers=layers, site=None))
    got = none.metric("form.building.coverage", "Coverage")
    assert got is not None and got.level == "global" and got.n >= 30
    # typology: region profile first, then all
    est2 = Estimator(
        DataContext(
            library=library, layers=layers, profiles=profiles, site=site, typology="courtyard_house"
        )
    )
    depth = est2.typology_metric("plot_depth_m", "Plot depth")
    assert depth is not None and depth.datasets[0].id == "typ:courtyard_house:region:south_asia"
    assert profiles


def test_no_data_anywhere_is_not_considered() -> None:
    signals = read_brief_rules("something nice")
    data = DataContext()
    intent = Builder([], signals, None, data=data).build(
        project_id=fid("p"), brief_id=fid("b"), site_context_id=fid("s"), model_id="rules:test"
    )
    assert [e.message for e in iter_errors("DesignIntent", intent)] == []
    for pointer in W1_PARAMS:
        prov = node(intent, pointer)["provenance"]
        assert prov["source"] == "default" and prov["note"].startswith(NOT_CONSIDERED), pointer
    assert any("No measured data" in a for a in intent["assumptions"])


def test_facade_and_parking_are_reported_as_no_data() -> None:
    intent, _ = build(BRIEFS["walkable"])
    for pointer in (
        "/facade/bay_width",
        "/mobility/parking/ratio_per_100m2",
        "/feel_targets/enclosure",
    ):
        prov = node(intent, pointer)["provenance"]
        assert prov["source"] == "default" and prov["note"].startswith(NOT_CONSIDERED)


# ------------------------------------------------------------------------------ determinism & stats


def test_deterministic_and_seeded_within_the_iqr() -> None:
    first, _ = build(BRIEFS["walkable"], brief_id=fid("brief:x"))
    again, _ = build(BRIEFS["walkable"], brief_id=fid("brief:x"))
    other, _ = build(BRIEFS["walkable"], brief_id=fid("brief:y"))
    assert [node(first, p)["value"] for p in W1_PARAMS] == [
        node(again, p)["value"] for p in W1_PARAMS
    ]
    moved = 0
    for pointer in ("/massing/fsi_target", "/massing/ground_coverage", "/network/organicness"):
        a, b = node(first, pointer), node(other, pointer)
        ref = a["provenance"]["data_ref"]
        for v in (a["value"], b["value"]):
            assert ref["q25"] - 0.01 <= v <= ref["q75"] + 0.01
        moved += a["value"] != b["value"]
    assert moved >= 1
    assert -1 <= seeded_unit(7, "fsi") <= 1 and seeded_unit(7, "fsi") == seeded_unit(7, "fsi")


def test_weighted_quantiles() -> None:
    assert weighted_quantiles([1, 2, 3], [1, 1, 1]) == [1.25, 2, 2.75]
    q25, med, q75 = weighted_quantiles([10, 20], [3, 1])
    assert med < 15 and q25 == 10 and q75 < 20
    assert weighted_quantiles([5], [1]) == [5, 5, 5]


def test_site_location_from_utm() -> None:
    lon, lat = utm_to_wgs84(272700.0, 2115500.0, 43, False)
    assert 72.8 < lon < 72.9 and 19.1 < lat < 19.2  # Mumbai suburbs
    assert site_lonlat(NOWHERE_SITE) is None
    assert site_lonlat(
        {
            "crs": "EPSG:4326",
            "boundary": {"type": "Polygon", "coordinates": [[[2.0, 41.0], [2.0, 41.0]]]},
        }
    ) == (2.0, 41.0)
    empty = locate_site({"code_pack": {"id": "gdcr"}}, LayerStats())
    assert empty is not None and empty.region == "south_asia" and empty.city is None


def test_layer_stats_count_only_measured_widths(tmp_path: Path) -> None:
    line = {"type": "LineString", "coordinates": [[0, 0], [100, 0]]}
    layers = {
        "area_ha": 1.0,
        "streets": [
            {
                "class": "primary",
                "width_m": 20,
                "width_source": "geometry:separate_sidewalks",
                "lanes": 2,
                "geometry": line,
            },
            {
                "class": "primary",
                "width_m": 20,
                "width_source": "estimate:class_default:primary",
                "geometry": line,
            },
            {
                "class": "residential",
                "width_m": 9.5,
                "width_source": "tag:lanes x 3.25 m + footpaths",
                "lanes": 2,
                "geometry": line,
                "oneway": True,
            },
            {
                "class": "service",
                "width_m": 22,
                "width_source": "geometry:separate_sidewalks",
                "geometry": line,
            },
            {"class": "pedestrian", "width_m": 4, "width_source": "tag:width", "geometry": line},
            {
                "class": "cycleway",
                "width_m": 2.5,
                "width_source": "estimate:class_default:cycleway",
                "geometry": line,
            },
        ],
        "open_space": [
            {
                "kind": "leisure=park",
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [[[0, 0], [50, 0], [50, 20], [0, 20], [0, 0]]],
                },
            },
            {
                "kind": "plaza",
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [[[0, 0], [50, 0], [50, 50], [0, 50], [0, 0]]],
                },
            },
        ],
    }
    s = sample_stats(layers)
    assert s["widths"] == {
        "arterial": [20.0],
        "local": [9.5],
        "pedestrian": [4.0],
    }  # no defaults, no sidewalk lanes
    assert s["splits"] == {"arterial": [0.325]}  # lanes x 3.25 / measured right-of-way only
    assert s["length_m"]["arterial"] == 200 and s["oneway_m"] == 100 and s["cycleway_m"] == 100
    assert s["green_share"] == pytest.approx(0.1)  # 1,000 m2 of park in 1 ha; plazas are not green
    # cached under the library folder, rebuilt when the index changes, never built when off
    lib = tmp_path / "lib"
    (lib / "samples" / "x").mkdir(parents=True)
    (lib / "samples" / "x" / "layers.json").write_text(json.dumps(layers), encoding="utf-8")
    (lib / "samples" / "x" / "knowledge.json").write_text(
        json.dumps(
            {"id": fid("sample:x"), "city": "Pune", "region": "south_asia", "climate_zone": "Aw"}
        ),
        encoding="utf-8",
    )
    index = {"samples": {"x": {"dir": "samples/x", "bbox_wgs84": [73.8, 18.5, 73.9, 18.6]}}}
    (lib / "index.json").write_text(json.dumps(index), encoding="utf-8")
    assert not load_layer_stats(lib, build=False).samples
    stats = load_layer_stats(lib)
    assert (lib / STATS_FILE).is_file() and stats.samples["x"].city == "Pune"
    assert stats.samples["x"].centre_wgs84 == (73.85, 18.55)
    index["samples"]["y"] = index["samples"]["x"]
    (lib / "index.json").write_text(json.dumps(index), encoding="utf-8")
    assert set(load_layer_stats(lib).samples) == {"x", "y"}


# ------------------------------------------------------------------------------ 4. "Why?"


def test_why_reads_the_data_provenance() -> None:
    intent, _ = build(BRIEFS["walkable"])
    why = explain(intent, "/massing/height_mean/value")
    assert why["provenance"]["source"] == "data"
    assert "measured" in why["rationale"] and "Typical range" in why["rationale"]
    assert "Data from" in why["rationale"]
    brief = explain(intent, "/mobility/pedestrian_only_share")
    assert brief["rationale"].startswith("The brief")


def test_code_cap_keeps_what_the_data_suggested() -> None:
    intent, _ = build(BRIEFS["B"])
    suggested = node(intent, "/massing/fsi_target")["value"]
    site = {
        "hard_constraints": evaluate(
            "dcpr", {"area_type": "suburbs", "zone": "residential", "road_width_m": 9}
        ).hard_constraints
    }
    apply_limits(intent, collect_limits(site, None, fid("u")))
    fsi = node(intent, "/massing/fsi_target")
    assert fsi["value"] < suggested and fsi["provenance"]["source"] == "code"
    assert fsi["provenance"]["data_ref"]["statistic"] in ("weighted_median", "median")
    assert f"Data suggested {suggested:g}" in fsi["provenance"]["note"]
    why = explain(intent, "/massing/fsi_target")
    assert "DCPR" in why["rationale"] and "Data suggested" in why["rationale"]
    assert iter_errors("DesignIntent", intent) is not None
    assert math.isfinite(fsi["value"])


# ------------------------------------------------------------------------------ W2a typology


@pytest.mark.parametrize(
    "key", ["dh-lalitpur-patan-durbar-and-bahals", "mumbai-fort"], ids=["patan", "fort"]
)
def test_organic_precedents_with_modelled_heights_are_not_slabs(key: str) -> None:
    """W1 noted Patan and Mumbai Fort chose slabs: their heights are mostly modelled. The
    measured form (street pattern, blocks, coverage) now decides, in the kernel's own evidence
    (single source of truth: ``pingala_kernel.typology.evidence_scores``)."""
    _, data = build(BRIEFS["A"], precedents=only(key))
    assert data.typology not in ("slab", "tower_in_park", "point_block_on_podium")


def test_intent_and_kernel_read_the_same_typology_evidence(monkeypatch: Any) -> None:
    from pingala_kernel import typology as kt

    calls: list[str] = []
    real = kt.evidence_scores

    def spy(*args: Any, **kwargs: Any) -> Any:
        calls.append("called")
        return real(*args, **kwargs)

    monkeypatch.setattr(kt, "evidence_scores", spy)
    _, data = build(BRIEFS["C"])
    assert calls and data.typology in ("courtyard_house", "informal_organic")
