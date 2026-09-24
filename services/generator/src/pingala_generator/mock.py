"""M7 Generator mock (T033): HTTP job API over deterministic fixture variants.

Endpoints (HTTP stand-in for ``GenerateWorkflow``, contracts/module-interfaces.md M7):

- ``POST /generations``: ``{intent_id, site_context_id?, n_variants 1-50, seed?, locks[],
  intent?, site_context?}`` → ``202 Job``. When ``intent`` is sent it must be ``confirmed``
  (``409 INTENT_NOT_CONFIRMED``).
- ``GET /jobs/{id}``: progress through the 8 kernel stages with plain-language labels;
  ``result_ids`` lists variant ids when done.
- ``GET /variants/{id}``: ``DesignVariant``.
- ``strategy: "options"`` (US4): a scored options study instead of consecutive seeds. Results
  stream as they finish and end ranked best first; ``GET /generations/{job_id}/options`` lists the
  options' scores and facts (no geometry) for the gallery. The real service runs the NSGA-II
  optimiser (``optimiser.py``); the mock varies fixture heights per seed and scores the same way.

Determinism: the same ``(intent_id, site_context_id, seed, locks)`` always yields the same variant
id and ``content_hash``. When a ``site_context`` is supplied the fixture layout is fitted into the
site's bounds and checked against its hard constraints, so non-compliant variants are reported
(``constraint_report.passed = false``) exactly as the real generator must (Principle V).
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from typing import Any, Literal

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pingala_common.errors import PingalaError, not_found
from pingala_common.geometry import area_m2
from pingala_common.schemas import require_ups
from pingala_common.service import add_job_routes, create_service_app, respond
from pingala_common.workflows import LocalJobRunner, Progress
from pingala_schema import iter_errors
from pingala_schema.factories import (
    ORIGIN,
    SITE_H,
    SITE_W,
    content_hash,
    design_intent,
    design_variant,
    fid,
)
from pydantic import BaseModel, Field
from shapely.geometry import shape

ULID = r"^[0-9A-HJKMNP-TV-Z]{26}$"
MAX_SEED = 2**64 - 1

#: Stage number -> (kernel activity, plain-language label shown to designers).
STAGES: list[tuple[str, str]] = [
    ("access_network", "Laying out streets"),
    ("attractors", "Placing squares and landmarks"),
    ("blocks_parcels", "Dividing blocks and plots"),
    ("massing", "Shaping the buildings"),
    ("street_edge", "Setting street edges"),
    ("facade", "Applying facade rules"),
    ("open_space_nmt", "Connecting parks and walking routes"),
    ("parking", "Fitting in parking"),
]
_GEOMETRY_TYPES = {"Point", "LineString", "Polygon", "MultiPolygon"}


class GenerationRequest(BaseModel):
    intent_id: str = Field(pattern=ULID)
    site_context_id: str | None = Field(default=None, pattern=ULID)
    n_variants: int = Field(default=1, ge=1, le=50)
    seed: int | None = Field(default=None, ge=0, le=MAX_SEED)
    locks: list[dict[str, Any]] = Field(default_factory=list)
    intent: dict[str, Any] | None = None
    site_context: dict[str, Any] | None = None
    #: ``seeds``: n variants of the intent with consecutive seeds; ``options``: a scored options
    #: study over intent-bounded parameter ranges (US4).
    strategy: Literal["seeds", "options"] = "seeds"


PHASE_LABELS = {
    "exploring": "Making options",
    "improving": "Improving the options",
    "done": "Options ready",
}


def options_label(phase: str, done: int, n: int, *, stopped: int = 0) -> str:
    if phase == "exploring":
        return f"Making options: {min(done, n)} of {n} ready"
    label = PHASE_LABELS.get(phase, "Making options")
    if phase == "done" and stopped:
        # Honest about a short gallery: what stopped is said, never quietly dropped.
        word = "option" if stopped == 1 else "options"
        return f"{label}, and {stopped} {word} stopped with an error on this site"
    return label


def option_sort_key(summary: dict[str, Any]) -> tuple[Any, ...]:
    """Gallery order (same rule as ``scoring.rank_key``): compliant first, then overall."""
    return (
        not summary["passed"],
        summary["violations"],
        -summary["scores"]["overall"],
        summary["seed"],
    )


class OptionsBook:
    """Per-job bookkeeping for options studies, shared by the mock and the real service."""

    def __init__(self, runner: LocalJobRunner, variants: dict[str, dict[str, Any]]) -> None:
        self._runner = runner
        self._variants = variants
        self._jobs: dict[str, dict[str, Any]] = {}

    def open(self, job_id: str, requested: int) -> None:
        self._jobs[job_id] = {"requested": requested, "phase": "exploring", "stopped": 0}

    def phase(self, job_id: str, phase: str) -> None:
        if job_id in self._jobs:
            self._jobs[job_id]["phase"] = phase

    def stopped(self, job_id: str) -> None:
        """One option hit an error twice on the same seed and produced nothing. Counted, and said
        in the study's label, so a short gallery is never passed off as the whole study."""
        if job_id in self._jobs:
            self._jobs[job_id]["stopped"] += 1

    def summary(self, job_id: str) -> dict[str, Any]:
        from pingala_generator.optimiser import summary

        meta = self._jobs.get(job_id)
        if meta is None:
            raise not_found("options study")
        job = self._runner.get(job_id)
        options = [summary(self._variants[i]) for i in job.result_ids if i in self._variants]
        options.sort(key=option_sort_key)
        failed = job.status in ("failed", "cancelled")
        return {
            "job_id": job_id,
            "status": job.status,
            "phase": job.status if failed else meta["phase"],
            "label": job.label,
            "requested": meta["requested"],
            "ready": len(options),
            "stopped": meta.get("stopped", 0),
            "options": options,
        }


