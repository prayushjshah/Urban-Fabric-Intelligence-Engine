"""Registry contract, FormVector, and re-analysis of UPS DesignVariant fixtures."""

from __future__ import annotations

import pytest
from analysis_fixtures import grid_context
from pingala_analysis import (
    FEATURE_INDEX,
    Analysis,
    AnalysisContext,
    AnalysisError,
    Normalisation,
    Result,
    catalogue,
    form_vector,
    get,
    ids,
    register,
    run,
    run_many,
)
from pingala_analysis.registry import log_minmax, minmax
from pingala_schema import factories, is_valid

EXPECTED_IDS = {
    "form.block.mean_area",
    "form.block.shape_compactness",
    "form.street.median_width",
    "form.street.width_distribution",
    "form.network.intersection_density",
    "form.building.coverage",
    "form.fsi",
    "form.height.mean",
    "form.height.std",
    "form.height.max",
    "form.open_space.ratio",
    "form.street.hw_ratio",
    "form.network.orientation_entropy",
}


def test_catalogue_is_schema_valid_and_complete() -> None:
    entries = catalogue()
    assert {e["id"] for e in entries} >= EXPECTED_IDS
    assert [e["id"] for e in entries] == sorted(e["id"] for e in entries)
    for entry in entries:
        assert is_valid("Analysis", entry), entry["id"]
    assert get("form.street.width_distribution").output_kind == "distribution"


def test_unknown_analysis() -> None:
    with pytest.raises(AnalysisError):
        run("form.nope", grid_context())


def test_duplicate_id_rejected() -> None:
    class Dupe(Analysis):
        id = "form.fsi"
        category = "form"
        title = "dupe"
        inputs = ("buildings",)
        unit = "ratio"

        def compute(self, ctx: AnalysisContext) -> Result:
            return Result(scalar=0.0)

    with pytest.raises(AnalysisError):
        register(Dupe)
    assert type(get("form.fsi")).__name__ == "FloorSpaceIndex"


def test_invalid_metadata_rejected() -> None:
    class Bad(Analysis):
        id = "Bad Id"
        category = "form"
        title = "bad"
        inputs = ("buildings",)
        unit = "ratio"

        def compute(self, ctx: AnalysisContext) -> Result:
            return Result(scalar=0.0)

    with pytest.raises(ValueError):
        register(Bad)
    assert "Bad Id" not in ids()


def test_normalisation() -> None:
    assert Normalisation().apply(1.7) == 1.0
    assert minmax(0, 40).apply(10) == pytest.approx(0.25)
    assert log_minmax(100, 100_000).apply(10_000) == pytest.approx(2 / 3)
    assert log_minmax(100, 100_000).apply(0) == 0.0
    assert Normalisation("zscore", (("mean", 5.0), ("std", 1.0))).apply(5.0) == pytest.approx(0.5)


def test_form_vector_grid() -> None:
    fv = form_vector(grid_context())
    assert is_valid("FormVector", fv)
    assert len(fv["features"]) == len(FEATURE_INDEX)
    assert len(set(FEATURE_INDEX)) == len(FEATURE_INDEX)
    assert all(0.0 <= f <= 1.0 for f in fv["features"])
    assert fv["estimated_mask"] == [False] * len(FEATURE_INDEX)
    i = FEATURE_INDEX.index("form.block.mean_area")
    assert fv["features"][i] == pytest.approx(2 / 3, abs=1e-6)  # log10(1e4) in [2, 5]


def test_form_vector_estimated_mask() -> None:
    fv = form_vector(grid_context(height_estimated=True))
    flagged = {name for name, m in zip(FEATURE_INDEX, fv["estimated_mask"], strict=True) if m}
    assert flagged == {
        "form.height.mean",
        "form.height.std",
        "form.height.max",
        "form.street.hw_ratio",
    }


@pytest.fixture(scope="module")
def variant_ctx() -> AnalysisContext:
    return AnalysisContext.from_design_variant(factories.design_variant(), factories.site_context())


def test_variant_metrics_are_valid_and_match_generator_metrics(
    variant_ctx: AnalysisContext,
) -> None:
    variant = factories.design_variant()
    results = run_many(variant_ctx)
    assert set(results) == set(ids())
    for mv in results.values():
        assert is_valid("MetricValue", mv)
        assert mv["subject_id"] == variant["id"]
        assert mv["estimated"] is False
    # Honest re-analysis: the shared catalogue agrees with what the generator reports.
    assert results["form.fsi"]["scalar"] == pytest.approx(
        variant["metrics"]["fsi_achieved"], abs=1e-3
    )
    assert results["form.open_space.ratio"]["scalar"] == pytest.approx(
        variant["metrics"]["open_space_ratio"], abs=1e-3
    )
    assert results["form.block.mean_area"]["scalar"] == pytest.approx(90 * 82)
    assert results["form.street.median_width"]["scalar"] == pytest.approx(9.0)
    assert results["form.height.max"]["scalar"] == pytest.approx(
        max(b["height_m"] for b in variant["buildings"])
    )


def test_variant_form_vector_and_determinism(variant_ctx: AnalysisContext) -> None:
    fv1 = form_vector(variant_ctx)
    fv2 = form_vector(
        AnalysisContext.from_design_variant(factories.design_variant(), factories.site_context())
    )
    assert is_valid("FormVector", fv1)
    assert fv1 == fv2


def test_variant_without_site_uses_bbox() -> None:
    ctx = AnalysisContext.from_design_variant(factories.design_variant())
    assert ctx.tile_area_m2 > 0
    assert is_valid("MetricValue", run("form.building.coverage", ctx))


def test_form_vector_records_analysis_versions() -> None:
    """RFC-0005: every feature analysis version is stamped (analysis_catalogue kept until 2.0)."""
    from pingala_analysis import analysis_versions, feature_analysis_versions, get
    from pingala_schema import UPS_VERSION

    fv = form_vector(grid_context())
    stamp = fv["version_stamp"]
    assert stamp["schema"] == UPS_VERSION and stamp["analysis_catalogue"]
    assert stamp["analysis_versions"] == feature_analysis_versions()
    assert stamp["analysis_versions"]["form.network.orientation_entropy"] == "0.2.0"
    assert set(stamp["analysis_versions"]) == {n.split("[")[0] for n in FEATURE_INDEX}
    assert analysis_versions(["form.fsi"]) == {"form.fsi": get("form.fsi").version}
    custom = form_vector(grid_context(), version_stamp={"schema": "1.3.0", "kernel": "0.2.0"})
    assert custom["version_stamp"]["kernel"] == "0.2.0"
    assert custom["version_stamp"]["analysis_versions"] == stamp["analysis_versions"]


def test_podium_variant_fsi_matches_plain_variant() -> None:
    """RFC-0007: adding a parking podium under a tower leaves FSI unchanged (no FSI for parking)."""
    site = factories.site_context()
    plain = AnalysisContext.from_design_variant(factories.design_variant(), site)
    podium = AnalysisContext.from_design_variant(
        factories.podium_variant(), factories.site_context()
    )
    assert [b.structure for b in podium.buildings].count("podium") == 1
    assert podium.buildings[0].base_m == pytest.approx(3.2)
    assert run("form.fsi", podium)["scalar"] == pytest.approx(run("form.fsi", plain)["scalar"])
    assert (
        run("form.building.coverage", podium)["scalar"]
        > run("form.building.coverage", plain)["scalar"]
    )
