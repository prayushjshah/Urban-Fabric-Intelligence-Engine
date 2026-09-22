"""What the user states binds; a named place leads the form (owner, 2026-09-22; RFC-0020).

Against the committed fixture library (``tests/conftest.py``), no model:

- a stated maximum height in metres is read and becomes the height cap with user provenance;
- a stated FSI stays the target (never clamped to the library's range);
- a named place resolves to one lead place whose measured form the intent takes (block size,
  chamfered corners), and "superblocks" sets ``network.superblock``;
- a chat edit that states values ("make it FSI 7", "max height 200 m", "perimeter blocks with
  courtyards", "Barcelona superblocks") sets them with user provenance through the rules reader;
- a value edited on Review (a catalogue patch) becomes a clamped user change, and the uses stay
  balanced.
"""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient
from pingala_intent import app, places
from pingala_intent.app import retrieve
from pingala_intent.builder import Builder, data_context
from pingala_intent.edits import REVIEW_NOTE, catalogue, value_patch
from pingala_intent.signals import read_brief_rules, read_height_max_m, stated_height_max
from pingala_intent.stated_edits import stated_changes
from pingala_knowledge.store import Filters
from pingala_schema import iter_errors
from pingala_schema.factories import fid, site_context

#: a site with no code pack and no limits of the user's own (only the safety floors bind)
SITE = {
    k: v
    for k, v in site_context(label="user-values-bind").items()
    if k not in ("code_pack", "buildable_envelope")
} | {"user_limits": {}, "hard_constraints": []}


def build(brief: str, site: dict[str, Any] | None = None) -> dict[str, Any]:
    site = SITE if site is None else site
    signals = read_brief_rules(brief)
    store = app.knowledge_store()
    chosen = retrieve(store, brief, signals)
    data = data_context(chosen, signals, store=store, brief_text=brief, site_context=site)
    intent: dict[str, Any] = Builder(
        chosen, signals, None, data=data, brief_text=brief, site_context=site
    ).build(
        project_id=fid("p"),
        brief_id=fid(f"b:{brief}"),
        site_context_id=site["id"],
        model_id="rules:brief-reader-v1",
    )
    assert not list(iter_errors("DesignIntent", intent))
    return intent


def library() -> list[Any]:
    store = app.knowledge_store()
    return [r for sid in store.list_ids(Filters()) if (r := store.get(sid)) is not None]


# ------------------------------------------------------------------ stated values in a brief


@pytest.mark.parametrize(
    ("text", "metres"),
    [
        ("max height 200 m, FSI 5", 200.0),
        ("Maximum height of 60 metres", 60.0),
        ("no taller than 90m please", 90.0),
        ("towers up to 120 m tall", 120.0),
        ("200 m maximum height", 200.0),
        ("height limit 150 ft", 45.7),
        ("a 30 m wide street and a 20 m maximum setback", None),
        ("20 storeys", None),
    ],
)
def test_height_in_metres_is_read(text: str, metres: float | None) -> None:
    assert read_height_max_m(text.lower()) == metres


def test_the_lower_of_metres_and_storeys_binds() -> None:
    assert stated_height_max({"height_max_m": 200.0, "storeys_max": 40}) == (128.0, "40 storeys")
    assert stated_height_max({"height_max_m": 90.0}) == (90.0, "90 m")
    assert stated_height_max({}) is None


def test_stated_height_and_fsi_bind_in_the_intent() -> None:
    intent = build("max height 200 m, FSI 5")
    m = intent["massing"]
    assert m["height_max"]["value"] == 200.0
    assert m["height_max"]["provenance"]["source"] == "user"
    assert "200 m" in m["height_max"]["provenance"]["note"]
    assert m["fsi_target"]["value"] == 5.0
    assert m["fsi_target"]["provenance"]["source"] == "user"


def test_a_stated_fsi_above_every_measured_place_is_kept() -> None:
    """The library's highest measured FSI (4.86) is not a cap on what the user asks for."""
    intent = build("FSI 7 residential towers")
    assert intent["massing"]["fsi_target"]["value"] == 7.0
    assert intent["massing"]["fsi_target"]["provenance"]["source"] == "user"


# ------------------------------------------------------------------ named places lead the form


