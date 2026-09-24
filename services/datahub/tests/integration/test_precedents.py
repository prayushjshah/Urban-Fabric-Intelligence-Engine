"""FR-045: validated Data Hub areas become analysed precedent samples.

A background area (the SYNTHETIC Overpass grid fixture at Pune coordinates, plus synthetic Overture
buildings) is collected, previewed as a provisional sample only when asked, merged by two
validators (the merge hook builds the verified sample), re-merged (new sample) and rolled back
(the sample reverts, then disappears when the data is provisional again). No network.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from pingala_common.config import Settings
from pingala_datahub.cells import cells_for_bbox
from pingala_datahub.models import Cell
from pingala_datahub.precedents import BuildOutcome, sync_library
from pingala_datahub.testing import GRID_BBOX, ORG, review_and_approve, user_headers
from pingala_knowledge import InMemoryStore, load_seed, search
from pingala_knowledge.analysed import read_index
from pingala_schema import validate
from pingala_schema.invariants import check_layer_datasets

pytestmark = pytest.mark.asyncio

AREA_NAME = "Pune - Test grid"
KEY = "dh-pune-test-grid"


async def collect_background(state: Any, refresh: bool = False) -> list[str]:
    cells = [c.key for c in cells_for_bbox(*GRID_BBOX)]
    request, _ = state.queue.submit(
        cells=cells,
        lane="background",
        org_id=ORG,
        name=AREA_NAME,
        meta={"bbox": list(GRID_BBOX), "region": "south_asia", "tags": ["india", "pune", "grid"]},
    )
    status = await asyncio.to_thread(state.queue.collector.run, request.id, refresh=refresh)
    assert status in ("complete", "partial")
    return cells


async def latest_version_id(client: httpx.AsyncClient, settings: Settings) -> str:
    queue = (
        await client.get("/review/queue", headers=user_headers(settings, ("validator",)))
    ).json()
    rows = [a for a in queue["areas"] if a["name"] == AREA_NAME]
    assert rows, queue
    return str(rows[0]["area_version_id"])


def build(state: Any, settings: Settings, **kwargs: Any) -> list[BuildOutcome]:
    with state.db.session() as s:
        return sync_library(
            s,
            library_dir=Path(settings.library_dir),
            storage_root=Path(settings.data_root),
            **kwargs,
        )


def index(settings: Settings) -> dict[str, Any]:
    samples: dict[str, Any] = read_index(Path(settings.library_dir))["samples"]
    return samples


def entry(settings: Settings) -> dict[str, Any]:
    path = Path(settings.library_dir) / "samples" / KEY / "knowledge.json"
    data: dict[str, Any] = json.loads(path.read_text("utf-8"))
    return data


def current_versions(state: Any, cells: list[str]) -> list[str]:
    with state.db.session() as s:
        return sorted(str(s.get(Cell, k).current_version_id) for k in cells)


async def test_provisional_preview_then_merge_builds_verified_sample(
    hub: tuple[Any, httpx.AsyncClient], settings: Settings
) -> None:
    app, client = hub
    state = app.state.datahub
    cells = await collect_background(state)

    # validated only (default): a provisional area stays out of the precedent library
    [skipped] = build(state, settings)
    assert skipped.action == "skipped" and skipped.data_status == "provisional"
    assert "--include-provisional" in skipped.message
    assert index(settings) == {}

    # explicitly labelled preview of unvalidated data
    [preview] = build(state, settings, include_provisional=True)
    assert preview.action == "built" and preview.data_status == "provisional"
    assert index(settings)[KEY]["data_status"] == "provisional"
    store = InMemoryStore()
    load_seed(store, analysed_dir=Path(settings.library_dir))
    rec = store.get(str(preview.sample_id))
    assert rec is not None and rec.name.endswith("(provisional data)")
    assert "Validated for use; not through our two-person review." in rec.description
    assert "not yet checked" not in rec.description

    # idempotent: nothing changed -> nothing rebuilt, same id, files untouched
    knowledge = Path(settings.library_dir) / "samples" / KEY / "knowledge.json"
    mtime = knowledge.stat().st_mtime_ns
    [again] = build(state, settings, include_provisional=True)
    assert again.action == "unchanged" and again.sample_id == preview.sample_id
    assert knowledge.stat().st_mtime_ns == mtime
    [forced] = build(state, settings, include_provisional=True, force=True)
    assert forced.action == "built" and forced.sample_id == preview.sample_id  # same data, same id

    # two validators merge the area: the merge hook replaces the preview with a verified sample
    avid = await latest_version_id(client, settings)
    await review_and_approve(client, settings, "a", avid=avid)
    assert index(settings)[KEY]["data_status"] == "provisional"  # one approval is not a merge
    merged = await review_and_approve(client, settings, "b", avid=avid)
    assert merged["merged"] is True
    meta = index(settings)[KEY]
    assert meta["data_status"] == "verified" and meta["origin"] == "datahub"
    assert meta["sample_id"] != preview.sample_id
    assert meta["library_version_ids"] == current_versions(state, cells)
    assert [h["data_status"] for h in meta["history"]][-1] == "verified"

    e = entry(settings)
    sample = json.loads(
        (Path(settings.library_dir) / "samples" / KEY / "sample.json").read_text("utf-8")
    )
    validate("CitySample", sample)
    check_layer_datasets(sample)
    assert sample["layers"]["uri"] == f"store://samples/{KEY}/layers.json"
    assert sample["layers"]["pipeline_version"] == meta["pipeline_version"]
    assert all(d["source_version"] for d in sample["datasets"])
    assert (sample["city"], sample["country"], sample["region"], sample["climate_zone"]) == (
        "Pune", "IN", "south_asia", "Aw",
    )
    assert "grid" in sample["style_tags"]
    assert e["data_status"] == "verified" and e["datahub"]["reviewers"] == 2
    assert e["datahub"]["neighbourhood"] == "Test grid"
    assert e["vector_origins"] == {"form": "analysed", "feel": "synthetic-seed"}
    assert e["feel"]["confidence"] <= 0.3 and e["form"]["version_stamp"]["analysis_versions"]
    assert e["headline"]["metrics"] and e["headline"]["analysis_versions"]
    assert "Checked and approved by 2 professional validators" in e["description"]

    # licences and attributions aggregated from every source that contributed
    licences = {(a["source_id"], a["licence"]) for a in e["attributions"]}
    assert ("osm_overpass", "ODbL-1.0") in licences
    assert any(src == "overture_buildings" for src, _ in licences)
    osm = next(a for a in e["attributions"] if a["source_id"] == "osm_overpass")
    assert "streets" in osm["kinds"] and "footprints" in osm["kinds"]
    assert osm["attribution"] == "© OpenStreetMap contributors"

    # the validated sample is searchable, unlabelled, with its measured headline
    store = InMemoryStore()
    load_seed(store, analysed_dir=Path(settings.library_dir))
    matches = search(store, query_text="Pune test grid", filters={"region": "south_asia"}, k=40)
    hit = next(m for m in matches if m["sample_id"] == meta["sample_id"])
    assert "(provisional data)" not in hit["name"] and hit["headline"]["metrics"]

    # validated-only build now keeps it (it is verified)
    [kept] = build(state, settings)
    assert kept.action == "unchanged" and kept.data_status == "verified"

    # the library report reads Data Hub samples like ingested tiles
    from pingala_ingest.report import write_report

    report = write_report(
        Path(settings.library_dir), Path(settings.library_dir).parent / "report.html"
    )
    assert "Test grid" in report.read_text("utf-8")


async def test_rollback_reverts_then_removes_the_sample(
    hub: tuple[Any, httpx.AsyncClient], settings: Settings
) -> None:
    app, client = hub
    state = app.state.datahub
    cells = await collect_background(state)
    avid = await latest_version_id(client, settings)
    await review_and_approve(client, settings, "a", avid=avid)
    await review_and_approve(client, settings, "b", avid=avid)
    first = index(settings)[KEY]
    assert first["data_status"] == "verified"
    v1 = dict(zip(cells, [None] * len(cells), strict=True))
    with state.db.session() as s:
        for k in cells:
            v1[k] = s.get(Cell, k).current_version_id
    first_metrics = entry(settings)["metrics"]

    # re-collected and verified again: a new sample version replaces the first
    await collect_background(state, refresh=True)
    new_avid = await latest_version_id(client, settings)
    assert new_avid != avid
    await review_and_approve(client, settings, "a", avid=new_avid)
    await review_and_approve(client, settings, "c", avid=new_avid)
    second = index(settings)[KEY]
    assert second["sample_id"] != first["sample_id"]
    assert len(second["history"]) == 2

    senior = user_headers(
        settings, ("validator", "senior_validator"), user_id="senior", name="Sunil Rane"
    )
    for k in cells:
        rolled = await client.post(
            f"/library/cells/{k}/rollback",
            json={"to_version_id": v1[k], "reason": "Second import was wrong"},
            headers=senior,
        )
        assert rolled.status_code == 200, rolled.text
    reverted = index(settings)[KEY]
    assert reverted["sample_id"] == first["sample_id"]  # same data -> same sample again
    assert reverted["library_version_ids"] == sorted(str(v) for v in v1.values())
    assert entry(settings)["metrics"] == first_metrics

    # back to provisional data: the area is no longer validated, so it leaves the library
    rolled = await client.post(
        f"/library/cells/{cells[0]}/rollback",
        json={"to_version_id": "provisional", "reason": "Re-check everything"},
        headers=senior,
    )
    assert rolled.status_code == 200, rolled.text
    assert KEY not in index(settings)
    assert not (Path(settings.library_dir) / "samples" / KEY).exists()
    store = InMemoryStore()
    load_seed(store, analysed_dir=Path(settings.library_dir))
    assert store.get(reverted["sample_id"]) is None


async def test_cli_build_list_and_reindex(
    hub: tuple[Any, httpx.AsyncClient], settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    from pingala_common import cli
    from pingala_common.config import reset_settings
    from typer.testing import CliRunner

    app, _ = hub
    await collect_background(app.state.datahub)
    monkeypatch.setenv("DATA_ROOT", str(settings.data_root))
    monkeypatch.setenv("DATAHUB_DATABASE_URL", str(settings.datahub_database_url))
    monkeypatch.setenv("LIBRARY_DIR", str(settings.library_dir))
    reset_settings()
    try:
        runner = CliRunner()
        out = runner.invoke(cli.app, ["library", "build"])
        assert out.exit_code == 0, out.output
        assert "validated only" in out.output and "skipped 1" in out.output
        preview = ["library", "build", "--include-provisional", "--area", "test"]
        out = runner.invoke(cli.app, preview)
        assert out.exit_code == 0, out.output
        assert "PROVISIONAL" in out.output and "built 1" in out.output
        out = runner.invoke(cli.app, ["library", "list"])
        assert out.exit_code == 0, out.output
        assert "Data Hub, provisional (preview only)     1" in out.output
        assert "Data Hub, verified (validated data)      0" in out.output
        assert KEY in out.output and "provisional" in out.output
        out = runner.invoke(cli.app, ["library", "reindex", "--force"])
        assert out.exit_code == 0 and KEY in out.output, out.output
        assert entry(settings)["data_status"] == "provisional"  # reindex keeps Data Hub fields
        out = runner.invoke(cli.app, ["library", "build", "--area", "nowhere"])
        assert out.exit_code == 1 and "No background area" in out.output
    finally:
        reset_settings()
