"""Shared FastAPI app factory for module services and their mocks.

Every module app gets: Problem error handlers, trace propagation, ``GET /healthz``, schema-version
negotiation via the ``X-UPS-Version`` request header, and optional Envelope responses (send
``Accept: application/vnd.pingala.envelope+json``).
"""

from __future__ import annotations

from typing import Any, Final

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pingala_schema import UPS_VERSION, make_envelope
from pingala_schema.envelope import UnsupportedSchemaVersion, negotiate_version
from starlette.types import ASGIApp, Receive, Scope, Send

from pingala_common.errors import PingalaError, install_error_handlers, problem_response
from pingala_common.telemetry import TraceMiddleware, current_trace_id
from pingala_common.workflows import LocalJobRunner

UPS_VERSION_HEADER: Final = "x-ups-version"
ENVELOPE_MEDIA_TYPE: Final = "application/vnd.pingala.envelope+json"
MOCK_HEADER: Final = "x-pingala-mock"


class SchemaVersionMiddleware:
    """Reject requests that declare an unsupported UPS MAJOR version; advertise ours."""

    def __init__(self, app: ASGIApp, *, mock: bool = False) -> None:
        self.app = app
        self.mock = mock

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = dict(scope.get("headers", []))
        requested = headers.get(UPS_VERSION_HEADER.encode())
        if requested is not None:
            try:
                negotiate_version(requested.decode("latin-1"))
            except UnsupportedSchemaVersion:
                error = PingalaError(
                    "UNSUPPORTED_SCHEMA_VERSION",
                    f"This service speaks schema version {UPS_VERSION.split('.')[0]}.x, but the "
                    "request used a different major version. Update the client and try again.",
                    detail=f"requested {requested.decode('latin-1')}, supported {UPS_VERSION}",
                )
                await problem_response(error)(scope, receive, send)
                return

        async def send_with_version(message: Any) -> None:
            if message["type"] == "http.response.start":
                extra = [(UPS_VERSION_HEADER.encode(), UPS_VERSION.encode())]
                if self.mock:
                    extra.append((MOCK_HEADER.encode(), b"true"))
                message["headers"] = [*message.get("headers", []), *extra]
            await send(message)

        await self.app(scope, receive, send_with_version)


def create_service_app(name: str, *, mock: bool, description: str = "") -> FastAPI:
    kind = "mock" if mock else "service"
    app = FastAPI(
        title=f"Pingala {name} {kind}",
        version=UPS_VERSION,
        description=description or f"Pingala {name} module ({kind}).",
    )
    install_error_handlers(app)
    app.add_middleware(SchemaVersionMiddleware, mock=mock)
    app.add_middleware(TraceMiddleware, service_name=f"pingala-{name}")

    @app.get("/healthz", include_in_schema=False)
    async def healthz() -> dict[str, Any]:
        return {"status": "ok", "module": name, "mock": mock, "ups_version": UPS_VERSION}

    return app


def wants_envelope(request: Request) -> bool:
    return ENVELOPE_MEDIA_TYPE in request.headers.get("accept", "")


def respond(
    request: Request, object_type: str, payload: dict[str, Any], status_code: int = 200
) -> JSONResponse:
    """Return ``payload`` as-is, or wrapped in a UPS Envelope when the caller asked for one."""
    if wants_envelope(request):
        body = make_envelope(object_type, payload, trace_id=current_trace_id())
        return JSONResponse(body, status_code=status_code, media_type=ENVELOPE_MEDIA_TYPE)
    return JSONResponse(payload, status_code=status_code)


def add_job_routes(app: FastAPI, runner: LocalJobRunner) -> None:
    """``GET /jobs/{job_id}`` returning the public-API ``Job`` shape (failed jobs included)."""

    @app.get("/jobs/{job_id}", tags=["jobs"])
    async def get_job(job_id: str) -> dict[str, Any]:
        return runner.get(job_id).to_api()