def test_like_barcelona_takes_the_eixample() -> None:
    intent = build("like Barcelona")
    assert [p["name"] for p in intent["precedents"]] == [
        next(r.name for r in library() if r.key == "dh-barcelona-eixample")
    ]
    blocks = intent["blocks"]
    # the Eixample's measured typical block (13,258 m2), within its interquartile spread
    assert blocks["size_min"]["value"] < 13258 < blocks["size_max"]["value"] * 1.3
    chamfer = blocks["corner_chamfer_m"]
    assert chamfer["value"] == pytest.approx(19.7, abs=0.5)
    assert chamfer["provenance"]["source"] == "data"
    assert chamfer["provenance"]["data_ref"]["datasets"][0]["kind"] == "layer_stats"
    assert "superblock" not in intent["network"]


def test_barcelona_superblocks_without_like() -> None:
    """The rule reader finds the place in the text itself ("Barcelona superblocks")."""
    intent = build("Barcelona superblocks")
    assert "Eixample" in intent["precedents"][0]["name"]
    sb = intent["network"]["superblock"]
    assert sb["value"] == 3
    assert sb["provenance"]["source"] == "user"


def test_names_in_the_text_and_district_aliases() -> None:
    lib = library()
    assert places.names_in("Paris Haussmann blocks", lib)[:2] == ["Paris", "Haussmann"]
    named = places.resolve(places.names_in("Paris Haussmann blocks", lib), lib)
    assert named is not None and named.lead is not None
    assert named.lead.key == "dh-paris-haussmannian-9th-arrondissement"
    manhattan = places.resolve(["Manhattan"], lib, read_brief_rules("Manhattan grid towers"))
    assert manhattan is not None and manhattan.level == "district"
    assert {r.city for r in manhattan.records} == {"New York"}
    # lowercase words are not places in a brief (a chat edit may use any case)
    assert places.names_in("a paris of blocks", lib) == []
    assert places.names_in("make it like paris", lib, any_case=True) == ["Paris"]


def test_a_place_not_in_the_library_is_said() -> None:
    lib = library()
    assert places.resolve(["Atlantis"], lib) is None
    assert places.unmatched(["Atlantis", "Barcelona"], lib) == ["Atlantis"]


# ------------------------------------------------------------------ chat edits that state values


def _corners(sample_id: str) -> dict[str, Any] | None:
    from pingala_intent import builder

    st = builder.default_layer_stats().by_sample_id().get(sample_id)
    return dict(st.block_corners) if st is not None and st.block_corners else None


def test_stated_edit_values() -> None:
    lib = library()
    fsi = stated_changes("make it FSI 7", lib, _corners)
    assert [(c.path, c.value) for c in fsi.changes] == [("/massing/fsi_target", 7.0)]
    h = stated_changes("max height 200 m", lib, _corners)
    assert [(c.path, c.value) for c in h.changes] == [("/massing/height_max", 200.0)]
    typ = stated_changes("make these perimeter blocks with courtyards", lib, _corners)
    assert ("/blocks/typology", "closed_perimeter_block") in [(c.path, c.value) for c in typ.changes]
    sb = {c.path: c.value for c in stated_changes("give me Barcelona superblocks", lib, _corners).changes}
    assert sb["/network/superblock"] == 3
    assert sb["/blocks/typology"] == "closed_perimeter_block"
    assert sb["/blocks/corner_chamfer_m"] == pytest.approx(19.7, abs=0.5)
    assert 12000 < float(sb["/blocks/size_max"]) < 14000


@pytest.fixture
def client() -> TestClient:
    return TestClient(app.create_app())


def _create(c: TestClient, brief: str) -> dict[str, Any]:
    r = c.post(
        "/intents",
        json={
            "brief_id": fid(f"brief:{brief}"),
            "site_context_id": SITE["id"],
            "brief_text": brief,
            "site_context": SITE,
        },
    )
    assert r.status_code == 201, r.text
    body: dict[str, Any] = r.json()
    return body.get("payload", body)


def _edit(c: TestClient, intent: dict[str, Any], **body: Any) -> tuple[int, dict[str, Any]]:
    r = c.post(f"/intents/{intent['id']}/edits", json=body)
    data: dict[str, Any] = r.json()
    return r.status_code, data.get("payload", data)


MEDIEVAL = "A medieval European city with a modern twist that supports car traffic"


