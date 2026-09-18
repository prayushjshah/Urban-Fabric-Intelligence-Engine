"""M4 Knowledge mock (T030): deterministic precedent search over the UPS seed samples.

Endpoints (contracts/module-interfaces.md, M4):

- ``POST /search``: ``{text?, feel?, form?, filters{region, climate, style, era}, k, include?}`` →
  UPS ``PrecedentMatch[]`` (1.3.0, RFC-0004) ranked by a deterministic blend of text, feel and
  form similarity: compact ``headline``, ``vector_origins``, ``components`` for the queried
  modalities only, full ``metrics`` only with ``include: ["metrics"]``.
- ``POST /blend``: ``{matches[{sample_id, weight}]}`` → UPS ``BlendResult`` (weights normalised;
  no invented subject ids).
- ``POST /map/feel-to-form``: ``{feel_targets}`` → predicted form parameter distributions.
- ``GET /samples/{id}/fingerprint``: ``FabricFingerprint``.
- ``GET /samples``: every sample's place for the "Explore cities" map (``pingala_knowledge.live``).
- ``GET /samples/{id}``: ``{match, place, preview}`` (the match with its full metrics).

This file is the mock only; the real M4 service is ``pingala_knowledge.app``.
"""

from __future__ import annotations

import math
import random
import re
from typing import Any, Literal

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pingala_common.errors import PingalaError, not_found
from pingala_common.service import create_service_app, respond
from pingala_schema import validate
from pingala_schema.factories import SEED_SAMPLES, fabric_fingerprint, feel_vector, fid, form_vector
from pingala_schema.invariants import check_blend, check_precedent_headline
from pydantic import BaseModel, Field

from pingala_knowledge.headline import MAX_HEADLINE_METRICS, registry_version

FEEL_KEYS = (
    "enclosure",
    "complexity",
    "legibility",
    "human_scale",
    "transparency",
    "imageability",
    "safety",
    "liveliness",
)
_TOKEN = re.compile(r"[a-z0-9]+")
#: The mock library mirrors the real one today: form measured, feel still a placeholder until M3.
MOCK_ORIGINS = {"form": "analysed", "feel": "synthetic-seed"}


class SearchFilters(BaseModel):
    region: str | None = None
    climate: str | None = None
    style: str | None = None
    era: str | None = None


class SearchRequest(BaseModel):
    text: str | None = None
    feel: dict[str, float] | None = None
    form: list[float] | None = None
    filters: SearchFilters = Field(default_factory=SearchFilters)
    k: int = Field(default=20, ge=1, le=100)
    include: list[Literal["metrics"]] = Field(default_factory=list)


class BlendItem(BaseModel):
    sample_id: str
    weight: float = Field(ge=0)


class BlendRequest(BaseModel):
    matches: list[BlendItem] = Field(min_length=1)


class FeelTargets(BaseModel):
    enclosure: float | None = Field(default=None, ge=0, le=1)
    complexity: float | None = Field(default=None, ge=0, le=1)
    legibility: float | None = Field(default=None, ge=0, le=1)
    human_scale: float | None = Field(default=None, ge=0, le=1)
    transparency: float | None = Field(default=None, ge=0, le=1)
    liveliness: float | None = Field(default=None, ge=0, le=1)


class FeelToFormRequest(BaseModel):
    feel_targets: FeelTargets


def _tokens(text: str) -> set[str]:
    return set(_TOKEN.findall(text.lower().replace("_", " ")))


def _library() -> dict[str, dict[str, Any]]:
    library: dict[str, dict[str, Any]] = {}
    for meta in SEED_SAMPLES:
        subject = f"sample:{meta['key']}"
        words = " ".join(
            [
                meta["name"],
                meta["city"],
                meta["country"],
                meta["region"],
                meta["climate"],
                *meta["styles"],
                *meta["era"],
            ]
        )
        library[fid(subject)] = {
            "meta": meta,
            "tokens": _tokens(words),
            "fingerprint": fabric_fingerprint(meta["key"]),
            "form": form_vector(subject),
            "feel": feel_vector(subject),
        }
        library[fid(subject)]["headline"] = _headline(library[fid(subject)]["fingerprint"])
    return library


def _passes(meta: dict[str, Any], filters: SearchFilters) -> bool:
    if filters.region and meta["region"] != filters.region:
        return False
    if filters.climate and not meta["climate"].lower().startswith(filters.climate.lower()):
        return False
    if filters.style and filters.style.lower() not in meta["styles"]:
        return False
    return not (filters.era and filters.era.lower() not in meta["era"])


def _cosine(a: list[float], b: list[float]) -> float:
    norm = math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b))
    return sum(x * y for x, y in zip(a, b, strict=True)) / norm if norm else 0.0


def _unit(x: float) -> float:
    return round(min(1.0, max(0.0, x)), 4)


