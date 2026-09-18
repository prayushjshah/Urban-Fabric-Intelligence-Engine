"""UPS 1.3.0 storage URIs in the Data Hub (RFC-0005 section 2b): stages and snapshots write
``store://<key>``, readers still accept legacy ``file://`` rows, and data migration 0003 rewrites
stored absolute ``file:///...`` URIs. Everything runs on temporary SQLite databases."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import sqlalchemy as sa
from pingala_common.errors import PingalaError
from pingala_common.storage import is_storage_uri
from pingala_datahub.db import downgrade, upgrade
from pingala_datahub.library import read_snapshot, write_snapshot

NOW = "2026-09-18 00:00:00"


def _db(tmp_path: Path, name: str) -> tuple[str, sa.Engine]:
    url = f"sqlite:///{(tmp_path / name).as_posix()}"
    upgrade(url, "0002")
    return url, sa.create_engine(url)


def _add_dataset(conn: sa.Connection, row_id: str, uri: str) -> None:
    conn.execute(
        sa.text(
            "INSERT INTO source_datasets (id, cell_key, layer, source_id, source_version,"
            " access_mode, licence, terms_url, attribution, collected_at, checksum, storage_uri,"
            " derived_only, missing, message, detail) VALUES (:id, 'g5:1:1', 'streets', 'osm',"
            " 'v', 'official_api', 'ODbL-1.0', 'https://x.test', 'a', :now,"
            " 'sha256:' || :zeros, :uri, 0, 0, '', '{}')"
        ),
        {"id": row_id, "uri": uri, "now": NOW, "zeros": "0" * 64},
    )


def _add_library(conn: sa.Connection, row_id: str, number: int, uri: str) -> None:
    conn.execute(
        sa.text(
            "INSERT INTO library_versions (id, cell_key, number, created_at, resolved_layers,"
            " checksum, provenance) VALUES (:id, 'g5:1:1', :n, :now, :uri, 'sha256:x', '{}')"
        ),
        {"id": row_id, "n": number, "now": NOW, "uri": uri},
    )


def _uris(engine: sa.Engine) -> dict[str, str]:
    with engine.connect() as conn:
        rows = conn.execute(sa.text("SELECT id, storage_uri FROM source_datasets")).all()
        rows += conn.execute(sa.text("SELECT id, resolved_layers FROM library_versions")).all()
    return {str(i): str(u) for i, u in rows}


def test_migration_0003_rewrites_file_uris_with_the_data_root(tmp_path: Path) -> None:
    data_root = tmp_path / "data"
    raw = (data_root / "raw").resolve()
    url, engine = _db(tmp_path, "hub.db")
    legacy = {
        "osm": (raw / "osm" / "cells" / "g5u-1-abc.json").as_uri(),
        # Overture keys contain their own /raw/ segment: the root, not the segment, decides.
        "ovt": (raw / "overture" / "2026-08" / "raw" / "g5_1_1.json").as_uri(),
        "s3": "s3://pingala/raw/x.json",
        "done": "store://ms_footprints/g5_1_1/payload-v1.json",
        "lib": (data_root.resolve() / "library" / "g5_1_1" / "v0001-L1.json").as_uri(),
    }
    with engine.begin() as conn:
        for key in ("osm", "ovt", "s3", "done"):
            _add_dataset(conn, key, legacy[key])
        _add_library(conn, "lib", 1, legacy["lib"])
    upgrade(url, "head", data_root=data_root)
    migrated = _uris(engine)
    assert migrated == {
        "osm": "store://osm/cells/g5u-1-abc.json",
        "ovt": "store://overture/2026-08/raw/g5_1_1.json",
        "s3": "s3://pingala/raw/x.json",
        "done": "store://ms_footprints/g5_1_1/payload-v1.json",
        "lib": "store://library/g5_1_1/v0001-L1.json",
    }
    assert all(is_storage_uri(u) for u in migrated.values())
    assert not any("Users" in u or ":/" in u.split("://", 1)[1] for u in migrated.values())
    # Downgrade with the root restores the absolute URIs of rows it can place.
    downgrade(url, "0002", data_root=data_root)
    back = _uris(engine)
    assert back["osm"] == legacy["osm"] and back["lib"] == legacy["lib"]
    assert back["s3"] == legacy["s3"]
    engine.dispose()


def test_migration_0003_without_a_root_uses_the_path_segments(tmp_path: Path) -> None:
    url, engine = _db(tmp_path, "hub2.db")
    with engine.begin() as conn:
        _add_dataset(conn, "a", "file:///D:/pingala-data/raw/osm/cells/x.json")
        _add_dataset(conn, "b", "file:///C:/elsewhere/payload.json")  # unrecognised: untouched
        _add_library(conn, "c", 1, "file:///D:/pingala-data/library/g5_1_1/v0001.json")
    upgrade(url, "head")
    assert _uris(engine) == {
        "a": "store://osm/cells/x.json",
        "b": "file:///C:/elsewhere/payload.json",
        "c": "store://library/g5_1_1/v0001.json",
    }
    engine.dispose()


def test_snapshots_are_store_uris_and_legacy_file_uris_still_read(tmp_path: Path) -> None:
    root = tmp_path / "data"
    uri, _ = write_snapshot(root, "g5:1:1", 1, {"layers": {"streets": {"features": []}}}, "L1")
    assert uri == "store://library/g5_1_1/v0001-L1.json"
    assert read_snapshot(uri, root)["layers"] == {"streets": {"features": []}}
    legacy = (root / "library" / "g5_1_1" / "v0001-L1.json").resolve().as_uri()
    assert read_snapshot(legacy, root)["layers"]["streets"] == {"features": []}
    moved = tmp_path / "old-root" / "snap.json"  # a legacy row outside today's root
    moved.parent.mkdir()
    moved.write_text(json.dumps({"layers": {}}), "utf-8")
    assert read_snapshot(moved.as_uri(), root) == {"layers": {}}
    with pytest.raises(PingalaError):
        read_snapshot("s3://bucket/library/x.json", root)
