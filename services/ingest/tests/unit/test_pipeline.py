"""Ingest pipeline (acquire, normalise, analyse, index), idempotency, M4 merge, report, CLI."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest
from pingala_common.config import Settings, reset_settings
from pingala_common.errors import PingalaError
from pingala_ingest import pipeline
from pingala_ingest.adapters import Tile
from pingala_ingest.pipeline import IngestRequest, run_ingest
from pingala_ingest.report import load_library_samples, render_report, write_report
from pingala_knowledge import InMemoryStore, load_seed, sample_id, search
from pingala_knowledge.analysed import read_analysed
from pingala_schema import is_valid, iter_errors
from typer.testing import CliRunner


def _errors(kind: str, obj: Any) -> list[str]:
    return [f"{list(e.absolute_path)}: {e.message}" for e in iter_errors(kind, obj)]


@pytest.fixture
def ingested(make_adapter: Any, grid_tile: Tile, settings: Settings) -> pipeline.IngestResult:
    return run_ingest(
        IngestRequest(name="Pune — Kasba Peth (test grid)", tile=grid_tile, tags=["grid-test"]),
        settings,
        adapter=make_adapter(),
    )


def test_pipeline_produces_ups_valid_objects(ingested: pipeline.IngestResult) -> None:
    sample = ingested.sample
    assert _errors("CitySample", sample) == []
    assert sample["status"] == "indexed" and sample["local_crs"] == "EPSG:32643"
    assert sample["city"] == "Pune" and "grid-test" in sample["style_tags"]  # seed metadata + tags
    assert sample["coverage"]["heights_estimated_flagged"] is True
    assert sample["coverage"]["height_pct"] == pytest.approx(0.375)
    assert {d["kind"] for d in sample["datasets"]} >= {"streets", "footprints", "heights"}
    assert all(is_valid("DatasetRecord", d) for d in sample["datasets"])
    assert ingested.metrics and all(_errors("MetricValue", m) == [] for m in ingested.metrics)
    assert all(m["subject_id"] == sample["id"] for m in ingested.metrics)
    assert _errors("FormVector", ingested.form_vector) == []
    by_id = {m["analysis_id"]: m for m in ingested.metrics}
    assert by_id["form.block.mean_area"]["estimated"]  # widths were partly estimated
    assert not by_id["form.network.intersection_density"]["estimated"]
    assert by_id["form.network.intersection_density"]["scalar"] == pytest.approx(100, rel=0.02)
    assert any(ingested.form_vector["estimated_mask"])


def test_library_files_and_provenance(ingested: pipeline.IngestResult, settings: Settings) -> None:
    d = Path(settings.library_dir) / "samples" / "pune-kasba"
    names = {p.name for p in d.iterdir()}
    assert names == {
        "sample.json",
        "layers.json",
        "metrics.json",
        "form_vector.json",
        "feel_vector.json",
        "knowledge.json",
        "run.json",
    }
    entry = json.loads((d / "knowledge.json").read_text("utf-8"))
    assert (
        entry["vectors_provenance"] == "analysed" and entry["feel_provenance"] == "synthetic-seed"
    )
    feel = json.loads((d / "feel_vector.json").read_text("utf-8"))
    assert is_valid("FeelVector", feel)
    assert feel["version_stamp"]["perception_model"] == "synthetic-seed"  # kept one release
    assert feel["origin"] == "synthetic-seed"
    run = ingested.run
    assert set(run["timings_s"]) == {"acquire", "normalise", "analyse", "index", "total"}
    assert run["counts"]["buildings"] == 8 and run["counts"]["blocks_interior"] == 4


def test_rerun_is_idempotent(
    make_adapter: Any, recorder: Any, grid_tile: Tile, settings: Settings
) -> None:
    req = IngestRequest(name="Kasba test", tile=grid_tile)
    first = run_ingest(req, settings, adapter=make_adapter())
    second = run_ingest(req, settings, adapter=make_adapter())
    assert len(recorder.requests) == 1  # second run served from the disk cache
    assert second.run["cache_hits"] == 1
    assert first.sample == second.sample
    assert first.form_vector == second.form_vector and first.metrics == second.metrics
    entries = read_analysed(Path(settings.library_dir))
    assert [e["key"] for e in entries] == ["pune-kasba"]


def test_analysed_samples_replace_seed_entries_in_the_store(
    ingested: pipeline.IngestResult, settings: Settings
) -> None:
    seed_only = InMemoryStore()
    n_seed = load_seed(seed_only)
    merged = InMemoryStore()
    n = load_seed(merged, analysed_dir=Path(settings.library_dir))
    assert n == n_seed and merged.count() == n_seed
    assert merged.get(sample_id("pune-kasba")) is None  # synthetic placeholder replaced
    record = merged.get(ingested.sample["id"])
    assert record is not None and record.vectors_provenance == "analysed"
    assert record.metadata["feel_provenance"] == "synthetic-seed"
    hits = search(merged, query_text="Pune peth wada lanes", k=3)
    assert any(h["sample_id"] == ingested.sample["id"] for h in hits)
    assert load_seed(InMemoryStore(), analysed_dir=Path(settings.library_dir) / "missing") == n_seed


def test_ups_1_3_provenance(ingested: pipeline.IngestResult, settings: Settings) -> None:
    """RFC-0005: layers manifest, source versions, store:// URIs, vector origins, analysis
    versions; RFC-0004: the knowledge entry carries a compact, versioned headline."""
    from pingala_analysis import feature_analysis_versions
    from pingala_common.storage import sha256_file

    sample, run = ingested.sample, ingested.run
    d = Path(settings.library_dir) / "samples" / "pune-kasba"
    layers = sample["layers"]
    assert layers["uri"] == "store://samples/pune-kasba/layers.json"
    assert layers["checksum"] == sha256_file(d / "layers.json")
    assert layers["crs"] == sample["local_crs"] and layers["format"] == "pingala-layers/0.1"
    assert layers["counts"] == run["counts"]
    assert layers["dataset_ids"] == [ds["id"] for ds in sample["datasets"]]
    for ds in sample["datasets"]:
        assert ds["source_version"] == run["source_version"]
        assert ds["storage_uri"].startswith("store://osm/")
    fv = ingested.form_vector
    assert fv["origin"] == "analysed"
    assert fv["version_stamp"]["analysis_versions"] == feature_analysis_versions()
    entry = json.loads((d / "knowledge.json").read_text("utf-8"))
    assert entry["feel"]["origin"] == "synthetic-seed" and entry["feel"]["confidence"] <= 0.3
    assert entry["vector_origins"] == {"form": "analysed", "feel": "synthetic-seed"}
    headline = entry["headline"]
    assert 0 < len(headline["metrics"]) <= 4 and headline["indexed_at"]
    by_id = {m["analysis_id"]: m for m in ingested.metrics}
    for m in headline["metrics"]:
        assert (
            headline["analysis_versions"][m["analysis_id"]]
            == (by_id[m["analysis_id"]]["analysis_version"])
        )
    index = json.loads((Path(settings.library_dir) / "index.json").read_text("utf-8"))
    assert index["samples"]["pune-kasba"]["pipeline_version"] == pipeline.PIPELINE_VERSION


def test_reindex_rebuilds_headline_when_an_analysis_version_changes(
    ingested: pipeline.IngestResult, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    from pingala_analysis import get

    assert pipeline.reindex_library(settings) == []  # nothing stale right after ingest
    monkeypatch.setattr(type(get("form.fsi")), "version", "9.9.9")
    assert pipeline.reindex_library(settings) == ["pune-kasba"]
    d = Path(settings.library_dir) / "samples" / "pune-kasba"
    entry = json.loads((d / "knowledge.json").read_text("utf-8"))
    assert entry["headline"]["analysis_versions"]["form.fsi"] == "9.9.9"
    metrics = json.loads((d / "metrics.json").read_text("utf-8"))
    assert {m["analysis_version"] for m in metrics if m["analysis_id"] == "form.fsi"} == {"9.9.9"}
    fv = json.loads((d / "form_vector.json").read_text("utf-8"))
    assert fv["version_stamp"]["analysis_versions"]["form.fsi"] == "9.9.9"
    assert pipeline.reindex_library(settings) == []  # idempotent once current
    store = InMemoryStore()
    load_seed(store, analysed_dir=Path(settings.library_dir))
    record = store.get(ingested.sample["id"])
    assert record is not None
    assert record.metadata["headline"]["analysis_versions"]["form.fsi"] == "9.9.9"


def test_reindex_migrates_legacy_samples(
    ingested: pipeline.IngestResult, settings: Settings
) -> None:
    """A 1.2.0-era sample (absolute file:// URIs, no layers manifest) is brought to 1.3.0."""
    d = Path(settings.library_dir) / "samples" / "pune-kasba"
    sample = json.loads((d / "sample.json").read_text("utf-8"))
    del sample["layers"]
    for ds in sample["datasets"]:
        key = ds["storage_uri"].removeprefix("store://")
        ds["storage_uri"] = (Path(settings.raw_data_root) / key).resolve().as_uri()
    (d / "sample.json").write_text(json.dumps(sample), "utf-8")
    assert pipeline.reindex_library(settings) == ["pune-kasba"]
    migrated = json.loads((d / "sample.json").read_text("utf-8"))
    assert _errors("CitySample", migrated) == []
    assert all(ds["storage_uri"].startswith("store://osm/") for ds in migrated["datasets"])
    assert migrated["layers"]["uri"] == "store://samples/pune-kasba/layers.json"


def test_uncurated_key_needs_place_metadata(make_adapter: Any, settings: Settings) -> None:
    tile = Tile.parse("somewhere-new", "73.805361,18.5187757,73.8081839,18.5215045")
    with pytest.raises(PingalaError) as err:
        run_ingest(IngestRequest(name="New", tile=tile), settings, adapter=make_adapter())
    assert "--city" in err.value.message and "--climate" in err.value.message
    ok = run_ingest(
        IngestRequest(
            name="New", tile=tile, city="Pune", country="IN", region="south_asia", climate_zone="Aw"
        ),
        settings,
        adapter=make_adapter(),
    )
    assert ok.sample["style_tags"] == [] and is_valid("CitySample", ok.sample)


def test_guards_large_tiles_and_garbled_names(make_adapter: Any, settings: Settings) -> None:
    big = Tile.parse("pune-kasba", "73.80,18.50,73.84,18.54")
    with pytest.raises(PingalaError, match="Keep tiles under"):
        run_ingest(IngestRequest(name="Big", tile=big), settings, adapter=make_adapter())
    tile = Tile.parse("pune-kasba", "73.805361,18.5187757,73.8081839,18.5215045")
    with pytest.raises(PingalaError, match="garbled"):
        run_ingest(
            IngestRequest(name="Pune \ufffd Kasba", tile=tile), settings, adapter=make_adapter()
        )
    named = run_ingest(IngestRequest(name="", tile=tile), settings, adapter=make_adapter())
    assert named.sample["name"] == "Pune — Kasba Peth"  # curated name when --name is omitted


def test_report_is_self_contained(ingested: pipeline.IngestResult, settings: Settings) -> None:
    path = write_report(Path(settings.library_dir), Path(settings.reports_dir) / "library.html")
    text = path.read_text("utf-8")
    assert "© OpenStreetMap contributors, ODbL" in text
    assert text.count('<svg class="plan"') == 1
    assert "Typical block" in text and "hatched = height estimated" in text
    assert not re.search(r"""(src|href)=["']https?://""", text)  # no external resources
    assert "<script" not in text
    assert "Licence records (7)" in text
    empty = render_report([])
    assert "No analysed tiles yet" in empty
    assert load_library_samples(Path(settings.library_dir) / "nope") == []


def test_cli_ingest_and_report_smoke(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, make_adapter: Any
) -> None:
    from pingala_common import cli

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("RAW_DATA_ROOT", str(tmp_path / "raw"))
    monkeypatch.setenv("LIBRARY_DIR", str(tmp_path / "library"))
    monkeypatch.setenv("REPORTS_DIR", str(tmp_path / "reports"))
    reset_settings()
    monkeypatch.setattr(pipeline, "default_adapter", lambda settings, refresh=False: make_adapter())
    runner = CliRunner()
    result = runner.invoke(
        cli.app,
        ["ingest", "--key", "pune-kasba", "--bbox", "73.805361,18.5187757,73.8081839,18.5215045"],
    )
    assert result.exit_code == 0, result.output
    assert "Added to the library" in result.output and "licence records" in result.output
    assert (tmp_path / "reports" / "library.html").is_file()
    listed = runner.invoke(cli.app, ["library", "list"])
    assert (
        listed.exit_code == 0
        and "pune-kasba" in listed.output
        and "synthetic-seed" in listed.output
    )
    report = runner.invoke(cli.app, ["library", "report", "--out", str(tmp_path / "r.html")])
    assert report.exit_code == 0 and (tmp_path / "r.html").is_file()
    bad = runner.invoke(cli.app, ["ingest", "--key", "x", "--bbox", "1,2,3"])
    assert bad.exit_code == 1 and "four numbers" in bad.output and "Traceback" not in bad.output
    reset_settings()
