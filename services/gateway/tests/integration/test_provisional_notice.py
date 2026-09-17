"""T017 (SC-002): designs made on provisional local data carry the notice in the bundle and inside
every exported file, the guideline book included; checked data carries none."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from pingala_common.storage import LocalStorage
from pingala_gateway.exports import DATA_NOTICE, FILE_NAMES, build_bundle, pending_bundle
from pingala_schema import factories as f
from pingala_schema import iter_errors
from pingala_schema.invariants import check_export_data_notice

ALL_FORMATS = list(FILE_NAMES)


def _variant(status: str) -> dict[str, Any]:
    variant = f.design_variant("GS-01", 42)
    variant["version_stamp"]["data_versions"] = f.local_data(status)["cells"]
    return variant


@pytest.mark.parametrize("formats", [ALL_FORMATS, ["geojson"], ["pdf_book"]])
def test_every_file_of_a_provisional_export_carries_the_notice(
    tmp_path: Path, formats: list[str]
) -> None:
    storage = LocalStorage(tmp_path)
    variant = _variant("provisional")
    bundle, keys = build_bundle(storage, f.fid("export:prov"), variant, formats)

    assert bundle["provisional_data"] is True and bundle["data_notice"] == DATA_NOTICE
    assert not list(iter_errors("ExportBundle", bundle))
    check_export_data_notice(variant, bundle)
    for fmt, key in keys.items():
        data = storage.get_bytes(key).decode("utf-8")
        if fmt == "geojson":
            properties = json.loads(data)["properties"]
            assert properties["data_notice"] == DATA_NOTICE
            assert properties["data_versions"] == variant["version_stamp"]["data_versions"]
        else:
            assert data.splitlines()[0] == f"NOTICE: {DATA_NOTICE}", fmt


def test_pending_bundle_already_says_it(tmp_path: Path) -> None:
    bundle = pending_bundle(f.fid("export:pending"), _variant("provisional"), ["pdf_book"])
    assert bundle["data_notice"] == DATA_NOTICE
    assert not list(iter_errors("ExportBundle", bundle))


def test_verified_or_no_local_data_has_no_notice(tmp_path: Path) -> None:
    storage = LocalStorage(tmp_path)
    for variant in (_variant("verified"), f.design_variant("GS-01", 42)):
        bundle, keys = build_bundle(storage, f.fid(f"export:{id(variant)}"), variant, ALL_FORMATS)
        assert "data_notice" not in bundle and "provisional_data" not in bundle
        for key in keys.values():
            assert "provisional local data" not in storage.get_bytes(key).decode("utf-8")
