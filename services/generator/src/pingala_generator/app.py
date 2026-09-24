"""M7 Generator service (T085): the real ``GenerateWorkflow`` over the own geometry kernel.

Same HTTP contract as ``mock.py`` (contracts/module-interfaces.md M7), so the shared contract suite
runs against both. Generation runs the eight kernel stages off the event loop and reports each
stage's plain-language label as progress.

Inputs are resolved in this order: inline ``intent`` / ``site_context`` in the request, then the
upstream intent and site services (``INTENT_URL`` / ``SITE_URL``), then — in dev only, while those
modules are mocked — the canonical GS-01 fixtures.

Every kernel run happens in an isolated child process (``isolate.py``), so a native fault cannot
take this service down: the child is replaced, the same seed is run again, and a run that stops
twice is reported as having stopped. An options study keeps the options that did finish and says
how many stopped.
"""

from __future__ import annotations

import asyncio
import copy
import logging
from typing import Any

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pingala_common.config import get_settings
from pingala_common.errors import PingalaError, not_found
from pingala_common.schemas import require_ups
from pingala_common.service import add_job_routes, create_service_app, respond
from pingala_common.workflows import LocalJobRunner, Progress
from pingala_kernel import STAGES
from pingala_schema import factories

from pingala_generator.isolate import generate_isolated, realise_isolated
from pingala_generator.isolate import status as isolation_status
from pingala_generator.memory_hook import design_memory_priors
from pingala_generator.mock import (
    MAX_SEED,
    GenerationRequest,
    OptionsBook,
    default_seed,
    options_label,
)
from pingala_generator.optimiser import Candidate, Optimiser, finalise

log = logging.getLogger("pingala.generator")

#: Every option stopped twice on its own seed: there is nothing to show, and we say so.
ALL_OPTIONS_STOPPED = (
    "Every option we tried hit an error on this site, twice on the same seed, so there is nothing "
    "to show yet. Your brief, site and settings are safe. Try a different site boundary, or send "
    "this to us with the project name."
)


async def _fetch(module: str, path: str, object_type: str) -> dict[str, Any] | None:
    base = get_settings().module_url(module)
    if not base or base == "inprocess":  # in-process preview: callers send intent/site inline
        return None
    async with httpx.AsyncClient(base_url=base, timeout=10.0) as client:
        response = await client.get(path)
    if response.status_code == 404:
        return None
    if response.status_code >= 400:
        raise PingalaError(
            "UPSTREAM_UNAVAILABLE",
            f"The {module} service isn't responding right now. Try again in a moment.",
            retryable=True,
            detail=f"GET {path} -> {response.status_code}",
        )
    payload: dict[str, Any] = response.json()
    require_ups(object_type, payload, module)
    return payload


def _dev_fixture(module: str, wanted_id: str, fixture: dict[str, Any]) -> dict[str, Any] | None:
    settings = get_settings()
    if settings.pingala_env == "production" or not settings.uses_mock(module):
        return None
    return fixture if fixture["id"] == wanted_id else None


async def resolve_intent(body: GenerationRequest) -> dict[str, Any]:
    intent = body.intent
    if intent is None:
        intent = await _fetch("intent", f"/intents/{body.intent_id}", "DesignIntent")
    if intent is None:
        intent = _dev_fixture(
            "intent", body.intent_id, factories.design_intent("GS-01", "confirmed")
        )
    if intent is None:
        raise not_found("design intent")
    if intent.get("id") != body.intent_id:
        raise PingalaError(
            "VALIDATION_FAILED",
            "The intent sent doesn't match intent_id. Send the matching intent.",
        )
    require_ups("DesignIntent", intent, "intent")
    if intent.get("status") != "confirmed":
        raise PingalaError(
            "INTENT_NOT_CONFIRMED",
            "Review and confirm the design intent before generating. Open the intent card and "
            "choose Confirm.",
        )
    return intent


async def resolve_site(body: GenerationRequest, intent: dict[str, Any]) -> dict[str, Any]:
    site = body.site_context
    site_id = body.site_context_id or (site or {}).get("id") or intent["site_context_id"]
    if site is None:
        site = await _fetch("site", f"/sites/{site_id}", "SiteContext")
    if site is None:
        site = _dev_fixture("site", site_id, factories.site_context("GS-01"))
    if site is None:
        raise not_found("site")
    require_ups("SiteContext", site, "site_context")
    return site


