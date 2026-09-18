"""M4 Knowledge service: the real precedent library (same contract as ``pingala_knowledge.mock``).

Backed by :class:`pingala_knowledge.live.LiveLibrary`: the seed library merged with the analysed
library in ``LIBRARY_DIR`` (Data Hub areas and ``pingala ingest`` tiles), reloaded when
``index.json`` changes, so ``pingala library build`` shows up without a restart.

Endpoints (contracts/module-interfaces.md, M4):

- ``POST /search``: ``{text?, feel?, form?, filters{region, climate, style, era}, k, include?}`` ->
  UPS 1.3.0 ``PrecedentMatch[]`` (``pingala_knowledge.search.search``).
- ``POST /blend``: ``{matches[{sample_id, weight}]}`` -> UPS ``BlendResult``; weights are
  normalised to sum to 1 first (as the mock does).
- ``POST /map/feel-to-form``: the linear rule-of-thumb mapping until the learned model exists.
- ``GET /samples/{id}/fingerprint``: UPS ``FabricFingerprint`` of a measured sample (404 for a seed
  description, which has no measured values).
- ``GET /samples``: every sample's place (Explore cities map); ``GET /samples/{id}``: the match
  with metrics, its place and a small plan preview.

Provisional samples keep the ``" (provisional data)"`` name suffix in every match; places and
details also carry ``data_status`` (``validated`` | ``provisional``), outside the UPS match.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pingala_common.config import get_settings
from pingala_common.errors import PingalaError, not_found
from pingala_common.service import create_service_app, respond

from pingala_knowledge.live import LiveLibrary, load_places_json
from pingala_knowledge.mock import (
    BlendRequest,
    FeelToFormRequest,
    SearchRequest,
    feel_to_form_distributions,
)
from pingala_knowledge.search import BlendError, SearchError, blend, search

FEEL_TO_FORM_NOTE = (
    "Linear rule-of-thumb feel-to-form mapping; replaced by the learned model once street-level "
    "perception runs."
)


def create_app(library_dir: Path | None = None, seed_path: Path | None = None) -> FastAPI:
    settings = get_settings()
    library = LiveLibrary(
        library_dir if library_dir is not None else Path(settings.library_dir),
        seed_path if seed_path is not None else settings.knowledge_seed_library,
    )
    library.current()  # load now: a broken library fails at start-up, not on first search
    app = create_service_app(
        "knowledge",
        mock=False,
        description="Precedent library: search, blend and fingerprints over the analysed library.",
    )
    app.state.library = library

    @app.post("/search")
    def search_route(body: SearchRequest) -> list[dict[str, Any]]:
        snap = library.current()
        try:
            return search(
                snap.store,
                query_text=body.text,
                feel=body.feel,
                form=body.form,
                filters=body.filters.model_dump(exclude_none=True),
                k=body.k,
                include=body.include,
            )
        except (SearchError, ValueError) as exc:
            raise PingalaError(
                "VALIDATION_FAILED",
                "That search couldn't be run. Check the words or filters, then try again.",
                detail=str(exc),
            ) from exc

    @app.post("/blend")
    def blend_route(body: BlendRequest) -> dict[str, Any]:
        snap = library.current()
        for item in body.matches:
            if snap.store.get(item.sample_id) is None:
                raise not_found("precedent")
        total = sum(item.weight for item in body.matches)
        if total <= 0:
            raise PingalaError(
                "VALIDATION_FAILED",
                "Give at least one precedent a weight above zero, then blend again.",
            )
        weights = [item.weight / total for item in body.matches]
        # Normalised weights are rounded for storage; the last one takes the rounding remainder.
        rounded = [round(w, 6) for w in weights[:-1]]
        rounded.append(round(max(0.0, 1.0 - sum(rounded)), 6))
        matches = [
            {"sample_id": item.sample_id, "weight": w}
            for item, w in zip(body.matches, rounded, strict=True)
        ]
        try:
            return blend(snap.store, matches)
        except BlendError as exc:
            raise PingalaError(
                "VALIDATION_FAILED",
                "These precedents can't be blended together. Try a different set.",
                detail=str(exc),
            ) from exc

    @app.post("/map/feel-to-form")
    def feel_to_form(body: FeelToFormRequest) -> dict[str, Any]:
        return feel_to_form_distributions(body.feel_targets, FEEL_TO_FORM_NOTE)

    @app.get("/samples")
    def list_samples() -> dict[str, Any]:
        return load_places_json(library)

    @app.get("/samples/{sample_id}")
    def sample_detail(sample_id: str) -> dict[str, Any]:
        detail = library.detail(sample_id)
        if detail is None:
            raise not_found("precedent")
        return detail

    @app.get("/samples/{sample_id}/fingerprint")
    def get_fingerprint(sample_id: str, request: Request) -> JSONResponse:
        snap = library.current()
        if snap.store.get(sample_id) is None:
            raise not_found("precedent")
        fingerprint = library.fingerprint(sample_id)
        if fingerprint is None:
            raise PingalaError(
                "NOT_FOUND",
                "This place hasn't been measured yet, so it has no fingerprint. "
                "Pick a measured place instead.",
            )
        return respond(request, "FabricFingerprint", fingerprint)

    return app
