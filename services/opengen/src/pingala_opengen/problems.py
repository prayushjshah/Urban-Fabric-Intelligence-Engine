"""UPS ``Problem`` errors (``packages/schema/jsonschema/errors.schema.json``) for this isolated service.

A local copy of the shape ``pingala_common.errors`` produces (this package cannot depend on the
workspace): ``{code, message, detail?, retryable}`` with ``application/problem+json``.
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

log = logging.getLogger("pingala.opengen")
MEDIA = "application/problem+json"
STATUS = {"VALIDATION_FAILED": 422, "NOT_FOUND": 404, "GENERATION_FAILED": 500,
          "UPSTREAM_UNAVAILABLE": 503, "INTERNAL": 500, "CONFLICT": 409}
RETRYABLE = {"UPSTREAM_UNAVAILABLE", "GENERATION_FAILED", "INTERNAL"}


class Problem(Exception):
    def __init__(self, code: str, message: str, *, detail: str | None = None,
                 status: int | None = None) -> None:
        super().__init__(message)
        self.code, self.message, self.detail = code, message, detail
        self.status = status or STATUS.get(code, 500)

    def body(self) -> dict[str, Any]:
        b: dict[str, Any] = {"code": self.code, "message": self.message,
                             "retryable": self.code in RETRYABLE}
        if self.detail:
            b["detail"] = self.detail
        return b


def install(app: FastAPI) -> None:
    async def _problem(_: Request, exc: Exception) -> JSONResponse:
        assert isinstance(exc, Problem)
        return JSONResponse(exc.body(), status_code=exc.status, media_type=MEDIA)

    async def _validation(_: Request, exc: Exception) -> JSONResponse:
        assert isinstance(exc, RequestValidationError)
        errs = list(exc.errors())
        fields = sorted({".".join(str(p) for p in e.get("loc", ()) if p != "body") for e in errs})
        p = Problem("VALIDATION_FAILED",
                    f"Some of the information sent doesn't look right: {', '.join(fields)}. "
                    "Check these values and try again.",
                    detail="; ".join(f"{'.'.join(map(str, e.get('loc', ())))}: {e.get('msg')}"
                                     for e in errs[:10]))
        return JSONResponse(p.body(), status_code=422, media_type=MEDIA)

    async def _http(_: Request, exc: Exception) -> JSONResponse:
        assert isinstance(exc, StarletteHTTPException)
        code = "NOT_FOUND" if exc.status_code == 404 else "VALIDATION_FAILED"
        p = Problem(code, "That address or method isn't available on this service.",
                    status=exc.status_code)
        return JSONResponse(p.body(), status_code=exc.status_code, media_type=MEDIA)

    async def _unhandled(request: Request, exc: Exception) -> JSONResponse:
        log.exception("unhandled error on %s %s", request.method, request.url.path, exc_info=exc)
        p = Problem("INTERNAL", "Something went wrong in the generative service. Try again.")
        return JSONResponse(p.body(), status_code=500, media_type=MEDIA)

    app.add_exception_handler(Problem, _problem)
    app.add_exception_handler(RequestValidationError, _validation)
    app.add_exception_handler(StarletteHTTPException, _http)
    app.add_exception_handler(Exception, _unhandled)
