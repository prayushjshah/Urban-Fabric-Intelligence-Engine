"""Incremental build (per-area units, fingerprints, removal), finalize, hooks, OpenGen."""

from __future__ import annotations

import json
from dataclasses import dataclass, replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest
from pingala_typology import build as build_mod
from pingala_typology import datahub as dh
from pingala_typology import hooks
from pingala_typology.build import BuildReport, build_areas, finalize
from pingala_typology.extract import AreaInput
from pingala_typology.store import Store, read_parquet


@dataclass
class FakeArea:
    id: str
    name: str
    status: str = "provisional"


@pytest.fixture
def fake_hub(
    monkeypatch: pytest.MonkeyPatch, terrace_area: AreaInput, detached_area: AreaInput
) -> dict[str, Any]:
    """Two Data Hub areas served from the synthetic fixtures (no database)."""
    areas = {
        "A1": FakeArea("01AAAAAAAAAAAAAAAAAAAAAAA1", "Testville - Terraces"),
        "A2": FakeArea("01AAAAAAAAAAAAAAAAAAAAAAA2", "Testville - Villas"),
    }
    inputs = {"A1": terrace_area, "A2": detached_area}
    calls: list[str] = []
    state: dict[str, Any] = {"fingerprint": {"A1": "sha256:1", "A2": "sha256:2"}}

    def list_areas(session: Any, ids: list[str] | None = None) -> list[FakeArea]:
        rows = sorted(areas.values(), key=lambda a: a.id)
        return [a for a in rows if not ids or a.id in ids]

    def area_input(session: Any, area: FakeArea, storage_root: Path, *, key: str) -> AreaInput:
        tag = "A1" if area.id.endswith("1") else "A2"
        calls.append(tag)
        return replace(
            inputs[tag],
            key=key,
            area_id=area.id,
            name=area.name,
            data_state=state["fingerprint"][tag],
            treated_as_validated=area.status != "verified",
            data_status=dh.data_status(area.status),
        )

    import pingala_datahub.precedents as precedents

    monkeypatch.setattr(dh, "list_areas", list_areas)
    monkeypatch.setattr(dh, "area_input", area_input)
    monkeypatch.setattr(
        precedents, "area_state", lambda session, area: SimpleNamespace(status=area.status)
    )
    return {"areas": areas, "calls": calls, "state": state}


def run(store: Store, **kw: Any) -> list[str]:
    outcomes = build_areas(None, store, storage_root=Path("."), **kw)
    return [o.action for o in outcomes]


def test_provisional_areas_need_the_flag(tmp_path: Path, fake_hub: dict[str, Any]) -> None:
    store = Store(tmp_path)
    assert run(store) == ["skipped", "skipped"]
    assert run(store, include_provisional=True) == ["built", "built"]
    meta = store.area_meta(store.area_keys()[0])
    assert meta["data_status"] == "provisional" and meta["treated_as_validated"] is True


def test_incremental_update(tmp_path: Path, fake_hub: dict[str, Any]) -> None:
    store = Store(tmp_path)
    assert run(store, include_provisional=True) == ["built", "built"]
    assert run(store, include_provisional=True) == ["unchanged", "unchanged"]
    fake_hub["state"]["fingerprint"]["A2"] = "sha256:2b"  # new data merged for A2 only
    assert run(store, include_provisional=True) == ["unchanged", "built"]
    assert run(store, include_provisional=True, force=True) == ["built", "built"]
    fake_hub["areas"]["A1"].status = "not_ready"  # e.g. rolled back / recollecting
    assert run(store, include_provisional=True) == ["removed", "unchanged"]
    assert len(store.area_keys()) == 1


def test_validated_area_is_built_without_the_flag(tmp_path: Path, fake_hub: dict[str, Any]) -> None:
    fake_hub["areas"]["A1"].status = "verified"
    store = Store(tmp_path)
    assert run(store) == ["built", "skipped"]
    blocks = read_parquet(store.area_dir(store.area_keys()[0]) / "blocks.parquet")
    assert {b["data_status"] for b in blocks} == {"validated"}
    assert not any(b["treated_as_validated"] for b in blocks)


