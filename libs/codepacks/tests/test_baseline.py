"""RFC-0018 seam: the statutory FSI of a site only through the pack's own evaluation."""

from __future__ import annotations

from pingala_codepacks import evaluate
from pingala_codepacks.baseline import NOT_EVALUATED, baseline_fsi, baseline_text

INPUTS = {
    "area_type": "suburbs",
    "zone": "residential",
    "road_width_m": 18.0,
    "plot_area_m2": 61250.0,
}


def _site(**code_pack: object) -> dict[str, object]:
    return {
        "id": "site",
        "code_pack": {
            "id": "dcpr",
            "inputs": {k: v for k, v in INPUTS.items() if k != "zone"},
            "zone": "residential",
            **code_pack,
        },
        "hard_constraints": [],
    }


def test_baseline_is_the_packs_own_evaluation() -> None:
    expected = min(
        float(hc["value"])
        for hc in evaluate("dcpr", INPUTS, kinds={"fsi_max"}).hard_constraints
        if hc["kind"] == "fsi_max"
    )
    base = baseline_fsi(_site())
    assert base is not None
    assert base["value"] == expected
    assert base["pack"] == "dcpr" and base["label"] == "DCPR 2034" and base["scheme"] == "base"
    assert base["citations"][0]["clause"].startswith("Reg. 30")
    # what the encoded pack does not evaluate yet is always said next to the value
    assert base["conditions"] == [NOT_EVALUATED["dcpr"]]
    assert "base Table 12 only" in baseline_text(base) and "not yet evaluated" in baseline_text(
        base
    )


def test_no_pack_or_missing_input_gives_no_baseline() -> None:
    assert baseline_fsi(None) is None
    assert baseline_fsi({"id": "s", "hard_constraints": []}) is None
    assert baseline_fsi({"id": "s", "code_pack": {"id": "generic"}, "hard_constraints": []}) is None
    missing = _site(inputs={"area_type": "suburbs"})  # no road width: nothing is guessed
    assert baseline_fsi(missing) is None


def test_the_sites_evaluated_value_is_the_fallback() -> None:
    hc = {
        "id": "hc-fsi",
        "kind": "fsi_max",
        "value": 1.33,
        "provenance": {"source": "code", "code_ref": {"pack": "udcpr", "clause": "x"}},
    }
    site = {"id": "s", "code_pack": {"id": "not-a-pack"}, "hard_constraints": [hc]}
    base = baseline_fsi(site)
    assert base is not None and base["value"] == 1.33 and base["constraint_id"] == "hc-fsi"
    # a user's own FSI limit is not the code's baseline
    hc["provenance"] = {"source": "user"}
    assert baseline_fsi(site) is None
