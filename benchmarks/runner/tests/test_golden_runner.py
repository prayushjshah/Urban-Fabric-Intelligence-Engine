"""Golden-site suite content and regression runner."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pingala_analysis import ids
from pingala_schema import is_valid

from benchmarks.runner import golden

SUITE = golden.DEFAULT_SUITE


@pytest.fixture(scope="module")
def sites() -> list[golden.GoldenSite]:
    return golden.discover_sites(SUITE)


def test_ten_sites_with_required_files(sites: list[golden.GoldenSite]) -> None:
    assert [s.id for s in sites] == [f"GS-{i:02d}" for i in range(1, 11)]
    for s in sites:
        for name in ("brief.md", "boundary.geojson", "site.json", "expected.json", "README.md"):
            assert (s.path / name).is_file(), f"{s.id}/{name}"
        assert (s.path / "reference").is_dir()
        assert len(s.brief.split()) >= 60, f"{s.id}: brief too short"


def test_boundaries(sites: list[golden.GoldenSite]) -> None:
    kinds = []
    for s in sites:
        g = s.geometry
        assert g.is_valid, s.id
        area_ha = g.area / 10_000
        assert 0.5 <= area_ha <= 50, s.id
        assert s.site["area_ha"] == pytest.approx(area_ha, abs=1e-3)
        assert s.site["crs"] in {"EPSG:32642", "EPSG:32643"}
        kinds.append(g.geom_type)
        # plausible UTM coordinates for India (eastings 160-840 km, northings 0.8-3.8 Mm)
        minx, miny, maxx, maxy = g.bounds
        assert 160_000 < minx < maxx < 840_000 and 800_000 < miny < maxy < 3_800_000
    assert "MultiPolygon" in kinds
    irregular = [
        s.id
        for s in sites
        if s.geometry.geom_type == "Polygon"
        and s.geometry.area / s.geometry.minimum_rotated_rectangle.area < 0.9
    ]
    assert irregular, "expected at least one irregular polygon"


def test_site_json(sites: list[golden.GoldenSite]) -> None:
    jurisdictions = set()
    for s in sites:
        jurisdictions.add(s.site["jurisdiction"])
        assert s.site["code_pack"]["id"] == s.site["jurisdiction"]
        assert is_valid("UserLimits", s.site["user_limits"]), s.id
    assert jurisdictions == {"udcpr", "gdcr"}


def test_expected_ranges(sites: list[golden.GoldenSite]) -> None:
    known = set(ids())
    for s in sites:
        metrics = s.expected["metrics"]
        assert "form.fsi" in metrics and "form.open_space.ratio" in metrics
        for metric_id, rng in metrics.items():
            assert metric_id in known, f"{s.id}: {metric_id}"
            assert rng["min"] <= rng["max"]
        limits = s.site["user_limits"]
        assert metrics["form.fsi"]["max"] <= limits["fsi_max"] + 1e-9
        assert metrics["form.fsi"]["hard"] is True
        if "form.height.max" in metrics:
            assert metrics["form.height.max"]["max"] <= limits["height_max_m"] + 1e-9


def test_mock_provider_fits_site(sites: list[golden.GoldenSite]) -> None:
    site = next(s for s in sites if s.id == "GS-07")
    variant, context = golden.mock_provider(site)
    assert is_valid("DesignVariant", variant)
    assert is_valid("SiteContext", context)
    minx, _, maxx, _ = site.geometry.bounds
    xs = [c[0] for e in variant["network"]["edges"] for c in e["geometry"]["coordinates"]]
    assert minx - 1e-3 <= min(xs) and max(xs) <= maxx + 1e-3


def test_run_is_deterministic_and_reports(tmp_path: Path, sites: list[golden.GoldenSite]) -> None:
    subset = sites[:3]
    a = golden.run_suite(subset, golden.mock_provider, "mock")
    b = golden.run_suite(subset, golden.mock_provider, "mock")
    assert a["sites"] == b["sites"]
    assert golden.compare(a, b) == []
    json_path, md_path = golden.write_report(a, [], tmp_path, "t")
    assert json.loads(json_path.read_text(encoding="utf-8"))["summary"]["sites"] == 3
    assert "| GS-01 |" in md_path.read_text(encoding="utf-8")


def _fake_report(score: float, passed: bool) -> dict[str, object]:
    check = {
        "analysis_id": "form.fsi",
        "value": 2.0,
        "min": 1.0,
        "max": 2.5,
        "hard": True,
        "passed": passed,
        "estimated": False,
    }
    return {"sites": [{"site_id": "GS-01", "score": score, "checks": [check]}]}


def test_compare_flags_regressions() -> None:
    assert golden.compare(_fake_report(1.0, True), None) == []
    assert golden.compare(_fake_report(1.0, True), _fake_report(0.5, False)) == []
    regressions = golden.compare(_fake_report(0.0, False), _fake_report(1.0, True))
    assert len(regressions) == 2
    assert golden.compare({"sites": []}, _fake_report(1.0, True)) == [
        "GS-01: missing from current run"
    ]


def test_main_exit_codes(tmp_path: Path) -> None:
    out = tmp_path / "reports"
    args = ["--suite", str(SUITE), "--out", str(out), "--sites", "GS-01,GS-08"]
    assert golden.main(args) == 0  # first run: baseline
    assert golden.main(args) == 0  # unchanged: no regression

    baseline = json.loads((out / "golden-latest.json").read_text(encoding="utf-8"))
    for site in baseline["sites"]:
        site["score"] = 1.0
        for check in site["checks"]:
            check["passed"] = True
    improved = tmp_path / "better.json"
    improved.write_text(json.dumps(baseline), encoding="utf-8")
    assert golden.main([*args, "--baseline", str(improved)]) == 1


def test_unknown_site_and_provider() -> None:
    with pytest.raises(ValueError):
        golden.discover_sites(SUITE, ["GS-99"])
    with pytest.raises(ValueError):
        golden.load_provider("not-a-provider")
