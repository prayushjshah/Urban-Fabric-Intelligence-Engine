"""M4 Knowledge mock (T030): deterministic precedent search over the UPS seed samples.

Endpoints (contracts/module-interfaces.md, M4):

- ``POST /search``: ``{text?, feel?, form?, filters{region, climate, style, era}, k}`` →
  ``PrecedentMatch[]`` ranked by a deterministic blend of text, feel and form similarity.
- ``POST /blend``: ``{matches[{sample_id, weight}]}`` → normalised weights + blended form/feel.
- ``POST /map/feel-to-form``: ``{feel_targets}`` → predicted form parameter distributions.
- ``GET /samples/{id}/fingerprint``: ``FabricFingerprint``.

This file is the mock only; the real M4 service is owned by the knowledge workstream.
"""

from __future__ import annotations

import math
import re
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pingala_common.errors import PingalaError, not_found
from pingala_common.service import create_service_app, respond
from pingala_schema.factories import SEED_SAMPLES, fabric_fingerprint, feel_vector, fid, form_vector
from pydantic import BaseModel, Field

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


def _score(entry: dict[str, Any], body: SearchRequest) -> float:
    signals: list[float] = []
    if body.text:
        query = _tokens(body.text)
        if query:
            signals.append(len(query & entry["tokens"]) / len(query))
    if body.feel:
        dims = [k for k in body.feel if k in FEEL_KEYS]
        if dims:
            scores = entry["feel"]["scores"]
            signals.append(1 - sum(abs(body.feel[k] - scores[k]) for k in dims) / len(dims))
    if body.form and len(body.form) == len(entry["form"]["features"]):
        signals.append(max(0.0, _cosine(body.form, entry["form"]["features"])))
    combined = sum(signals) / len(signals) if signals else 0.5
    return round(min(1.0, max(0.0, 0.35 + 0.6 * combined)), 4)


def _headline(fingerprint: dict[str, Any]) -> dict[str, Any]:
    return {
        m["analysis_id"]: {
            "label": m["label"],
            "value": m["value"],
            "unit": m["unit"],
            "estimated": m["estimated"],
        }
        for m in fingerprint["headline_metrics"]
    }


def _lerp(lo: float, hi: float, t: float) -> float:
    return round(lo + (hi - lo) * t, 3)


def create_app() -> FastAPI:
    app = create_service_app("knowledge", mock=True)
    library = _library()

    @app.post("/search")
    async def search(body: SearchRequest) -> list[dict[str, Any]]:
        ranked = sorted(
            (
                (_score(entry, body), sample_id, entry)
                for sample_id, entry in library.items()
                if _passes(entry["meta"], body.filters)
            ),
            key=lambda item: (-item[0], item[2]["meta"]["key"]),
        )
        return [
            {
                "sample_id": sample_id,
                "name": entry["meta"]["name"],
                "similarity": score,
                "headline_metrics": _headline(entry["fingerprint"]),
            }
            for score, sample_id, entry in ranked[: body.k]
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
        key = "+".join(f"{m.sample_id}:{w:.4f}" for m, w in zip(body.matches, weights, strict=True))
        subject = fid(f"blend:{key}")
        form = form_vector(f"blend:{key}")
        form["features"] = [
            round(
                sum(
                    e["form"]["features"][i] * w for (e, _), w in zip(entries, weights, strict=True)
                ),
                4,
            )
            for i in range(len(form["features"]))
        ]
        form["subject_id"] = subject
        feel = feel_vector(f"blend:{key}")
        feel["subject_id"] = subject
        feel["scores"] = {
            k: round(
                sum(e["feel"]["scores"][k] * w for (e, _), w in zip(entries, weights, strict=True)),
                3,
            )
            for k in FEEL_KEYS
        }
        feel["description"] = "Blend of " + ", ".join(e["meta"]["name"] for e, _ in entries) + "."
        return {
            "precedent_refs": [
                {"sample_id": m.sample_id, "weight": round(w, 6)}
                for m, w in zip(body.matches, weights, strict=True)
            ],
            "form": form,
            "feel": feel,
        }

    @app.post("/map/feel-to-form")
    async def feel_to_form(body: FeelToFormRequest) -> dict[str, Any]:
        t = {k: (v if v is not None else 0.5) for k, v in body.feel_targets.model_dump().items()}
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
            "provenance": {
                "source": "default",
                "note": "Mock linear feel-to-form mapping; replaced by the learned model.",
            },
        }

    @app.get("/samples/{sample_id}/fingerprint")
    async def get_fingerprint(sample_id: str, request: Request) -> JSONResponse:
        entry = library.get(sample_id)
        if entry is None:
            raise not_found("precedent")
        return respond(request, "FabricFingerprint", entry["fingerprint"])

    return app
