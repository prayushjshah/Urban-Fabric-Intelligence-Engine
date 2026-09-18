"""M4 Knowledge contract (module-interfaces.md), run against the mock and the real service
(``pingala_knowledge.app:create_app``). The real service reads a fixture library written into a
temporary directory (``pingala_knowledge.testing``), never ``data/cache/library``."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any, ClassVar

import pytest
import pytest_asyncio
from pingala_common.config import reset_settings
from pingala_common.testing.contract import ContractClient, ContractSuite, contract_client
from pingala_knowledge.testing import write_fixture_library
from pingala_schema.factories import SEED_SAMPLES, fid
from pingala_schema.invariants import check_blend, check_search_result

DISTRIBUTION_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["parameters", "provenance"],
    "properties": {
        "parameters": {
            "type": "object",
            "propertyNames": {"pattern": "^/"},
            "additionalProperties": {
                "type": "object",
                "required": ["mean", "p10", "p90", "unit"],
                "properties": {
                    "mean": {"type": "number"},
                    "p10": {"type": "number"},
                    "p90": {"type": "number"},
                },
            },
        },
        "provenance": {
            "$ref": "https://schema.pingala.dev/ups/v1/common.schema.json#/$defs/Provenance"
        },
    },
}


PLACE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": [
        "sample_id",
        "key",
        "name",
        "display_name",
        "city",
        "country",
        "region",
        "style_tags",
        "data_status",
        "measured",
        "center",
    ],
    "properties": {
        "sample_id": {"type": "string", "pattern": "^[0-9A-HJKMNP-TV-Z]{26}$"},
        "name": {"type": "string", "minLength": 1},
        "style_tags": {"type": "array", "items": {"type": "string"}},
        "data_status": {"enum": ["validated", "provisional"]},
        "measured": {"type": "boolean"},
        "center": {
            "oneOf": [
                {"type": "null"},
                {"type": "array", "items": {"type": "number"}, "minItems": 2, "maxItems": 2},
            ]
        },
    },
}
PLACES_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["version", "samples"],
    "properties": {
        "version": {"type": "string"},
        "samples": {"type": "array", "items": PLACE_SCHEMA},
    },
}
PREVIEW_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["format", "origin", "size_m", "streets", "buildings", "truncated"],
    "properties": {
        "streets": {"type": "array", "items": {"type": "array", "minItems": 2}},
        "buildings": {"type": "array", "items": {"type": "array", "minItems": 4}},
        "truncated": {"type": "boolean"},
    },
}
DETAIL_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["match", "place", "preview"],
    "properties": {
        "match": {
            "$ref": "https://schema.pingala.dev/ups/v1/precedent.schema.json#/$defs/PrecedentMatch"
        },
        "place": PLACE_SCHEMA,
        "preview": {"oneOf": [{"type": "null"}, PREVIEW_SCHEMA]},
    },
}


class KnowledgeContract(ContractSuite):
    targets: ClassVar[dict[str, str]] = {
        "mock": "pingala_knowledge.mock:create_app",
        "real": "pingala_knowledge.app:create_app",
    }

    @pytest_asyncio.fixture
    async def client(
        self, target: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> AsyncIterator[ContractClient]:
        if target == "real":
            library = write_fixture_library(tmp_path / "library")
            monkeypatch.setenv("LIBRARY_DIR", str(library))
            monkeypatch.setenv("KNOWLEDGE_SEED_LIBRARY", str(library / "seed.json"))
            reset_settings()
        try:
            async with contract_client(self.make_app(target)) as client:
                yield client
        finally:
            reset_settings()

    async def search(self, client: ContractClient, body: dict[str, Any]) -> list[dict[str, Any]]:
        """UPS 1.3.0 ``PrecedentMatch[]`` (RFC-0004), wrappable as a ``PrecedentSearchResult``."""
        matches: list[dict[str, Any]] = await client.call(
            "POST", "/search", expect=200, ups="PrecedentMatch", many=True, json=body
        )
        similarities = [m["similarity"] for m in matches]
        assert similarities == sorted(similarities, reverse=True), "ranked by similarity"
        modalities = [m for m in ("text", "feel", "form") if body.get(m)]
        for m in matches:
            assert "headline" in m and "vector_origins" in m
            assert set(m.get("components", {})) <= set(modalities)
        if modalities:
            check_search_result(
                {"modalities": modalities, "include": body.get("include", []), "matches": matches}
            )
        return matches

    async def test_search_ranks_text_matches_first(self, client: ContractClient) -> None:
        matches = await self.search(client, {"text": "medieval organic hill town like Siena"})
        assert matches[0]["sample_id"] == fid("sample:siena")

    async def test_search_is_deterministic(self, client: ContractClient) -> None:
        body = {"text": "courtyard", "k": 5}
        assert await self.search(client, body) == await self.search(client, body)

    async def test_search_filters(self, client: ContractClient) -> None:
        matches = await self.search(client, {"filters": {"region": "south_asia"}})
        expected = {fid(f"sample:{s['key']}") for s in SEED_SAMPLES if s["region"] == "south_asia"}
        assert {m["sample_id"] for m in matches} == expected
        styled = await self.search(client, {"filters": {"style": "courtyard"}, "k": 1})
        assert len(styled) == 1

    async def test_search_headline_and_metrics_on_request(self, client: ContractClient) -> None:
        plain = await self.search(client, {"text": "courtyard", "k": 2})
        assert all("metrics" not in m for m in plain)
        assert all(len(m["headline"]["metrics"]) <= 4 for m in plain)
        full = await self.search(client, {"text": "courtyard", "k": 2, "include": ["metrics"]})
        assert all(m["metrics"] for m in full)
        browse = await self.search(client, {"filters": {"region": "europe"}})
        assert all("components" not in m for m in browse)
        await client.problem(
            "POST", "/search", expect=422, code="VALIDATION_FAILED", json={"include": ["all"]}
        )

    async def test_search_rejects_bad_k(self, client: ContractClient) -> None:
        await client.problem("POST", "/search", expect=422, code="VALIDATION_FAILED", json={"k": 0})

    async def test_blend_normalises_weights(self, client: ContractClient) -> None:
        body = {
            "matches": [
                {"sample_id": fid("sample:siena"), "weight": 7},
                {"sample_id": fid("sample:barcelona-eixample"), "weight": 3},
            ]
        }
        blend = await client.call("POST", "/blend", expect=200, ups="BlendResult", json=body)
        check_blend(blend)  # provenance is "precedent" and the weights sum to 1
        assert abs(sum(r["weight"] for r in blend["provenance"]["precedent_refs"]) - 1) < 1e-3
        assert "subject_id" not in blend["form"]  # a blend has no subject: no invented ids
        assert blend["vector_origins"]["feel"] == ["synthetic-seed"]

    async def test_blend_unknown_sample(self, client: ContractClient) -> None:
        body = {"matches": [{"sample_id": fid("sample:atlantis"), "weight": 1}]}
        await client.problem("POST", "/blend", expect=404, code="NOT_FOUND", json=body)

    async def test_feel_to_form(self, client: ContractClient) -> None:
        body = {"feel_targets": {"enclosure": 0.9, "human_scale": 0.8}}
        result = await client.call(
            "POST", "/map/feel-to-form", expect=200, schema=DISTRIBUTION_SCHEMA, json=body
        )
        for dist in result["parameters"].values():
            assert dist["p10"] <= dist["mean"] <= dist["p90"]

    async def test_fingerprint(self, client: ContractClient) -> None:
        await client.call(
            "GET",
            f"/samples/{fid('sample:kyoto-machiya')}/fingerprint",
            expect=200,
            ups="FabricFingerprint",
        )
        await client.problem(
            "GET", f"/samples/{fid('none')}/fingerprint", expect=404, code="NOT_FOUND"
        )

    async def test_samples_list_places(self, client: ContractClient) -> None:
        body = await client.call("GET", "/samples", expect=200, schema=PLACES_SCHEMA)
        ids = [p["sample_id"] for p in body["samples"]]
        assert fid("sample:siena") in ids and len(ids) == len(set(ids))
        statuses = {p["data_status"] for p in body["samples"]}
        assert statuses == {"validated", "provisional"}
        # The map shows the status itself, so the display name never repeats the label.
        assert all("(provisional data)" not in p["display_name"] for p in body["samples"])

    async def test_sample_detail(self, client: ContractClient) -> None:
        sid = fid("sample:barcelona-eixample")
        detail = await client.call("GET", f"/samples/{sid}", expect=200, schema=DETAIL_SCHEMA)
        match = detail["match"]
        assert match["sample_id"] == sid and match["metrics"]
        assert len(match["headline"]["metrics"]) <= 4
        assert detail["place"]["sample_id"] == sid
        assert detail["preview"] is not None and detail["preview"]["buildings"]
        await client.problem("GET", f"/samples/{fid('none')}", expect=404, code="NOT_FOUND")


class TestKnowledgeContract(KnowledgeContract):
    pass