def create_app() -> FastAPI:
    app = create_service_app(
        "generator", mock=False, description="Deterministic district generation (own kernel)."
    )
    runner = LocalJobRunner()
    variants: dict[str, dict[str, Any]] = {}
    book = OptionsBook(runner, variants)
    add_job_routes(app, runner)

    @app.post("/generations", status_code=202)
    async def create_generation(body: GenerationRequest) -> dict[str, Any]:
        for lock in body.locks:
            require_ups("Lock", lock, "lock")
        intent = copy.deepcopy(await resolve_intent(body))
        site = await resolve_site(body, intent)
        if body.locks:
            known = {lk["id"] for lk in intent.get("locks", [])}
            intent["locks"] = [
                *intent.get("locks", []),
                *(lk for lk in body.locks if lk["id"] not in known),
            ]
        base_seed = body.seed if body.seed is not None else default_seed(body.intent_id)
        if body.strategy == "options":
            return submit_options(intent, site, body.n_variants, base_seed)
        seeds = [(base_seed + i) % (MAX_SEED + 1) for i in range(body.n_variants)]

        async def work(progress: Progress) -> None:
            for seed in seeds:
                variant = await asyncio.to_thread(
                    generate_isolated, intent, site, seed, progress.stage
                )
                variants[variant["id"]] = variant
                progress.add_result(variant["id"])

        return runner.submit("generation", work, stages=len(STAGES)).to_api()

    def submit_options(
        intent: dict[str, Any], site: dict[str, Any], n: int, base_seed: int
    ) -> dict[str, Any]:
        """US4: a seeded NSGA-II options study; options stream as they finish, best first at the
        end. One isolated kernel run per candidate, off the event loop (in-process batch).

        One candidate that stops twice on the same seed does not end the study: it is counted and
        the rest continue, so the gallery shows what really finished and says what did not."""
        optimiser = Optimiser(intent, site, n, base_seed)
        optimiser.priors = design_memory_priors(intent, site, n)  # [] unless the setting is on

        def realise_one(candidate: Candidate) -> dict[str, Any] | None:
            """One option, isolated. ``None`` when the same seed stopped twice."""
            try:
                return realise_isolated(
                    optimiser.intent,
                    optimiser.site,
                    candidate.seed,
                    candidate.genome,
                    label=candidate.label,
                    index=candidate.index,
                    base_seed=optimiser.base_seed,
                    origin=candidate.origin,
                    set_id=optimiser.set_id,
                )
            except PingalaError as exc:
                if exc.code != "GENERATION_FAILED":
                    raise
                log.warning(
                    "option %s (seed %s) stopped: %s",
                    candidate.label,
                    candidate.seed,
                    exc.detail,
                )
                return None

        async def work(progress: Progress) -> None:
            done = 0
            stopped = 0
            optimiser.set_id = progress.job_id  # DesignOption.set_id (RFC-0008)
            book.phase(progress.job_id, "exploring")
            progress.stage(0, options_label("exploring", 0, n))

            async def run(candidate: Candidate) -> dict[str, Any] | None:
                """One option. Counts a stop instead of ending the study."""
                nonlocal done, stopped
                variant = await asyncio.to_thread(realise_one, candidate)
                done += 1
                if variant is None:
                    stopped += 1
                    book.stopped(progress.job_id)
                    return None
                variants[variant["id"]] = variant
                optimiser.record(candidate, variant)
                return variant

            for candidate in optimiser.explore():
                variant = await run(candidate)
                if variant is not None:
                    progress.add_result(variant["id"])
                progress.stage(done, options_label("exploring", done, n))
            if not optimiser.population:
                raise PingalaError("GENERATION_FAILED", ALL_OPTIONS_STOPPED)
            while children := optimiser.breed():
                book.phase(progress.job_id, "improving")
                progress.stage(done, options_label("improving", done, n))
                for candidate in children:
                    await run(candidate)
                    progress.stage(done, options_label("improving", done, n))
                optimiser.survive(children)
            ranked = optimiser.result()
            finalise(ranked, variants)
            progress.set_results([c.variant_id for c in ranked if c.variant_id])
            book.phase(progress.job_id, "done")
            progress.stage(
                optimiser.total_evaluations, options_label("done", n, n, stopped=stopped)
            )

        job = runner.submit("generation", work, stages=optimiser.total_evaluations)
        book.open(job.id, n)
        return job.to_api()

    @app.get("/generations/{job_id}/options")
    async def get_options(job_id: str) -> dict[str, Any]:
        return book.summary(job_id)

    @app.get("/generation-health", include_in_schema=False)
    async def generation_health() -> dict[str, Any]:
        """How design generation is running: isolation mode, live workers, crashes and retries.
        The watchdog and the health endpoint read this."""
        return isolation_status()

    @app.get("/variants/{variant_id}")
    async def get_variant(variant_id: str, request: Request) -> JSONResponse:
        variant = variants.get(variant_id)
        if variant is None:
            raise not_found("design variant")
        return respond(request, "DesignVariant", variant)

    return app