def default_seed(intent_id: str) -> int:
    return int(hashlib.sha256(intent_id.encode()).hexdigest()[:12], 16)


def _transform(node: Any, fn: Any) -> None:
    if isinstance(node, dict):
        if node.get("type") in _GEOMETRY_TYPES and "coordinates" in node:
            node["coordinates"] = _map_coords(node["coordinates"], fn)
            return
        for value in node.values():
            _transform(value, fn)
    elif isinstance(node, list):
        for value in node:
            _transform(value, fn)


def _map_coords(coords: Any, fn: Any) -> Any:
    if coords and isinstance(coords[0], int | float):
        return fn(coords)
    return [_map_coords(c, fn) for c in coords]


def fit_to_site(variant: dict[str, Any], site: dict[str, Any]) -> None:
    """Scale/translate the fixture layout (SITE_W x SITE_H at ORIGIN) into the site's bounds."""
    minx, miny, maxx, maxy = shape(site["boundary"]).bounds
    scale = min((maxx - minx) / SITE_W, (maxy - miny) / SITE_H)
    ndigits = 7 if site.get("crs") == "EPSG:4326" else 3
    x0, y0 = ORIGIN

    def fn(pt: list[float]) -> list[float]:
        return [
            round(minx + (pt[0] - x0) * scale, ndigits),
            round(miny + (pt[1] - y0) * scale, ndigits),
        ]

    for key in ("network", "blocks", "parcels", "buildings", "open_spaces", "attractors"):
        _transform(variant[key], fn)


def check_constraints(variant: dict[str, Any], site: dict[str, Any]) -> dict[str, Any]:
    violations: list[dict[str, Any]] = []
    for constraint in site.get("hard_constraints", []):
        kind, limit = constraint["kind"], float(constraint["value"])
        if kind == "height_max":
            over = [b for b in variant["buildings"] if b["height_m"] > limit]
            if over:
                tallest = max(b["height_m"] for b in over)
                violations.append(
                    {
                        "constraint_id": constraint["id"],
                        "message": (
                            f"{len(over)} building(s) are taller than the {limit:g} m height limit "
                            f"(tallest {tallest:g} m)."
                        ),
                        "actual": tallest,
                        "limit": limit,
                        "element_ids": [b["id"] for b in over],
                    }
                )
        elif kind == "fsi_max" and variant["metrics"]["fsi_achieved"] > limit:
            fsi = variant["metrics"]["fsi_achieved"]
            violations.append(
                {
                    "constraint_id": constraint["id"],
                    "message": f"The built intensity (FSI {fsi:g}) is above the allowed {limit:g}.",
                    "actual": fsi,
                    "limit": limit,
                }
            )
    return {"passed": not violations, "violations": violations}


