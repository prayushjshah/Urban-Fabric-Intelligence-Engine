"""Intent engine units: brief reading, building, conflicts (incl. DCPR), local-only model client."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from pingala_codepacks import evaluate
from pingala_intent import app, builder, local_llm
from pingala_intent.app import read_brief, retrieve
from pingala_intent.builder import Builder, Precedent, archetype_for, normalise_weights
from pingala_intent.conflicts import apply_limits, collect_limits
from pingala_intent.estimate import ARCHETYPE_TYPOLOGY, CUE_QUANTILE
from pingala_intent.local_llm import LocalIntentModel, LocalModelConfig, RemoteEndpointRefused
from pingala_intent.signals import BriefSignals, SignalView, read_brief_rules
from pingala_schema import iter_errors
from pingala_schema.factories import fid
from pingala_schema.invariants import check_provenance_weights
from pingala_typology import TYPOLOGIES

PRD_BRIEF = "A medieval European city with a modern twist that supports car traffic"


def build(
    brief: str, site: dict[str, Any] | None = None, limits: dict[str, Any] | None = None
) -> dict[str, Any]:
    signals = read_brief_rules(brief)
    intent = Builder(retrieve(app.knowledge_store(), brief, signals), signals, None).build(
        project_id=fid("p"), brief_id=fid("b"), site_context_id=fid("s"), model_id="rules:test"
    )
    apply_limits(intent, collect_limits(site, limits, fid("u")))
    errors = [f"{list(e.absolute_path)}: {e.message}" for e in iter_errors("DesignIntent", intent)]
    assert errors == []
    check_provenance_weights(intent)
    return intent


# --------------------------------------------------------------------------- brief reading


def test_prd_example_brief_signals() -> None:
    s = SignalView(read_brief_rules(PRD_BRIEF))
    assert "medieval" in s.style_keywords
    assert s.car_access == "full" and s.through_traffic and s.modern_twist


@pytest.mark.parametrize(
    ("brief", "field", "expected"),
    [
        ("six-storey perimeter blocks like Barcelona", "storeys_max", 6),
        ("a 12 storey mixed-use block", "storeys_max", 12),
        ("car-free streets and lots of trees", "car_access", "none"),
        ("dense bazaar district near the metro", "transit", True),
        ("at least 30% green space", "open_space_share", 0.3),
        ("FSI 2.5 housing", "fsi_target", 2.5),
        ("low-rise courtyard homes", "height", "low"),
    ],
)
def test_rule_reader_extracts(brief: str, field: str, expected: object) -> None:
    assert getattr(SignalView(read_brief_rules(brief)), field) == expected


def test_rule_reader_does_not_invent() -> None:
    s = read_brief_rules("something nice")
    assert s.storeys_max is None and s.fsi_target is None and s.car_access is None
    assert s.notes  # says it relied on library matches
    # "not said" is omitted, never written as null or as an empty list (RFC-0003)
    assert set(s.model_dump(exclude_none=True)) == {"notes"}


# --------------------------------------------------------------------------- building


def test_prd_example_builds_organic_fabric_with_traffic_streets() -> None:
    intent = build(PRD_BRIEF)
    row = intent["network"]["row_width_by_level"]
    rows = {k: v["value"] for k, v in row.items()}
    # carrying streets wider than inner lanes; all measured widths (W1: no presets)
    assert rows["arterial"] > rows["collector"] > rows["local"] > rows["pedestrian"]
    assert rows["lane"] <= 7  # inner lanes stay narrow
    assert all(p["provenance"]["source"] in ("data", "user") for p in row.values())
    assert all(p["provenance"]["data_ref"]["n"] >= 8 for p in row.values())
    organic = intent["network"]["organicness"]
    assert organic["value"] >= 0.5  # measured street orientation of the medieval precedents
    assert organic["provenance"]["source"] == "data"
    assert organic["provenance"]["data_ref"]["statistic"] == "weighted_median"
    assert intent["precedents"][0]["name"].startswith("Siena")
    # "supports car traffic" keeps pedestrian streets no higher than the typical share of the
    # *comparable* measured places (RFC-0021: the retrieved pool's median, not a global quantile),
    # and the value is a weighted median of measured places either way
    share = intent["mobility"]["pedestrian_only_share"]
    ped = share["provenance"]
    ref = ped["data_ref"]
    assert ped["source"] in ("data", "user")
    assert ref["statistic"] == "weighted_median" and ref.get("quantile") is None
    assert ref["weighting"]["factors"] == ["trust", "measure", "size", "currency"]
    # the brief asks the district to carry traffic, so it is not a car-light one
    assert share["value"] <= 0.25
    assert intent["mobility"]["car_access_level"]["value"] in ("full", "limited")


def test_storeys_cap_sets_height_with_user_provenance() -> None:
    intent = build("six-storey perimeter blocks like Barcelona")
    h = intent["massing"]["height_max"]
    assert h["value"] == pytest.approx(6 * 3.2, abs=0.1)
    assert h["provenance"]["source"] == "user"


def test_car_free_brief_prioritises_pedestrians() -> None:
    intent = build("car-free courtyard neighbourhood with trees")
    assert intent["mobility"]["car_access_level"]["value"] == "none"
    # car-free: the 90th percentile of the measured pedestrian-street share; green: the 75th
    # percentile of measured open space (brief cue, value from data)
    ped = intent["mobility"]["pedestrian_only_share"]
    assert ped["provenance"]["source"] == "user"
    assert ped["provenance"]["data_ref"]["quantile"] == CUE_QUANTILE["car-free"]
    green = intent["open_space"]["ratio"]["provenance"]
    assert green["source"] == "user" and green["data_ref"]["quantile"] == CUE_QUANTILE["green"]
    plain = build("courtyard neighbourhood")
    assert ped["value"] >= plain["mobility"]["pedestrian_only_share"]["value"]
    # W2b: the code still asks for parking; the placeholder stands in for its minimum, and none
    # of it is on the streets
    parking = intent["mobility"]["parking"]
    assert parking["ratio_per_100m2"]["value"] > 0
    assert parking["ratio_per_100m2"]["provenance"]["source"] == "default"
    assert "code still asks for parking" in parking["ratio_per_100m2"]["provenance"]["note"]
    assert parking["type_mix"]["on_street"]["value"] == 0


def test_weights_sum_to_one_and_follow_similarity() -> None:
    ps = normalise_weights(
        [
            Precedent(fid("a"), "A", 0.5, 0, ()),
            Precedent(fid("b"), "B", 0.3, 0, ()),
            Precedent(fid("c"), "C", 0.2, 0, ()),
        ]
    )
    assert sum(p.weight for p in ps) == pytest.approx(1.0, abs=1e-9)
    assert ps[0].weight > ps[1].weight > ps[2].weight


def test_archetype_mapping() -> None:
    assert archetype_for(("medieval", "organic")) == "organic"
    assert archetype_for(("pol", "courtyard")) == "courtyard_cluster"
    assert archetype_for(("perimeter-block", "chamfered", "grid")) == "perimeter_grid"
    assert archetype_for(("modernist", "superblock")) == "garden_city"
    assert archetype_for(()) == "dense_mixed"
    # archetype names survive only as labels for data-backed typologies (W1)
    assert {"organic", "perimeter_grid", "courtyard_cluster", "garden_city", "dense_mixed"} <= set(
        ARCHETYPE_TYPOLOGY
    )
    assert set(ARCHETYPE_TYPOLOGY.values()) <= set(TYPOLOGIES)
    assert not hasattr(builder, "ARCHETYPES")  # no numeric presets any more


# --------------------------------------------------------------------------- conflicts


def _dcpr_site(**inputs: Any) -> dict[str, Any]:
    return {"hard_constraints": evaluate("dcpr", inputs).hard_constraints}


def test_dcpr_fsi_limit_wins_and_is_cited() -> None:
    site = _dcpr_site(area_type="suburbs", zone="residential", road_width_m=9)
    intent = build("a very dense tall district with FSI 4", site)
    assert intent["massing"]["fsi_target"]["value"] == 2.0
    conflict = next(c for c in intent["conflicts"] if "/massing/fsi_target" in c["affected_params"])
    assert conflict["kind"] == "brief_vs_code" and "Table 12" in conflict["message"]
    assert intent["massing"]["fsi_target"]["provenance"]["code_ref"]["pack"] == "dcpr"


def test_user_height_limit_conflict() -> None:
    intent = build("tall towers", limits={"height_max_m": 30})
    assert intent["massing"]["height_max"]["value"] <= 30
    assert any(c["kind"] == "brief_vs_user_limit" for c in intent["conflicts"])


def test_no_conflict_when_within_limits() -> None:
    site = _dcpr_site(area_type="island_city", zone="residential", road_width_m=30)
    intent = build("low-rise courtyard homes", site)
    assert not [c for c in intent["conflicts"] if "/massing/fsi_target" in c["affected_params"]]


# --------------------------------------------------------------------------- local model client


@pytest.mark.parametrize(
    "url", ["http://127.0.0.1:8080/v1", "http://localhost:8080/v1", "http://192.168.1.20:8000/v1"]
)
def test_local_endpoints_accepted(url: str) -> None:
    local_llm.ensure_local(url)


@pytest.mark.parametrize("url", ["https://api.openai.com/v1", "https://8.8.8.8/v1"])
def test_external_endpoints_refused(url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        local_llm.socket, "getaddrinfo", lambda host, port: [(0, 0, 0, 0, ("8.8.8.8", 0))]
    )
    with pytest.raises(RemoteEndpointRefused):
        local_llm.ensure_local(url)


def _patch_transport(monkeypatch: pytest.MonkeyPatch, handler: Any) -> None:
    real = httpx.AsyncClient

    def factory(*args: Any, **kwargs: Any) -> httpx.AsyncClient:
        kwargs["transport"] = httpx.MockTransport(handler)
        return real(*args, **kwargs)

    monkeypatch.setattr(local_llm.httpx, "AsyncClient", factory)


@pytest.mark.asyncio
async def test_model_output_is_used_when_valid(monkeypatch: pytest.MonkeyPatch) -> None:
    signals = BriefSignals(style_keywords=["bazaar"], density="high", storeys_max=5)

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert body["response_format"]["type"] == "json_schema"
        return httpx.Response(
            200, json={"choices": [{"message": {"content": signals.model_dump_json()}}]}
        )

    _patch_transport(monkeypatch, handler)
    model = LocalIntentModel(LocalModelConfig("http://127.0.0.1:8080/v1"))
    got, model_id, _, reason = await read_brief("a dense bazaar", model)
    view = SignalView(got)
    assert view.style_keywords == ["bazaar"] and view.density == "high" and view.storeys_max == 5
    assert model_id == "local:gemma-4-12b-it-pingala+rules:brief-reader-v1" and reason is None


@pytest.mark.asyncio
async def test_falls_back_to_rules_when_model_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_transport(
        monkeypatch,
        lambda request: httpx.Response(
            200, json={"choices": [{"message": {"content": "not json"}}]}
        ),
    )
    model = LocalIntentModel(LocalModelConfig("http://127.0.0.1:8080/v1"))
    got, model_id, filled, reason = await read_brief(PRD_BRIEF, model)
    assert model_id.startswith("rules:") and got.through_traffic and filled == []
    assert reason == "unavailable"