def test_make_it_fsi_7_through_the_rules_reader(client: TestClient) -> None:
    parent = _create(client, MEDIEVAL)
    status, child = _edit(client, parent, text="make it FSI 7")
    assert status == 201, child
    node = child["massing"]["fsi_target"]
    assert node["value"] == 7.0
    assert node["provenance"]["source"] == "user"
    assert "FSI" in child["change_summary"]


def test_max_height_200_through_the_rules_reader(client: TestClient) -> None:
    parent = _create(client, "Slender residential towers of 20 to 30 storeys in a park")
    assert parent["massing"]["height_max"]["value"] == 96.0
    status, child = _edit(client, parent, text="max height 200 m")
    assert status == 201, child
    assert child["massing"]["height_max"]["value"] == 200.0
    assert child["massing"]["height_max"]["provenance"]["source"] == "user"


def test_barcelona_superblocks_edit_sets_the_form(client: TestClient) -> None:
    parent = _create(client, MEDIEVAL)
    status, child = _edit(client, parent, text="give me Barcelona superblocks")
    assert status == 201, child
    assert child["network"]["superblock"]["value"] == 3
    assert child["network"]["superblock"]["unit"] == "count"
    assert child["blocks"]["typology"]["value"] == "closed_perimeter_block"
    assert child["blocks"]["corner_chamfer_m"]["value"] == pytest.approx(19.7, abs=0.5)
    assert "Eixample" in child["change_summary"]
    assert not list(iter_errors("DesignIntent", child))


# ------------------------------------------------------------------ values edited on Review


def test_review_patch_becomes_a_user_change(client: TestClient) -> None:
    parent = _create(client, MEDIEVAL)
    status, child = _edit(
        client,
        parent,
        patch=[
            {"op": "replace", "path": "/massing/fsi_target/value", "value": 7},
            {"op": "replace", "path": "/massing/height_max/value", "value": 200},
            {"op": "replace", "path": "/blocks/typology/value", "value": "tower_in_park"},
        ],
    )
    assert status == 201, child
    m = child["massing"]
    assert m["fsi_target"]["value"] == 7
    assert m["fsi_target"]["provenance"] == {
        "source": "user",
        "user_ref": {"user_id": m["fsi_target"]["provenance"]["user_ref"]["user_id"]},
        "note": REVIEW_NOTE,
    }
    assert m["height_max"]["value"] == 200
    assert child["blocks"]["typology"]["value"] == "tower_in_park"
    assert child["blocks"]["typology"]["provenance"]["source"] == "user"
    assert not list(iter_errors("DesignIntent", child))


def test_review_patch_is_clamped_and_uses_stay_balanced() -> None:
    intent = build("mixed-use housing with shops and offices")
    if "uses" not in intent:
        pytest.skip("no uses in this intent")
    from pingala_common.errors import PingalaError
    from pingala_intent.edits import Cap

    with pytest.raises(PingalaError):  # outside the schema's range: refused, as a raw patch is
        value_patch(
            intent,
            [{"op": "replace", "path": "/massing/fsi_target/value", "value": 42}],
            {},
            fid("user:review"),
        )
    got = value_patch(
        intent,
        [
            {"op": "replace", "path": "/massing/fsi_target/value", "value": 7},
            {"op": "replace", "path": "/uses/shares/commercial/value", "value": 0.3},
        ],
        {"/massing/fsi_target": [Cap("max", 5.0, "user")]},  # the user's own FSI limit
        fid("user:review"),
    )
    by_path = {op["path"]: op["value"] for op in got.patch}
    assert by_path["/massing/fsi_target"]["value"] == 5.0  # held by the user's limit, said
    assert "your limit" in got.summary
    assert by_path["/uses/shares/commercial"]["value"] == 0.3
    from pingala_common.jsonpatch import apply_patch
    from pingala_intent.edits import balance_uses

    child = apply_patch(intent, got.patch)
    balance_uses(child, "Changed on Review.", fid("user:review"))
    shares = child["uses"]["shares"]
    total = sum(float(v["value"]) for v in shares.values())
    assert total == pytest.approx(1.0, abs=1e-6)


def test_catalogue_lists_typology_superblock_and_chamfer_for_review() -> None:
    intent = build(MEDIEVAL)
    paths = {e.path for e in catalogue(intent, every=True)}
    assert {"/blocks/typology", "/network/superblock", "/blocks/corner_chamfer_m"} <= paths
