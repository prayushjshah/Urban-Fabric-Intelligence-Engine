"""The brief against itself, and the chat edits the rule fallback used to miss (2026-09-23).

Against the committed fixture library (``tests/conftest.py``), no model:

- a brief that contradicts itself ("FSI 6.5 but nothing taller than 8 m") becomes a conflict on
  the intent that names both statements, says which was followed and what it costs;
- a 2-storey brief still builds: the cap no longer scales the mean height below the UPS floor;
- the rule edit fallback applies a stated open-space share ("30% open space"), "make blocks
  smaller", "make it greener", "remove cars", "change the FSI to N" and "cap the buildings at
  N m" - the phrasings the conformance run showed it dropping;
- an edit that is understood but cannot be honoured says so, instead of "not understood".
"""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient
from pingala_intent import app
from pingala_intent.app import retrieve
from pingala_intent.builder import Builder, data_context
from pingala_intent.conflicts import add_brief_conflicts
from pingala_intent.signals import read_brief_rules
from pingala_schema import iter_errors
from pingala_schema.factories import fid, site_context

#: a site with no code pack and no limits of the user's own (only the safety floors bind)
SITE = {
    k: v
    for k, v in site_context(label="brief-conflicts").items()
    if k not in ("code_pack", "buildable_envelope")
} | {"user_limits": {}, "hard_constraints": []}

MEDIEVAL = "A medieval European city with a modern twist that supports car traffic"


def build(brief: str) -> dict[str, Any]:
    signals = read_brief_rules(brief)
    store = app.knowledge_store()
    chosen = retrieve(store, brief, signals)
    data = data_context(chosen, signals, store=store, brief_text=brief, site_context=SITE)
    intent: dict[str, Any] = Builder(
        chosen, signals, None, data=data, brief_text=brief, site_context=SITE
    ).build(
        project_id=fid("p"),
        brief_id=fid(f"b:{brief}"),
        site_context_id=SITE["id"],
        model_id="rules:brief-reader-v1",
    )
    assert not list(iter_errors("DesignIntent", intent))
    return intent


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


# ------------------------------------------------------------------ the brief against itself


def test_the_density_contradiction_is_a_conflict_on_the_intent() -> None:
    text = "We need FSI 6.5 but nothing taller than 8 m."
    intent = build(text)
    add_brief_conflicts(intent, text)
    messages = [c["message"] for c in intent["conflicts"]]
    assert any("FSI 6.5" in m and "8 m" in m and "followed" in m for m in messages), messages
    assert not list(iter_errors("DesignIntent", intent))


def test_the_car_contradiction_is_a_conflict_on_the_intent() -> None:
    text = "Car-free streets, but every plot must be reachable by car for deliveries."
    intent = build(text)
    add_brief_conflicts(intent, text)
    messages = [c["message"] for c in intent["conflicts"]]
    assert any("car-free" in m.lower() and "reach" in m.lower() for m in messages), messages
    assert intent["mobility"]["car_access_level"]["value"] == "none"
    assert not list(iter_errors("DesignIntent", intent))


def test_a_brief_that_does_not_contradict_itself_gets_no_conflict() -> None:
    text = "A new neighbourhood with homes. FSI 2. Up to 20 floors."
    intent = build(text)
    before = len(intent["conflicts"])
    add_brief_conflicts(intent, text)
    assert len(intent["conflicts"]) == before


def test_a_two_storey_brief_still_builds() -> None:
    """A 2-storey cap scaled the mean height to 2.9 m, below the UPS floor of 3 m, and the intent
    could not be written at all (conformance C0303 and C0139, 2026-09-23)."""
    intent = build("FSI 6.3, max 2 storeys.")
    m = intent["massing"]
    assert m["height_max"]["value"] == pytest.approx(6.4)
    assert m["height_mean"]["value"] >= 3.0
    assert m["height_min"]["value"] >= 3.0
    assert m["height_min"]["value"] <= m["height_mean"]["value"] <= m["height_max"]["value"]
    assert not list(iter_errors("DesignIntent", intent))


# ------------------------------------------------------------------ the chat edit fallback


@pytest.mark.parametrize(
    ("text", "share"),
    [("30% open space", 0.3), ("make 35% of it parks", 0.35), ("keep 40% of it as parks", 0.4)],
)
def test_a_stated_open_space_share_in_an_edit_binds(
    client: TestClient, text: str, share: float
) -> None:
    """The rule fallback applied none of these (conformance: set_open_space 0 of 20)."""
    parent = _create(client, MEDIEVAL)
    status, child = _edit(client, parent, text=text)
    assert status == 201, child
    node = child["open_space"]["ratio"]
    assert node["value"] == pytest.approx(share, abs=1e-6)
    assert node["provenance"]["source"] == "user"
    assert not list(iter_errors("DesignIntent", child))


@pytest.mark.parametrize("text", ["make blocks smaller", "smaller blocks, more junctions"])
def test_smaller_blocks_in_an_edit_shrinks_the_blocks(client: TestClient, text: str) -> None:
    """The rule fallback applied none of these (conformance: smaller_blocks 0 of 35)."""
    parent = _create(client, MEDIEVAL)
    before = parent["blocks"]["size_max"]["value"]
    status, child = _edit(client, parent, text=text)
    assert status == 201, child
    assert child["blocks"]["size_max"]["value"] < before
    assert child["blocks"]["size_min"]["value"] <= child["blocks"]["size_max"]["value"]
    assert not list(iter_errors("DesignIntent", child))


def test_bigger_blocks_in_an_edit_grows_the_blocks(client: TestClient) -> None:
    parent = _create(client, MEDIEVAL)
    before = parent["blocks"]["size_max"]["value"]
    status, child = _edit(client, parent, text="bigger blocks please")
    assert status == 201, child
    assert child["blocks"]["size_max"]["value"] > before


@pytest.mark.parametrize(
    "text",
    ["make it greener", "remove cars", "change the FSI to 3.4", "cap the buildings at 60 metres"],
)
def test_edit_phrasings_the_rule_fallback_used_to_miss(client: TestClient, text: str) -> None:
    parent = _create(client, MEDIEVAL)
    status, child = _edit(client, parent, text=text)
    assert status == 201, child
    assert child["change_summary"]


def test_an_edit_that_cannot_be_honoured_says_so(client: TestClient) -> None:
    """Understood, but nothing left to change: the reply says why, not "we couldn't turn that
    into a design change"."""
    import json

    parent = _create(client, MEDIEVAL)
    status, child = _edit(client, parent, text="remove cars")
    assert status == 201, child
    status, reply = _edit(client, child, text="remove cars")
    said = json.dumps(reply).lower()
    assert "already" in said or "changes nothing" in said, said