def _score(entry: dict[str, Any], body: SearchRequest) -> tuple[float, dict[str, float]]:
    """Overall similarity and the per-modality components (only for modalities queried)."""
    components: dict[str, float] = {}
    if body.text:
        query = _tokens(body.text)
        if query:
            components["text"] = _unit(len(query & entry["tokens"]) / len(query))
    if body.feel:
        dims = [k for k in body.feel if k in FEEL_KEYS]
        if dims:
            scores = entry["feel"]["scores"]
            diff = sum(abs(body.feel[k] - scores[k]) for k in dims) / len(dims)
            components["feel"] = _unit(1 - diff)
    if body.form and len(body.form) == len(entry["form"]["features"]):
        components["form"] = _unit(_cosine(body.form, entry["form"]["features"]))
    signals = list(components.values())
    combined = sum(signals) / len(signals) if signals else 0.5
    return round(min(1.0, max(0.0, 0.35 + 0.6 * combined)), 4), components


def _metric_versions(fingerprint: dict[str, Any]) -> dict[str, str]:
    return {
        m["analysis_id"]: m["analysis_version"]
        for group in fingerprint.get("groups", {}).values()
        for m in group
    }


def _headline(fingerprint: dict[str, Any]) -> dict[str, Any]:
    """UPS ``PrecedentHeadline``: the fingerprint's first four headline values, each with the
    analysis version it came from (the fingerprint's metric, else the registry's version)."""
    known = _metric_versions(fingerprint)
    metrics = [dict(m) for m in fingerprint["headline_metrics"][:MAX_HEADLINE_METRICS]]
    versions = {
        m["analysis_id"]: known.get(m["analysis_id"])
        or registry_version(m["analysis_id"])
        or "0.1.0"
        for m in metrics
    }
    return {"metrics": metrics, "analysis_versions": versions}


def _match(
    sample_id: str,
    entry: dict[str, Any],
    score: float,
    components: dict[str, float],
    with_metrics: bool,
) -> dict[str, Any]:
    meta = entry["meta"]
    match: dict[str, Any] = {
        "sample_id": sample_id,
        "name": meta["name"],
        "similarity": score,
        "key": meta["key"],
        "region": meta["region"],
        "climate_zone": meta["climate"],
    }
    if components:
        match["components"] = components
    match["vector_origins"] = dict(MOCK_ORIGINS)
    match["headline"] = entry["headline"]
    if with_metrics:
        groups = entry["fingerprint"]["groups"].values()
        match["metrics"] = [m for group in groups for m in group]
    validate("PrecedentMatch", match)
    check_precedent_headline(match)
    return match


def _lerp(lo: float, hi: float, t: float) -> float:
    return round(lo + (hi - lo) * t, 3)


def feel_to_form_distributions(targets: FeelTargets, note: str) -> dict[str, Any]:
    """Linear rule-of-thumb mapping from feel targets to form parameter distributions."""
    t = {k: (v if v is not None else 0.5) for k, v in targets.model_dump().items()}
    means = {
        "/street_edge/hw_ratio": (_lerp(0.5, 3.0, t["enclosure"]), "ratio", 0.25),
        "/street_edge/wall_continuity": (_lerp(0.4, 0.95, t["enclosure"]), "share", 0.08),
        "/network/organicness": (_lerp(0.05, 0.9, t["complexity"]), "share", 0.1),
        "/network/intersection_spacing": (_lerp(220, 60, t["legibility"]), "m", 20),
        "/network/block_perimeter_max": (_lerp(1200, 300, t["human_scale"]), "m", 80),
        "/blocks/parcel_frontage": (_lerp(30, 7, t["human_scale"]), "m", 2),
        "/facade/wwr_ground": (_lerp(0.2, 0.8, t["transparency"]), "share", 0.08),
        "/street_edge/active_frontage_share": (_lerp(0.1, 0.9, t["liveliness"]), "share", 0.1),
    }
    return {
        "parameters": {
            path: {
                "mean": mean,
                "p10": round(max(0.0, mean - spread), 3),
                "p90": round(mean + spread, 3),
                "unit": unit,
            }
            for path, (mean, unit, spread) in means.items()
        },
        "provenance": {"source": "default", "note": note},
    }


#: Mock places: approximate district centres [lon, lat] and a data status, so "Explore cities"
#: shows both states in mock mode.
MOCK_PLACES: dict[str, tuple[tuple[float, float], str]] = {
    "siena": ((11.3316, 43.3151), "provisional"),
    "barcelona-eixample": ((2.1630, 41.3900), "validated"),
    "pune-kasba": ((73.8570, 18.5190), "provisional"),
    "ahmedabad-pol": ((72.5900, 23.0240), "provisional"),
    "kyoto-machiya": ((135.7630, 35.0040), "validated"),
    "marrakech-medina": ((-7.9890, 31.6290), "provisional"),
}


