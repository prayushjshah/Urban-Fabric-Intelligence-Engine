"""DCPR yield benchmark runner: before/after rows on the Mumbai demo (one seed, fast)."""

from __future__ import annotations

import json
from pathlib import Path

from pingala_kernel.stages import s4_massing

from benchmarks.runner import dcpr_yield


def test_after_beats_before_with_full_compliance(tmp_path: Path) -> None:
    out = tmp_path / "yield.json"
    assert dcpr_yield.main(["--seeds", "42", "--repeats", "1", "--json", str(out)]) == 0
    rows = {r["config"]: r for r in json.loads(out.read_text(encoding="utf-8"))["rows"]}
    before = rows["before (options off)"]
    after = rows["+ block typologies (default, RFC-0013)"]
    # kernel 0.1.0 on seed 42 made 0.73; RFC-0021 moved it to 0.837, where it reproduces. Stage 1
    # now delivers the pedestrian share the intent states (chosen by length, and a four-level
    # hierarchy takes its lanes from the streets that were not chosen), so the street classes on
    # this seed differ and the layout with them. What this row is for — the options-off baseline
    # the later configurations are compared against — is unchanged.
    assert before["fsi_mean"] == 0.837
    assert rows["amalgamation + podium"]["fsi_mean"] >= 1.2  # kernel 0.5.0 massing
    assert after["fsi_mean"] >= 1.1  # kernel 0.6.0: gaps grow with height (RFC-0013)
    assert after["pass_rate"] == 1.0
    # the kernel 0.1.0 baseline does not repair spacing: since the owner's 12 m floor between
    # buildings above 24 m (2026-09-22) its close pairs are hard warnings, never silent
    assert before["pass_rate"] == 0.0
    assert after["permissible_fsi"] == 2.4
    assert after["share_of_permissible"] <= 1.0


def test_length_sweep_restores_the_constant() -> None:
    old = s4_massing.MAX_AMALGAMATED_BUILDING_LENGTH_M
    with dcpr_yield.max_length(0):
        assert s4_massing.MAX_AMALGAMATED_BUILDING_LENGTH_M > 1000
    assert old == s4_massing.MAX_AMALGAMATED_BUILDING_LENGTH_M


def test_markdown_table_has_one_row_per_config() -> None:
    row = dcpr_yield.Row("x", None, 1, 1.0, 1.0, 1.0, 2.4, 0.417, 1.0, 0.3, 10.0, 19.0, 0)
    table = dcpr_yield.markdown([row, row])
    assert table.count("\n| x |") == 2
