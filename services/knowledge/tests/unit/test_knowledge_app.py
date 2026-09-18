"""Real M4 service (``pingala_knowledge.app``) over a fixture library in a temporary directory."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pingala_knowledge.app import create_app
from pingala_knowledge.live import LiveLibrary
from pingala_knowledge.preview import plan_preview
from pingala_knowledge.seed import library_path
from pingala_knowledge.testing import fixture_layers, write_fixture_library
from pingala_schema import is_valid
from pingala_schema.factories import fid


@pytest.fixture
def library(tmp_path: Path) -> Path:
    return write_fixture_library(tmp_path / "library")


@pytest.fixture
def client(library: Path) -> TestClient:
    return TestClient(create_app(library_dir=library, seed_path=library / "seed.json"))


def bump_index(library: Path, mutate: Any) -> None:
    """Rewrite index.json with a guaranteed-new modification time."""
    path = library / "index.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    mutate(data)
    before = path.stat().st_mtime_ns
    path.write_text(json.dumps(data), encoding="utf-8")
    os.utime(path, ns=(before + 10_000_000, before + 10_000_000))


def test_provisional_samples_are_labelled_everywhere(client: TestClient) -> None:
    matches = client.post("/search", json={"text": "pol courtyard Ahmedabad", "k": 6}).json()
    by_id = {m["sample_id"]: m for m in matches}
    assert by_id[fid("sample:ahmedabad-pol")]["name"].endswith("(provisional data)")
    assert not by_id[fid("sample:kyoto-machiya")]["name"].endswith("(provisional data)")
    places = {p["key"]: p for p in client.get("/samples").json()["samples"]}
    assert places["ahmedabad-pol"]["data_status"] == "provisional"
    assert places["kyoto-machiya"]["data_status"] == "validated"
    assert places["ahmedabad-pol"]["display_name"] == "Ahmedabad — Pol houses"
    lon, lat = places["ahmedabad-pol"]["center"]
    assert 72 < lon < 73 and 22 < lat < 24


def test_detail_has_metrics_and_a_small_preview(client: TestClient) -> None:
    detail = client.get(f"/samples/{fid('sample:siena')}").json()
    assert is_valid("PrecedentMatch", detail["match"])
    assert detail["match"]["metrics"] and detail["match"]["similarity"] == 1.0
    preview = detail["preview"]
    assert preview["size_m"] == [500, 500] and len(preview["buildings"]) == 40
    assert all(isinstance(v, int) for ring in preview["buildings"] for p in ring for v in p)
    # No layers.json: no preview, but the rest of the card is there.
    assert client.get(f"/samples/{fid('sample:kyoto-machiya')}").json()["preview"] is None


def test_index_change_is_picked_up_without_restart(library: Path, client: TestClient) -> None:
    assert len(client.get("/samples").json()["samples"]) == 6
    bump_index(library, lambda d: d["samples"].pop("siena"))
    ids = {p["sample_id"] for p in client.get("/samples").json()["samples"]}
    assert len(ids) == 5 and fid("sample:siena") not in ids
    hits = client.post("/search", json={"text": "Siena hill town", "k": 6}).json()
    assert fid("sample:siena") not in {m["sample_id"] for m in hits}


def test_half_written_index_keeps_the_previous_snapshot(library: Path) -> None:
    live = LiveLibrary(library, library / "seed.json")
    first = live.current()
    path = library / "index.json"
    before = path.stat().st_mtime_ns
    path.write_text('{"format": "pingala-library/0.1", "samples": {', encoding="utf-8")
    os.utime(path, ns=(before + 10_000_000, before + 10_000_000))
    assert live.current() is first  # still serving
    path.write_text(json.dumps({"format": "pingala-library/0.1", "samples": {}}), "utf-8")
    os.utime(path, ns=(before + 20_000_000, before + 20_000_000))
    assert live.current().places == {}  # recovered on the next request


def test_seed_samples_are_placeholders_without_fingerprint(tmp_path: Path) -> None:
    # The bundled seed with an empty analysed library: descriptions only, never "measured".
    app = create_app(library_dir=tmp_path / "missing", seed_path=library_path())
    client = TestClient(app)
    places = client.get("/samples").json()["samples"]
    assert len(places) == 31 and not any(p["measured"] for p in places)
    assert all(p["data_status"] == "provisional" and p["center"] for p in places)
    sid = places[0]["sample_id"]
    problem = client.get(f"/samples/{sid}/fingerprint")
    assert problem.status_code == 404 and "hasn't been measured" in problem.json()["message"]
    assert client.get(f"/samples/{sid}").json()["preview"] is None


def test_fingerprint_of_a_measured_sample(client: TestClient) -> None:
    body = client.get(f"/samples/{fid('sample:kyoto-machiya')}/fingerprint").json()
    assert is_valid("FabricFingerprint", body)
    assert 4 <= len(body["headline_metrics"]) <= 6


def test_blend_and_search_errors(client: TestClient) -> None:
    zero = {"matches": [{"sample_id": fid("sample:siena"), "weight": 0}]}
    assert client.post("/blend", json=zero).json()["code"] == "VALIDATION_FAILED"
    three = {
        "matches": [
            {"sample_id": fid("sample:siena"), "weight": 1},
            {"sample_id": fid("sample:pune-kasba"), "weight": 1},
            {"sample_id": fid("sample:kyoto-machiya"), "weight": 1},
        ]
    }
    blend = client.post("/blend", json=three).json()
    assert abs(sum(r["weight"] for r in blend["provenance"]["precedent_refs"]) - 1) < 1e-6
    filtered = client.post("/search", json={"text": "grid", "filters": {"style": "pol"}}).json()
    assert [m["key"] for m in filtered] == ["ahmedabad-pol"]


def test_preview_is_capped_and_deterministic() -> None:
    layers = fixture_layers("big", buildings=2_000)
    full = plan_preview(layers)
    assert not full["truncated"] and plan_preview(layers) == full
    small = plan_preview(layers, max_bytes=20_000)
    assert small["truncated"] and 0 < len(small["buildings"]) < 2_000
    assert len(json.dumps(small, separators=(",", ":"))) <= 20_000
    with pytest.raises(ValueError):
        plan_preview({"crs": "EPSG:32643"})