def test_finalize_writes_dataset_profiles_and_manifest(
    tmp_path: Path, fake_hub: dict[str, Any]
) -> None:
    store = Store(tmp_path)
    report = BuildReport(
        areas=build_areas(None, store, storage_root=Path("."), include_provisional=True)
    )
    finalize(store, report, cept_path=tmp_path / "missing.jsonl")
    for name in (
        "blocks.parquet",
        "plots.parquet",
        "buildings.parquet",
        "profiles.jsonl",
        "manifest.json",
        "clusters.json",
    ):
        assert (tmp_path / name).exists(), name
    manifest = json.loads((tmp_path / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["areas"] == 2 and manifest["plots"] == report.plots > 0
    assert manifest["plots_by_origin"] == {"inferred_voronoi": report.plots}
    assert manifest["cept_records"] == 0
    profiles = [json.loads(x) for x in (tmp_path / "profiles.jsonl").read_text().splitlines()]
    typs = {p["typology"] for p in profiles}
    assert {"terrace_row", "detached_pavilion"} <= typs
    blocks = read_parquet(tmp_path / "blocks.parquet", ["block_id", "source", "licence_refs"])
    assert all(b["source"].startswith("datahub:") and b["licence_refs"] for b in blocks)


def test_hook_refresh_rebuilds_touched_areas(tmp_path: Path, fake_hub: dict[str, Any]) -> None:
    settings = SimpleNamespace(
        datahub_typology_refresh=True,
        pingala_typology_dir=tmp_path,
        data_root=tmp_path,
        pingala_rnd_treat_provisional_as_validated=True,
    )
    hooks.refresh(None, settings, [fake_hub["areas"]["A2"].id], "merge test")
    assert fake_hub["calls"] == ["A2"]
    assert (tmp_path / "profiles.jsonl").exists()
    off = SimpleNamespace(**{**vars(settings), "datahub_typology_refresh": False})
    hooks.refresh(None, off, [fake_hub["areas"]["A1"].id], "merge test")
    assert fake_hub["calls"] == ["A2"]


def test_hook_failures_never_raise(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*a: Any, **k: Any) -> Any:
        raise RuntimeError("disk full")

    monkeypatch.setattr(build_mod, "build_areas", boom)
    settings = SimpleNamespace(
        datahub_typology_refresh=True,
        pingala_typology_dir=tmp_path,
        data_root=tmp_path,
        pingala_rnd_treat_provisional_as_validated=False,
    )
    hooks.refresh(None, settings, ["X"], "merge test")  # logged, not raised


def test_collect_hook_only_in_rnd_mode() -> None:
    record = SimpleNamespace(lane="background", status="complete", request_id="R1")

    class NoDb:
        def session(self) -> Any:
            raise AssertionError("must not open a session")

    off = SimpleNamespace(
        datahub_typology_refresh=True, pingala_rnd_treat_provisional_as_validated=False
    )
    hooks.collect_hook(off, NoDb())(record)
    hooks.collect_hook(off, NoDb())(
        SimpleNamespace(lane="on_demand", status="complete", request_id="R2")
    )


def test_datahub_app_wires_the_hooks() -> None:
    from pingala_datahub.app import _typology_hooks

    on = SimpleNamespace(datahub_typology_refresh=True)
    wired = _typology_hooks(on, object())  # type: ignore[arg-type]
    assert wired is not None and set(wired) == {"merge", "rollback", "collect"}
    assert _typology_hooks(SimpleNamespace(datahub_typology_refresh=False), object()) is None  # type: ignore[arg-type]


def test_readonly_hub_refuses_missing_file(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        dh.ReadOnlyHub(tmp_path / "nope.db")
    assert dh.sqlite_path("sqlite:///D:/x/datahub.db") == Path("D:/x/datahub.db")


# ---------------------------------------------------------------------------------- OpenGen


def test_opengen_raster_blocks(tmp_path: Path) -> None:
    from PIL import Image
    from pingala_typology.opengen import city_blocks

    city = tmp_path / "Testcity"
    city.mkdir()
    img = np.zeros((200, 200, 3), np.uint8)
    img[:, :] = (0, 0, 0)
    for k in (0, 60, 120, 180):  # red street grid, 3 px wide
        img[k : k + 3, :] = (255, 0, 0)
        img[:, k : k + 3] = (255, 0, 0)
    grey = 140  # ~28.8 m
    img[70:80, 70:80] = (grey, grey, grey)  # two buildings in the block (63..119)^2
    img[70:80, 90:100] = (grey, grey, grey)
    Image.fromarray(img).save(city / "Testcity_raster.png")
    rows = city_blocks(city, m_per_px=3.125)
    inner = [r for r in rows if r["building_count"] == 2]
    assert len(inner) == 1
    r = inner[0]
    assert r["precision"] == "coarse" and r["licence_refs"] == ["urban_opengen_dataset_v2"]
    assert r["gap_median_m"] == pytest.approx(10 * 3.125, rel=0.15)
    assert r["footprint_median_m2"] == pytest.approx(100 * 3.125**2, abs=0.01)
    assert r["coverage"] == pytest.approx(200 / (57 * 57), rel=0.05)
    assert r["height_median_m"] == pytest.approx(4 + 40 * 96 / 155, abs=0.1)
    assert "setback_front_m" not in r  # rasters never give setbacks