FLOOR_HEIGHT_M = 3.2
MIN_FLOORS = 3


def _limit(site: dict[str, Any], kind: str) -> float | None:
    values = [float(c["value"]) for c in site.get("hard_constraints", []) if c["kind"] == kind]
    return min(values) if values else None


def _set_floors(building: dict[str, Any], floors: int) -> None:
    building["floors"] = floors
    building["height_m"] = round(floors * FLOOR_HEIGHT_M, 2)
    building["stepbacks"] = [{"above_m": 18, "depth_m": 3}] if building["height_m"] > 18 else []
    building["facade"]["roof_form"] = "flat" if floors > 5 else "pitched"


def apply_feasibility(variant: dict[str, Any], site: dict[str, Any]) -> None:
    """Treat hard constraints as feasibility filters (Principle V), as the kernel will: cap
    floors to the height limit and trim the tallest buildings until FSI fits. The mock never
    goes below ``MIN_FLOORS``, so impossible limits surface as reported violations."""
    buildings = variant["buildings"]
    height_cap = _limit(site, "height_max")
    if height_cap is not None:
        max_floors = max(MIN_FLOORS, int(height_cap // FLOOR_HEIGHT_M))
        for b in buildings:
            if b["floors"] > max_floors:
                _set_floors(b, max_floors)
    footprint = {b["id"]: area_m2(b["footprint"]) for b in buildings}
    site_area = area_m2(site["boundary"])

    def built() -> float:
        return float(sum(footprint[b["id"]] * b["floors"] for b in buildings))

    fsi_cap = _limit(site, "fsi_max")
    if fsi_cap is not None:
        while built() / site_area > fsi_cap:
            candidates = [b for b in buildings if b["floors"] > MIN_FLOORS]
            if not candidates:
                break
            tallest = max(candidates, key=lambda b: (b["floors"], b["id"]))
            _set_floors(tallest, tallest["floors"] - 1)
    by_use: dict[str, float] = {}
    for b in buildings:
        by_use[b["use"]] = by_use.get(b["use"], 0.0) + footprint[b["id"]] * b["floors"]
    open_area = sum(area_m2(o["geometry"]) for o in variant["open_spaces"])
    variant["metrics"].update(
        fsi_achieved=round(built() / site_area, 3),
        built_area_m2=round(built(), 1),
        built_area_by_use={k: round(v, 1) for k, v in sorted(by_use.items())},
        open_space_ratio=round(min(1.0, open_area / site_area), 3),
    )


def build_variant(
    intent_id: str,
    site: dict[str, Any] | None,
    site_id: str | None,
    seed: int,
    locks: list[dict[str, Any]],
) -> dict[str, Any]:
    variant = design_variant("GS-01", seed)
    lock_key = hashlib.sha256(json.dumps(locks, sort_keys=True).encode()).hexdigest()[:16]
    site_context_id = site_id or (site or {}).get("id") or fid("site:GS-01")
    variant.update(
        id=fid(f"variant:{intent_id}:{site_context_id}:{seed}:{lock_key}"),
        intent_id=intent_id,
        site_context_id=site_context_id,
    )
    if site is not None:
        fit_to_site(variant, site)
        apply_feasibility(variant, site)
        variant["constraint_report"] = check_constraints(variant, site)
    variant["content_hash"] = content_hash(variant)
    errors = [e.message for e in iter_errors("DesignVariant", variant)]
    if errors:
        raise PingalaError(
            "GENERATION_FAILED",
            "We couldn't build a valid design for this site. "
            "Try again or adjust the site boundary.",
            detail="; ".join(errors[:3]),
        )
    result: dict[str, Any] = variant
    return result


def build_option(
    intent: dict[str, Any],
    site: dict[str, Any] | None,
    site_id: str | None,
    seed: int,
    index: int,
    base_seed: int,
    locks: list[dict[str, Any]],
) -> dict[str, Any]:
    """A mock option: the fixture layout with heights varied per seed, scored like the real one."""
    from pingala_generator.optimiser import write_option
    from pingala_generator.scoring import score_option

    variant = build_variant(intent["id"], site, site_id, seed, locks)
    factor = 0.8 + 0.4 * ((seed * 2654435761) % 1000) / 999 if index else 1.0
    for building in variant["buildings"]:
        _set_floors(building, max(MIN_FLOORS, round(building["floors"] * factor)))
    if site is not None:
        apply_feasibility(variant, site)
        variant["constraint_report"] = check_constraints(variant, site)
    genome = {"height": round(0.5 + (factor - 1.0) * 1.25, 4)} if index else {}
    variant["id"] = fid(f"option:{intent['id']}:{variant['site_context_id']}:{seed}:{genome}")
    scored = score_option(variant, intent, site)
    variant["scores"] = scored["scores"]
    height = variant["buildings"][0]["height_m"] if variant["buildings"] else 0.0
    option = {
        "method": "mock",
        "label": "As briefed" if index == 0 else f"Option {index + 1}",
        "index": index,
        "origin": "explore",
        "base_seed": base_seed,
        "genome": genome,
        "params": {"/massing/height_mean": round(height, 1)} if index else {},
    }
    write_option(variant, option, scored)
    variant["content_hash"] = content_hash(variant)
    return variant


def create_app(stage_delay_s: float = 0.0) -> FastAPI:
    app = create_service_app("generator", mock=True)
    runner = LocalJobRunner()
    variants: dict[str, dict[str, Any]] = {}
    book = OptionsBook(runner, variants)
    add_job_routes(app, runner)

    @app.post("/generations", status_code=202)
    async def generate(body: GenerationRequest) -> dict[str, Any]:
        if body.intent is not None:
            if body.intent.get("id") != body.intent_id:
                raise PingalaError(
                    "VALIDATION_FAILED",
                    "The intent sent doesn't match intent_id. Send the matching intent.",
                )
            if body.intent.get("status") != "confirmed":
                raise PingalaError(
                    "INTENT_NOT_CONFIRMED",
                    "Review and confirm the design intent before generating. Open the intent card "
                    "and choose Confirm.",
                )
        for lock in body.locks:
            require_ups("Lock", lock, "lock")
        site = body.site_context
        site_id = body.site_context_id or (site or {}).get("id")
        base_seed = body.seed if body.seed is not None else default_seed(body.intent_id)
        seeds = [(base_seed + i) % (MAX_SEED + 1) for i in range(body.n_variants)]
        if body.strategy == "options":
            intent = body.intent or {**design_intent("GS-01", "confirmed"), "id": body.intent_id}

            async def options(progress: Progress) -> None:
                progress.stage(0, options_label("exploring", 0, len(seeds)))
                ranked: list[dict[str, Any]] = []
                for index, seed in enumerate(seeds):
                    await asyncio.sleep(stage_delay_s)
                    option = build_option(intent, site, site_id, seed, index, base_seed, body.locks)
                    variants[option["id"]] = option
                    ranked.append(option)
                    progress.add_result(option["id"])
                    progress.stage(index + 1, options_label("exploring", index + 1, len(seeds)))
                ranked.sort(
                    key=lambda v: (
                        not v["constraint_report"]["passed"],
                        len(v["constraint_report"]["violations"]),
                        -v["scores"]["overall"],
                        v["seed"],
                    )
                )
                progress.set_results([v["id"] for v in ranked])
                book.phase(progress.job_id, "done")
                progress.stage(len(seeds), options_label("done", len(seeds), len(seeds)))

            job = runner.submit("generation", options, stages=len(seeds))
            book.open(job.id, len(seeds))
            return job.to_api()

        async def work(progress: Progress) -> None:
            for number, (_, label) in enumerate(STAGES, start=1):
                progress.stage(number, label)
                await asyncio.sleep(stage_delay_s)
            for seed in seeds:
                variant = build_variant(body.intent_id, site, site_id, seed, body.locks)
                variants[variant["id"]] = variant
                progress.add_result(variant["id"])

        return runner.submit("generation", work, stages=len(STAGES)).to_api()

    @app.get("/generations/{job_id}/options")
    async def get_options(job_id: str) -> dict[str, Any]:
        return book.summary(job_id)

    @app.get("/variants/{variant_id}")
    async def get_variant(variant_id: str, request: Request) -> JSONResponse:
        variant = variants.get(variant_id)
        if variant is None:
            raise not_found("design variant")
        return respond(request, "DesignVariant", variant)

    return app
