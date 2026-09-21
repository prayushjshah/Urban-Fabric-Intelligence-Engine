"""One scenario through the real pipeline on a synthetic area: valid, judged, deterministic."""

from __future__ import annotations

import pytest
from pingala_rnd import scenarios as sc
from pingala_rnd.library import open_store
from pingala_rnd.memory import Prior
from pingala_rnd.pipeline import build_intent, build_site, patch_intent, run_scenario


@pytest.fixture(scope="module")
def store(tmp_path_factory):
    return open_store(tmp_path_factory.mktemp("library"))  # seed library only


def _scenario(area, typology: str = "grid") -> dict:
    items = sc.generate([area], 12)
    return next(
        s for s in items if s["brief"]["typology"] == typology and s["brief"]["language"] == "en"
    )


def test_generic_site_carries_the_limits_as_user_limits(paris_area) -> None:
    s = _scenario(paris_area)
    site = build_site(s, paris_area)
    assert site["status"] == "constrained" and site["code_pack"]["id"] == "generic"
    kinds = {c["kind"]: c["provenance"]["source"] for c in site["hard_constraints"]}
    assert kinds["fsi_max"] == "user" and kinds["height_max"] == "user"
    assert site["context"]["adjacent_roads"] and site["context"]["neighbours"]


def test_mumbai_site_gets_the_dcpr_pack(mumbai_area) -> None:
    s = _scenario(mumbai_area)
    site = build_site(s, mumbai_area)
    assert site["code_pack"]["id"] == "dcpr"
    assert any(c["provenance"]["source"] == "code" for c in site["hard_constraints"])


def test_run_is_judged_and_deterministic(paris_area, store, reference) -> None:
    s = _scenario(paris_area)
    a, _ = run_scenario(s, paris_area, store, reference, n_options=3)
    b, _ = run_scenario(s, paris_area, store, reference, n_options=3)
    assert [o["content_hash"] for o in a.options] == [o["content_hash"] for o in b.options]
    assert [o["judge"]["gated_total"] for o in a.options] == [
        o["judge"]["gated_total"] for o in b.options
    ]
    for o in a.options:
        j = o["judge"]
        for k in ("compliance", "fidelity", "liveability", "diversity", "total", "gated_total"):
            assert 0.0 <= j[k] <= 1.0
        assert len(o["form_vec"]) == 22 and o["params"]
    assert len(a.scenario_record["brief_vec"]) > 0


def test_prior_shifts_only_precedent_set_parameters(paris_area, store) -> None:
    s = _scenario(paris_area)
    site = build_site(s, paris_area)
    intent = build_intent(s, site, store)
    before = {
        path: (intent[g][n]["value"], intent[g][n]["provenance"]["source"])
        for path, g, n in (("/massing/ground_coverage", "massing", "ground_coverage"),
                           ("/network/organicness", "network", "organicness"))
    }
    prior = Prior({"/massing/ground_coverage": 0.2, "/network/organicness": 0.9}, 1.0, ())
    changes = patch_intent(intent, prior)
    for path, (value, source) in before.items():
        _, g, n = path.split("/")
        if source in ("user", "code"):
            assert path not in changes and intent[g][n]["value"] == value
        else:
            assert path in changes and intent[g][n]["provenance"]["source"] == "default"


def test_context_streets_reach_the_kernel_and_the_judge(paris_area, store, reference) -> None:
    s = _scenario(paris_area)
    site = build_site(s, paris_area)
    assert site["context"]["streets"]  # UPS 1.4.0 (RFC-0012)
    bare = build_site(s, paris_area, with_context_streets=False)
    assert "streets" not in bare["context"]
    run, _ = run_scenario(s, paris_area, store, reference, n_options=2)
    judged = [o["judge"] for o in run.options]
    assert all(j["continuity_source"] in ("kernel", "rnd-vector") for j in judged)
    assert any(j["continuity_source"] == "kernel" for j in judged)


def test_run_with_a_prior_seeds_the_population(paris_area, store, reference) -> None:
    s = _scenario(paris_area)
    prior = Prior({"/massing/ground_coverage": 0.3, "/blocks/size_max": 6000.0}, 0.8, ())
    run, _ = run_scenario(s, paris_area, store, reference, prior=prior, n_options=4)
    assert run.scenario_record["prior"]["confidence"] == 0.8
    assert run.scenario_record["patched"]
