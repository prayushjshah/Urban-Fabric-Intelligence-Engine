"""M5 Intent contract (module-interfaces.md)."""

from __future__ import annotations

from typing import Any, ClassVar

from pingala_common.testing.contract import EXPLANATION_SCHEMA, ContractClient, ContractSuite
from pingala_schema.factories import fid
from pingala_schema.invariants import (
    check_intent_brief_reading,
    check_locks_preserved,
    check_provenance_weights,
)

BRIEF = fid("brief:contract")
SITE = fid("site:contract")


class IntentContract(ContractSuite):
    targets: ClassVar[dict[str, str]] = {
        "mock": "pingala_intent.mock:create_app",
        "real": "pingala_intent.app:create_app",
    }

    async def create(self, client: ContractClient, **extra: Any) -> dict[str, Any]:
        body = {"brief_id": BRIEF, "site_context_id": SITE, **extra}
        intent: dict[str, Any] = await client.call(
            "POST", "/intents", expect=201, ups="DesignIntent", json=body
        )
        assert intent["status"] == "awaiting_review"
        check_provenance_weights(intent)
        return intent

    async def test_create_for_review(self, client: ContractClient) -> None:
        intent = await self.create(client, brief_text="A walkable, green neighbourhood")
        assert intent["brief_id"] == BRIEF and intent["site_context_id"] == SITE
        assert len(intent["precedents"]) >= 1 and intent["summary"]
        await client.call("GET", f"/intents/{intent['id']}", expect=200, ups="DesignIntent")

    async def test_user_limit_conflict_is_surfaced(self, client: ContractClient) -> None:
        intent = await self.create(
            client, brief_text="tall towers", user_limits={"height_max_m": 30}
        )
        assert intent["massing"]["height_max"]["value"] <= 30
        kinds = {c["kind"] for c in intent["conflicts"]}
        assert "brief_vs_user_limit" in kinds

    async def test_text_edit_creates_child(self, client: ContractClient) -> None:
        parent = await self.create(client)
        child = await client.call(
            "POST",
            f"/intents/{parent['id']}/edits",
            expect=201,
            ups="DesignIntent",
            json={"text": "make the buildings taller"},
        )
        assert child["parent_intent_id"] == parent["id"]
        assert child["diff"] and child["change_summary"]
        assert 4 in child["affected_stages"]
        assert child["massing"]["height_max"]["value"] > parent["massing"]["height_max"]["value"]
        old = await client.call("GET", f"/intents/{parent['id']}", expect=200, ups="DesignIntent")
        assert old["status"] == "superseded"

    async def test_patch_edit_and_locks(self, client: ContractClient) -> None:
        parent = await self.create(client)
        lock = [{"op": "replace", "path": "/massing/fsi_target/locked", "value": True}]
        locked = await client.call(
            "POST",
            f"/intents/{parent['id']}/edits",
            expect=201,
            ups="DesignIntent",
            json={"patch": lock},
        )
        assert locked["affected_stages"] == [4, 5, 6, 8]
        change = [{"op": "replace", "path": "/massing/fsi_target/value", "value": 1.0}]
        await client.problem(
            "POST",
            f"/intents/{locked['id']}/edits",
            expect=409,
            code="CONFLICT",
            json={"patch": change},
        )
        await client.problem(
            "POST",
            f"/intents/{locked['id']}/edits",
            expect=409,
            code="CONFLICT",
            json={"text": "denser please"},
        )
        check_locks_preserved(locked, locked)

    async def test_invalid_edits(self, client: ContractClient) -> None:
        intent = await self.create(client)
        path = f"/intents/{intent['id']}/edits"
        await client.problem("POST", path, expect=422, code="VALIDATION_FAILED", json={})
        await client.problem(
            "POST", path, expect=422, code="VALIDATION_FAILED", json={"text": "sing a song"}
        )
        bad_range = [{"op": "replace", "path": "/massing/fsi_target/value", "value": 99}]
        await client.problem(
            "POST", path, expect=422, code="VALIDATION_FAILED", json={"patch": bad_range}
        )
        bad_path = [{"op": "replace", "path": "/nope/value", "value": 1}]
        await client.problem(
            "POST", path, expect=422, code="VALIDATION_FAILED", json={"patch": bad_path}
        )

    async def test_confirm(self, client: ContractClient) -> None:
        intent = await self.create(client)
        confirmed = await client.call(
            "POST", f"/intents/{intent['id']}/confirm", expect=200, ups="DesignIntent"
        )
        assert confirmed["status"] == "confirmed"
        child = await client.call(
            "POST", f"/intents/{intent['id']}/edits", expect=201, json={"text": "more green"}
        )
        assert child["status"] == "awaiting_review"
        await client.problem(
            "POST", f"/intents/{intent['id']}/confirm", expect=409, code="CONFLICT"
        )

    async def test_explain(self, client: ContractClient) -> None:
        intent = await self.create(client)
        explanation = await client.call(
            "GET",
            f"/intents/{intent['id']}/explain",
            expect=200,
            schema=EXPLANATION_SCHEMA,
            params={"path": "/massing/height_max"},
        )
        assert explanation["provenance"] == intent["massing"]["height_max"]["provenance"]
        await client.problem(
            "GET",
            f"/intents/{intent['id']}/explain",
            expect=404,
            code="NOT_FOUND",
            params={"path": "/massing/nothing"},
        )
        await client.problem(
            "GET",
            f"/intents/{intent['id']}/explain",
            expect=422,
            code="VALIDATION_FAILED",
            params={"path": "/massing"},
        )

    async def test_brief_reading_is_recorded(self, client: ContractClient) -> None:
        """RFC-0003: the reading behind the intent is kept, tied to its brief and reader."""
        intent = await self.create(client, brief_text="Car-free lanes around a market square")
        reading = intent["brief_reading"]
        assert reading["brief_id"] == BRIEF
        assert reading["reader"] == intent["version_stamp"]["intent_model"]
        assert reading["confidentiality"] == "standard"
        assert reading["signals"]["car_access"] == "none"
        assert None not in reading["signals"].values()
        check_intent_brief_reading(intent)

    async def test_restricted_reading_has_no_free_text(self, client: ContractClient) -> None:
        # an empty brief always yields a note, so this proves the note is dropped
        intent = await self.create(client, brief_text="", confidentiality="restricted")
        reading = intent["brief_reading"]
        assert reading["confidentiality"] == "restricted"
        assert "notes" not in reading["signals"]
        await client.problem(
            "POST",
            "/intents",
            expect=422,
            code="VALIDATION_FAILED",
            json={"brief_id": BRIEF, "site_context_id": SITE, "confidentiality": "secret"},
        )

    async def test_massing_switch_edits(self, client: ContractClient) -> None:
        """RFC-0007: chat phrases switch plot merging and podiums off and back to auto."""
        intent = await self.create(client, brief_text="Dense housing")
        steps = [
            ("keep the plots small", "plot_amalgamation", "off"),
            ("no podiums please", "podium", "off"),
            ("you can merge the plots again", "plot_amalgamation", "auto"),
            ("towers on podiums are fine", "podium", "auto"),
        ]
        for text, key, expected in steps:
            intent = await client.call(
                "POST",
                f"/intents/{intent['id']}/edits",
                expect=201,
                ups="DesignIntent",
                json={"text": text},
            )
            param = intent["massing"][key]
            assert param["value"] == expected, text
            assert param["provenance"]["source"] == "user"
            assert 4 in intent["affected_stages"] and intent["change_summary"]
        # a negated phrase never re-enables merging
        off = await client.call(
            "POST",
            f"/intents/{intent['id']}/edits",
            expect=201,
            json={"text": "don't merge plots"},
        )
        assert off["massing"]["plot_amalgamation"]["value"] == "off"

    async def test_unknown_intent(self, client: ContractClient) -> None:
        await client.problem("POST", f"/intents/{fid('x')}/confirm", expect=404, code="NOT_FOUND")


class TestIntentContract(IntentContract):
    pass