def _place(sample_id: str, entry: dict[str, Any]) -> dict[str, Any]:
    meta = entry["meta"]
    (lon, lat), status = MOCK_PLACES.get(meta["key"], ((0.0, 0.0), "provisional"))
    return {
        "sample_id": sample_id,
        "key": meta["key"],
        "name": meta["name"],
        "display_name": meta["name"],
        "city": meta["city"],
        "country": meta["country"],
        "region": meta["region"],
        "climate_zone": meta["climate"],
        "style_tags": list(meta["styles"]),
        "era_tags": list(meta["era"]),
        "data_status": status,
        "measured": True,
        "center": [lon, lat],
        "bbox_wgs84": [
            round(lon - 0.003, 6),
            round(lat - 0.002, 6),
            round(lon + 0.003, 6),
            round(lat + 0.002, 6),
        ],
    }


def mock_preview(key: str) -> dict[str, Any]:
    """A deterministic little grid of streets and blocks (the mock has no real layers)."""
    rng = random.Random(f"preview:{key}")
    size, step = 400, rng.choice((60, 80, 100))
    streets = [[[x, 0], [x, size]] for x in range(0, size + 1, step)] + [
        [[0, y], [size, y]] for y in range(0, size + 1, step)
    ]
    buildings = []
    for x in range(0, size, step):
        for y in range(0, size, step):
            inset = rng.randint(6, 14)
            x0, y0, x1, y1 = x + inset, y + inset, x + step - inset, y + step - inset
            buildings.append([[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]])
    return {
        "format": "pingala-plan-preview/0.1",
        "crs": "local",
        "origin": [0.0, 0.0],
        "size_m": [size, size],
        "streets": streets,
        "buildings": buildings,
        "truncated": False,
    }


def create_app() -> FastAPI:
    app = create_service_app("knowledge", mock=True)
    library = _library()

    @app.post("/search")
    async def search(body: SearchRequest) -> list[dict[str, Any]]:
        ranked = sorted(
            (
                (*_score(entry, body), sample_id, entry)
                for sample_id, entry in library.items()
                if _passes(entry["meta"], body.filters)
            ),
            key=lambda item: (-item[0], item[3]["meta"]["key"]),
        )
        with_metrics = "metrics" in body.include
        return [
            _match(sample_id, entry, score, components, with_metrics)
            for score, components, sample_id, entry in ranked[: body.k]
        ]

    @app.post("/blend")
    async def blend(body: BlendRequest) -> dict[str, Any]:
        entries = []
        for item in body.matches:
            if item.sample_id not in library:
                raise not_found("precedent")
            entries.append((library[item.sample_id], item.weight))
        total = sum(w for _, w in entries)
        if total <= 0:
            raise PingalaError(
                "VALIDATION_FAILED",
                "Give at least one precedent a weight above zero, then blend again.",
            )
        weights = [w / total for _, w in entries]
        pairs = list(zip(entries, weights, strict=True))
        n = len(entries[0][0]["form"]["features"])
        form = {
            "features": [
                round(sum(e["form"]["features"][i] * w for (e, _), w in pairs), 4) for i in range(n)
            ],
            "feature_index_version": entries[0][0]["form"]["feature_index_version"],
            "estimated_mask": [
                any(e["form"]["estimated_mask"][i] for (e, _), w in pairs if w > 0)
                for i in range(n)
            ],
        }
        feel = {
            "scores": {
                k: round(sum(e["feel"]["scores"][k] * w for (e, _), w in pairs), 3)
                for k in FEEL_KEYS
            }
        }
        result = {
            "form": form,
            "feel": feel,
            "provenance": {
                "source": "precedent",
                "precedent_refs": [
                    {"sample_id": m.sample_id, "weight": round(w, 6)}
                    for m, w in zip(body.matches, weights, strict=True)
                ],
            },
            # Every input's origin, zero-weight ones included: nothing is silently dropped.
            "vector_origins": {
                "form": sorted({MOCK_ORIGINS["form"] for _ in entries}),
                "feel": sorted({MOCK_ORIGINS["feel"] for _ in entries}),
            },
        }
        validate("BlendResult", result)
        check_blend(result)
        return result

    @app.post("/map/feel-to-form")
    async def feel_to_form(body: FeelToFormRequest) -> dict[str, Any]:
        return feel_to_form_distributions(
            body.feel_targets, "Mock linear feel-to-form mapping; replaced by the learned model."
        )

    @app.get("/samples")
    async def list_samples() -> dict[str, Any]:
        return {"version": "mock", "samples": [_place(sid, e) for sid, e in library.items()]}

    @app.get("/samples/{sample_id}")
    async def sample_detail(sample_id: str) -> dict[str, Any]:
        entry = library.get(sample_id)
        if entry is None:
            raise not_found("precedent")
        match = _match(sample_id, entry, 1.0, {}, True)
        return {
            "match": match,
            "place": _place(sample_id, entry),
            "preview": mock_preview(entry["meta"]["key"]),
        }

    @app.get("/samples/{sample_id}/fingerprint")
    async def get_fingerprint(sample_id: str, request: Request) -> JSONResponse:
        entry = library.get(sample_id)
        if entry is None:
            raise not_found("precedent")
        return respond(request, "FabricFingerprint", entry["fingerprint"])

    return app
