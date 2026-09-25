"""M8 gateway application (T034): the public REST API in contracts/public-api.openapi.yaml.

Run: ``uv run pingala serve`` (or ``uvicorn pingala_gateway.app:create_app --factory``).
All routes live under ``/v1``. Modules listed in ``PINGALA_MOCKS`` are served in-process by their
mocks; others are called at ``<MODULE>_URL``.
"""

from __future__ import annotations

import logging
import os
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import APIRouter, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pingala_common.config import Settings, get_settings
from pingala_common.errors import PingalaError, install_error_handlers
from pingala_common.service import SchemaVersionMiddleware
from pingala_common.storage import storage_from_settings
from pingala_common.telemetry import TraceMiddleware, setup_tracing
from pingala_schema import UPS_VERSION
from sqlalchemy.engine import make_url

from pingala_gateway.auth.tokens import issue_dev_token, verifier_from_settings
from pingala_gateway.db.session import Database
from pingala_gateway.edit_feedback import install_project_delete_hook
from pingala_gateway.modules import ModuleRegistry
from pingala_gateway.routes import (
    design,
    geocode,
    library,
    local_data,
    projects,
    resume,
    validate,
    variants,
)
from pingala_gateway.schemas import DevTokenRequest
from pingala_gateway.state import GatewayState, StateDep

log = logging.getLogger("pingala.gateway")

API_PREFIX = "/v1"


def build_state(settings: Settings, database: Database | None = None) -> GatewayState:
    return GatewayState(
        settings=settings,
        db=database or Database(settings.database_url),
        modules=ModuleRegistry(settings),
        storage=storage_from_settings(settings),
        verifier=verifier_from_settings(settings),
    )


async def generation_health(state: GatewayState) -> dict[str, Any]:
    """The generator's isolation status, asked of whichever generator is configured.

    A mocked generator, or one that is too old to answer, gives ``{"isolation": "unknown"}``: the
    health endpoint never invents a number it could not read.
    """
    if state.settings.uses_mock("generator"):
        return {"isolation": "mock"}
    try:
        body: Any = await state.modules["generator"].get("/generation-health")
    except Exception:
        return {"isolation": "unknown"}
    return body if isinstance(body, dict) else {"isolation": "unknown"}


def _dev_router() -> APIRouter:
    router = APIRouter(tags=["dev"])

    @router.post("/dev/token", include_in_schema=False)
    async def dev_token(body: DevTokenRequest, state: StateDep) -> dict[str, Any]:
        """Dev-only sign-in used by the web app on mocks. Disabled unless DEV_AUTH=true and
        PINGALA_ENV is not production."""
        if not state.settings.dev_auth_enabled:
            raise PingalaError("NOT_FOUND", "We couldn't find what you were looking for.")
        token = issue_dev_token(
            state.settings,
            email=body.email,
            name=body.name,
            org=body.org,
            role=body.role,
            capabilities=body.capabilities,
        )
        return {
            "access_token": token,
            "token_type": "bearer",
            "expires_in": state.settings.dev_token_ttl_s,
        }

    return router


def create_app(settings: Settings | None = None, database: Database | None = None) -> FastAPI:
    settings = settings or get_settings()
    settings.assert_safe()
    setup_tracing(settings.otel_service_name, console=settings.otel_console_export)
    state = build_state(settings, database)
    # deleting a project strips the free text of its pooled edit feedback
    install_project_delete_hook(settings.pool_salt())

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if make_url(settings.database_url).get_backend_name() == "sqlite":
            # Dev convenience: keep the local SQLite database at the latest migration.
            import asyncio

            from pingala_gateway.db.migrate import upgrade

            await asyncio.to_thread(upgrade, settings.database_url)
        if settings.mocked_modules:
            log.warning("Mocked modules: %s", ", ".join(sorted(settings.mocked_modules)))
        yield
        if state.geocoder is not None:
            await state.geocoder.aclose()
        await state.modules.aclose()
        await state.db.dispose()

    app = FastAPI(
        title="Pingala 1 Public API",
        version="1.0.0",
        description="Urban Fabric Intelligence Engine. See contracts/public-api.openapi.yaml.",
        lifespan=lifespan,
    )
    app.state.gateway = state
    install_error_handlers(app)
    app.add_middleware(SchemaVersionMiddleware, mock=False)
    app.add_middleware(TraceMiddleware, service_name="pingala-gateway")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=[
            "traceparent",
            "x-trace-id",
            "x-ups-version",
            "x-pingala-missing-inputs",
            "x-pingala-reading-fallback",
            "x-pingala-edit-turn",
            "x-pingala-edit-interpreted",
        ],
    )

    started_at = time.monotonic()

    @app.get("/healthz", include_in_schema=False)
    async def healthz() -> dict[str, Any]:
        """What the watchdog (``pingala watchdog``) and a hosting platform read.

        ``generation`` says where design generation runs and how many kernel workers have crashed
        and been replaced since this server started, so a fault is visible rather than silent.
        """
        return {
            "status": "ok",
            "ups_version": UPS_VERSION,
            "mocked_modules": sorted(settings.mocked_modules),
            "dev_auth": settings.dev_auth_enabled,
            "pid": os.getpid(),
            "uptime_s": round(time.monotonic() - started_at, 1),
            "generation": await generation_health(state),
        }

    for router in (
        projects.router,
        resume.router,
        design.router,
        variants.router,
        library.router,
        geocode.router,
        local_data.router,
        validate.router,
    ):
        app.include_router(router, prefix=API_PREFIX)
    if settings.dev_auth_enabled:
        app.include_router(_dev_router(), prefix=API_PREFIX)
    return app
