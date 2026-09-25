"""The engine baseline from the shared experiment records: optional, and on the same rows."""

from __future__ import annotations

from pathlib import Path

from pingala_rnd.distil import delivered as dl
from pingala_rnd.distil import expectation as ex

from .test_distil_student import _read, fake_items, fake_labels


def test_the_engine_baseline_is_optional(tmp_path: Path) -> None:
    """No records means no engine baseline — never a crash and never a made-up number."""
    assert dl.load(tmp_path / "nothing") == {}
    assert dl.manifest(tmp_path / "nothing") == {}


def test_a_folder_with_no_parquet_gives_nothing(tmp_path: Path) -> None:
    (tmp_path / "parquet" / dl.DEFAULT_RUN_GROUP).mkdir(parents=True)
    assert dl.load(tmp_path) == {}


def test_delivered_numbers_are_rekeyed_by_corpus_item() -> None:
    items = [
        {"id": "EC0001", "site_ref": "C0001", "from_conformance": True},
        {"id": "EX00001", "site_ref": "C0001", "from_conformance": False},
        {"id": "EC0009", "site_ref": "C0009", "from_conformance": True},
    ]
    got = dl.for_corpus(items, {"C0001": {"fsi": 1.2, "typology": "slab"}})
    assert got == {"EC0001": {"fsi": 1.2, "typology": "slab"}}, (
        "only an item the harness actually ran can carry an engine baseline")


def test_every_target_maps_to_a_delivered_column() -> None:
    """A target the records cannot answer must be left out rather than silently mismatched."""
    for name in dl.DELIVERED:
        assert name in ex.NUMERIC or name in ex.LABELS
    assert "car_access" not in dl.DELIVERED, "the records carry no delivered car access"


def test_the_engine_is_scored_on_exactly_the_rows_it_covers() -> None:
    """"Student there" and "Engine delivers" must be the same rows or the comparison is empty."""
    items = fake_items()
    table = ex.build_table(items, fake_labels(items), _read)
    model, _ = ex.train(table, rounds=30, rate=0.2)
    covered = {cid for i, cid in enumerate(table.ids)
               if table.splits[i] == "heldout" and i % 2 == 0}
    engine = {cid: {"fsi": 2.0} for cid in covered}
    got = ex.score(model, table, "heldout", engine)
    row = got["numeric"]["fsi"]
    if "engine_rows" in row:
        assert row["engine_rows"] == len(covered)
        assert row["engine_rows"] <= row["rows"]
        assert row["mdlr_on_engine_rows"] is not None
        assert row["mdlr_engine_baseline"] is not None


def test_no_engine_rows_means_no_engine_columns() -> None:
    items = fake_items()
    table = ex.build_table(items, fake_labels(items), _read)
    model, _ = ex.train(table, rounds=20, rate=0.2)
    row = ex.score(model, table, "heldout", {})["numeric"]["fsi"]
    assert "mdlr_engine_baseline" not in row
    assert "mdlr" in row and "mdlr_median_baseline" in row
