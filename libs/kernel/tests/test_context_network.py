"""RFC-0012: the network connects to the surrounding city (methodology v1 step 1).

Unit tests for stub detection, pairing, extension and gap connectors (``stages/context_net.py``),
then the kernel on the factory site and the Mumbai demo site with its real surroundings
(``fixtures/mumbai_demo_site_context.json``, built by ``benchmarks/runner/context_sites.py`` from a
copy of the Data Hub; OpenStreetMap contributors, ODbL).
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest
from pingala_kernel import generate
from pingala_kernel.core import make_ctx
from pingala_kernel.stages import context_net
from pingala_kernel.stages.context_net import MIN_CONTEXT_EDGE_M
from pingala_schema import factories as f
from pingala_schema import invariants as inv
from pingala_schema import iter_errors
from shapely.geometry import LineString, Point, box, shape

FIXTURES = Path(__file__).parent / "fixtures"
X0, Y0 = f.ORIGIN
W, H = f.SITE_W, f.SITE_H
SQUARE = box(X0, Y0, X0 + W, Y0 + H)
#: Mumbai demo with its real surroundings: continuity on these seeds is 0.667 / 0.75 / 0.667
#: (kernel 0.4.0 grid: 0.083 / 0.25 / 0.417). Locked at the RFC-0012 target.
MUMBAI_SEEDS = [1, 7, 42]
MIN_MUMBAI_CONTINUITY = 0.6


def street(*pts: tuple[float, float], cls: str = "local", width: float = 9.0) -> dict[str, Any]:
    return {
        "geometry": {"type": "LineString", "coordinates": [[X0 + x, Y0 + y] for x, y in pts]},
        "class": cls,
        "width_m": width,
        "source": "osm_overpass",
    }


def site_with(*streets: dict[str, Any], features: list[dict[str, Any]] | None = None) -> dict:
    s = f.site_context("GS-01")
    s["context"]["streets"] = list(streets)
    if features:
        s["context"]["features"] = features
    return s


def stubs_of(site: dict[str, Any]) -> list[context_net.Stub]:
    return context_net.context_stubs(SQUARE, site)


# ------------------------------------------------------------------------------ (a) stubs


def test_stubs_are_streets_reaching_the_boundary_pointing_in() -> None:
    site = f.site_with_context_streets()
    stubs = stubs_of(site)
    assert len(stubs) == 4  # N, S, W, E; the arterial running along the south edge is no stub
    ring = SQUARE.exterior
    for s in stubs:
        assert s.gate.distance(ring) < 1e-6
        inside = Point(s.gate.x + 5 * s.bearing[0], s.gate.y + 5 * s.bearing[1])
        assert SQUARE.contains(inside)
    assert [s.pos for s in stubs] == sorted(s.pos for s in stubs)
    classes = sorted(s.cls for s in stubs)
    assert classes == ["collector", "local", "local", "local"]


def test_street_ending_short_of_the_site_is_a_stub_if_it_points_at_it() -> None:
    near = street((150, -300), (150, -20))  # ends 20 m south, heading north
    far = street((250, -300), (250, -40))  # ends 40 m away: beyond the 25 m reach
    drawn_backwards = street((330, -20), (330, -300))  # same kind of end, digitised the other way
    along = street((-30, 310), (430, 310))  # runs along the north edge
    stubs = stubs_of(site_with(near, far, along))
    assert len(stubs) == 1
    assert stubs[0].gate.distance(Point(X0 + 150, Y0)) < 1e-6
    assert stubs[0].bearing == pytest.approx((0.0, 1.0))
    assert len(stubs_of(site_with(near, drawn_backwards))) == 2  # line direction doesn't matter


def test_a_street_crossing_the_site_gives_two_stubs() -> None:
    crossing = street((100, -200), (100, 500))
    stubs = stubs_of(site_with(crossing))
    assert len(stubs) == 2
    assert {round(s.gate.y - Y0) for s in stubs} == {0, 300}


def test_stubs_closer_than_the_merge_distance_are_one_entrance() -> None:
    minor = street((200, -100), (200, 0), cls="lane", width=5.0)
    major = street((210, -100), (210, 0), cls="collector", width=15.0)
    stubs = stubs_of(site_with(minor, major))
    assert len(stubs) == 1 and stubs[0].cls == "collector"


# ------------------------------------------------------------------------------ (b) pairing


def test_facing_stubs_pair_into_a_through_street() -> None:
    north = street((150, 520), (150, 300))
    south = street((160, -200), (160, 0))
    west = street((-200, 150), (0, 150))
    stubs = stubs_of(site_with(north, south, west))
    pairs = context_net.pair_stubs(stubs, SQUARE, None)
    assert len(pairs) == 1
    a, b = (stubs[i] for i in pairs[0])
    assert {round(a.gate.y - Y0), round(b.gate.y - Y0)} == {0, 300}


def test_water_blocks_pairing_and_stops_extensions() -> None:
    north = street((150, 520), (150, 300))
    south = street((150, -200), (150, 0))
    pond = {
        "kind": "water",
        "source": "osm_overpass",
        "geometry": {
            "type": "Polygon",
            "coordinates": [
                [
                    [X0 + 100, Y0 + 120],
                    [X0 + 200, Y0 + 120],
                    [X0 + 200, Y0 + 180],
                    [X0 + 100, Y0 + 180],
                    [X0 + 100, Y0 + 120],
                ]
            ],
        },
    }
    site = site_with(north, south, features=[pond])
    stubs = stubs_of(site)
    barrier = context_net.barriers(site)
    assert context_net.pair_stubs(stubs, SQUARE, barrier) == []
    lines = context_net.connect(SQUARE, stubs, 0.0, None, barrier)  # type: ignore[arg-type]
    assert len(lines) == 2 and all(c.kind == "extension" for c in lines)
    assert all(not c.geom.intersects(shape(pond["geometry"]).buffer(1.0)) for c in lines)


# ------------------------------------------------------------------------------ (c) extension


def test_extension_stops_at_the_first_street_at_least_60m_in() -> None:
    gate, up = Point(X0 + 150, Y0), (0.0, 1.0)
    near = LineString([(X0, Y0 + 40), (X0 + W, Y0 + 40)])  # 40 m in: passed through
    mid = LineString([(X0, Y0 + 130), (X0 + W, Y0 + 130)])
    line = context_net.extend(gate, up, SQUARE, [near, mid], None)
    assert line is not None and line.length == pytest.approx(130.0)
    free = context_net.extend(gate, up, SQUARE, [], None)
    assert free is not None and free.length == pytest.approx(H)  # to the far side
    corner = context_net.extend(Point(X0 + W - 1, Y0), (0.6, 0.8), SQUARE, [], None)
    assert corner is None  # shorter than 60 m inside the site: dropped


def test_extensions_do_not_crowd_a_parallel_street() -> None:
    a = street((150, -200), (150, 0))
    b = street((175, -200), (175, 0))  # 25 m away: a second parallel street would cut a sliver
    stubs = stubs_of(site_with(a, b))
    assert len(stubs) == 2
    lines = context_net.extensions(SQUARE, stubs, [], None, spacing=30.0)
    assert len(lines) == 1


# ------------------------------------------------------------------------------ (d) gaps


def test_long_boundary_gaps_get_mid_gap_connection_points() -> None:
    ring = SQUARE.exterior  # 1400 m
    assert context_net.gap_points(ring, [0.0, 700.0], []) == [233.333, 466.667, 933.333, 1166.667]
    assert context_net.gap_points(ring, [0.0, 200.0, 400.0, 600.0, 800.0, 1000.0, 1200.0], []) == []


def test_connectors_join_the_nearest_street() -> None:
    inner = LineString([(X0 + 60, Y0 + 150), (X0 + 340, Y0 + 150)])
    conn = context_net.connectors(SQUARE, [], [Point(X0, Y0)], [inner], None)
    assert len(conn) == 5  # 1400 m of boundary with one access point: a connector every <= 250 m
    ring = SQUARE.exterior
    for c in conn:
        assert c.kind == "connector" and c.geom.length >= 12.0
        start, end = Point(c.geom.coords[0]), Point(c.geom.coords[-1])
        assert start.distance(ring) < 1e-6
        assert end.distance(inner) < 1e-6 or end.distance(ring) < 1e-6
    assert sum(Point(c.geom.coords[-1]).distance(inner) < 1e-6 for c in conn) >= 2


# ------------------------------------------------------------------------------ kernel


def test_kernel_continues_every_stub_of_the_factory_site() -> None:
    intent = f.design_intent("GS-01", "confirmed")
    v = generate(intent, f.site_with_context_streets(features=True), seed=42)
    assert not list(iter_errors("DesignVariant", v))
    bm = v["metrics"]["block_metrics"]
    assert (bm["street_continuity"], bm["context_stubs"], bm["context_stubs_continued"]) == (
        1.0,
        4,
        4,
    )
    rule = next(r for r in v["rules"] if r["id"] == "R-NET-CONTEXT")
    assert "4 of 4 street ends" in rule["statement"]
    ctx_edges = [e for e in v["network"]["edges"] if "R-NET-CONTEXT" in e["rule_refs"]]
    assert ctx_edges and sorted(rule["applies_to"]) == sorted(e["id"] for e in ctx_edges)
    assert any(e["class"] == "collector" for e in ctx_edges)  # the collector keeps its class
    assert v["constraint_report"]["passed"]


def test_inherited_width_is_capped_by_the_brief_and_floored_by_the_code() -> None:
    intent = f.design_intent("GS-01", "confirmed")
    wide = street((-200, 150), (0, 150), cls="local", width=40.0)
    narrow = street((150, 520), (150, 300), cls="local", width=3.0)
    v = generate(intent, site_with(wide, narrow), seed=1)
    ctx_edges = [e for e in v["network"]["edges"] if "R-NET-CONTEXT" in e["rule_refs"]]
    widths = sorted(e["row_width_m"] for e in ctx_edges)
    rows = intent["network"]["row_width_by_level"]
    assert widths[-1] <= rows["arterial"]["value"]  # never wider than the brief's widest street
    assert widths[0] >= rows["local"]["value"]  # never below the brief/code minimum


def test_without_car_access_continuations_are_lanes() -> None:
    intent = f.design_intent("GS-01", "confirmed")
    intent["mobility"]["car_access_level"]["value"] = "none"
    v = generate(intent, f.site_with_context_streets(), seed=3)
    ctx_edges = [e for e in v["network"]["edges"] if "R-NET-CONTEXT" in e["rule_refs"]]
    assert ctx_edges and {e["class"] for e in ctx_edges} <= {"lane", "pedestrian"}


def test_context_network_is_deterministic_and_order_free() -> None:
    intent = f.design_intent("GS-01", "confirmed")
    site = f.site_with_context_streets(features=True)
    a = generate(intent, site, seed=11)
    b = generate(copy.deepcopy(intent), copy.deepcopy(site), seed=11)
    assert a["content_hash"] == b["content_hash"]
    shuffled = copy.deepcopy(site)
    shuffled["context"]["streets"].reverse()
    assert generate(intent, shuffled, seed=11)["content_hash"] == a["content_hash"]
    assert generate(intent, site, seed=12)["content_hash"] != a["content_hash"]


def test_no_context_streets_means_the_previous_network() -> None:
    intent = f.design_intent("GS-01", "confirmed")
    plain = generate(intent, f.site_context("GS-01"), seed=42)
    empty = f.site_context("GS-01")
    empty["context"]["streets"] = []
    assert generate(intent, empty, seed=42)["content_hash"] == plain["content_hash"]
    assert "street_continuity" not in plain["metrics"]["block_metrics"]
    assert all(r["id"] != "R-NET-CONTEXT" for r in plain["rules"])


# ------------------------------------------------------------------------------ Mumbai demo


@pytest.fixture(scope="module")
def mumbai() -> tuple[dict[str, Any], dict[str, Any]]:
    site = json.loads((FIXTURES / "mumbai_demo_site_context.json").read_text(encoding="utf-8"))
    intent = json.loads((FIXTURES / "mumbai_demo_intent.json").read_text(encoding="utf-8"))
    return site, intent


@pytest.mark.parametrize("seed", MUMBAI_SEEDS)
def test_mumbai_demo_connects_to_its_surroundings(
    mumbai: tuple[dict[str, Any], dict[str, Any]], seed: int
) -> None:
    site, intent = mumbai
    v = generate(intent, site, seed=seed)
    assert not list(iter_errors("DesignVariant", v))
    inv.check_all(v, site, intent)
    bm = v["metrics"]["block_metrics"]
    assert bm["context_stubs"] == 12
    assert bm["street_continuity"] >= MIN_MUMBAI_CONTINUITY
    # DCPR 2034 still wins: the context-connected layout is fully compliant
    assert v["constraint_report"] == {"passed": True, "violations": []}
    # measured 1.08-1.23 with kernel 0.5.0 (0.4.0 grid 1.27-1.49); kernel 0.6.0's detached
    # typology keeps gaps >= 0.5 x height and the spacing floor: 0.99+ (RFC-0013)
    assert v["metrics"]["fsi_achieved"] >= 0.95
    edges = v["network"]["edges"]
    roads = [shape(e["geometry"]).buffer(e["row_width_m"] / 2 - 0.05) for e in edges]
    for b in v["buildings"]:
        assert not any(shape(b["footprint"]).intersects(r) for r in roads)


def test_mumbai_demo_continuity_beats_the_grid(
    mumbai: tuple[dict[str, Any], dict[str, Any]],
) -> None:
    site, intent = mumbai
    bare = copy.deepcopy(site)
    del bare["context"]["streets"]
    stubs = context_net.context_stubs(make_ctx(intent, site, 1).boundary, site)
    before = generate(intent, bare, seed=1)
    after = generate(intent, site, seed=1)
    lines_before = [shape(e["geometry"]) for e in before["network"]["edges"]]
    lines_after = [shape(e["geometry"]) for e in after["network"]["edges"]]
    got_before = context_net.street_continuity(stubs, lines_before)["continuity"]
    got_after = context_net.street_continuity(stubs, lines_after)["continuity"]
    assert got_after == after["metrics"]["block_metrics"]["street_continuity"]
    assert got_after >= got_before + 0.4


def test_min_context_edge_is_the_methodology_value() -> None:
    assert MIN_CONTEXT_EDGE_M == 60.0 and context_net.GAP_MAX_M == 250.0
