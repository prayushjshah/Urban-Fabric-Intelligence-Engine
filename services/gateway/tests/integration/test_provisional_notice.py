"""T017 (SC-002): designs made on provisional local data carry the notice in the bundle and inside
every exported file, the guideline book included; checked data carries none."""

from __future__ import annotations

import io
import json
import re
import zipfile
from pathlib import Path
from typing import Any

import openpyxl
import pygltflib
import pypdf
import pytest
import rhino3dm
from pingala_common.storage import LocalStorage
from pingala_gateway.exports import DATA_NOTICE, FILE_NAMES, build_bundle, pending_bundle
from pingala_schema import factories as f
from pingala_schema import iter_errors
from pingala_schema.invariants import check_export_data_notice

ALL_FORMATS = list(FILE_NAMES)


def _squash(text: str) -> str:
    return re.sub(r"\s+", " ", text)


def _readable_text(fmt: str, data: bytes) -> str:
    """All text a reader of this format would see (binary formats opened with their own reader)."""
    if fmt == "3dm":
        doc = rhino3dm.File3dm.FromByteArray(data)
        notice: str = doc.Strings["pingala.data_notice"]
        del doc
        return notice
    if fmt == "gltf":
        return json.dumps(pygltflib.GLTF2.load_from_bytes(data).asset.extras)
    if fmt in ("obj", "xlsx"):
        archive = zipfile.ZipFile(io.BytesIO(data))
        if fmt == "obj":
            return archive.read("model.obj").decode("utf-8")
        wb = openpyxl.load_workbook(io.BytesIO(data))
        return " ".join(str(c) for ws in wb for row in ws.iter_rows(values_only=True) for c in row)
    if fmt == "pdf_book":
        reader = pypdf.PdfReader(io.BytesIO(data))
        return _squash(" ".join(page.extract_text() for page in reader.pages))
    return _squash(data.decode("utf-8"))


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
        data = storage.get_bytes(key)
        if fmt == "geojson":
            properties = json.loads(data)["properties"]
            assert properties["data_notice"] == DATA_NOTICE
            assert properties["data_versions"] == variant["version_stamp"]["data_versions"]
        else:
            assert _squash(DATA_NOTICE) in _readable_text(fmt, data), fmt


def test_pending_bundle_already_says_it(tmp_path: Path) -> None:
    bundle = pending_bundle(f.fid("export:pending"), _variant("provisional"), ["pdf_book"])
    assert bundle["data_notice"] == DATA_NOTICE
    assert not list(iter_errors("ExportBundle", bundle))


def test_verified_or_no_local_data_has_no_notice(tmp_path: Path) -> None:
    storage = LocalStorage(tmp_path)
    for variant in (_variant("verified"), f.design_variant("GS-01", 42)):
        bundle, keys = build_bundle(storage, f.fid(f"export:{id(variant)}"), variant, ALL_FORMATS)
        assert "data_notice" not in bundle and "provisional_data" not in bundle
        for fmt, key in keys.items():
            assert "provisional local data" not in _readable_text(fmt, storage.get_bytes(key))
