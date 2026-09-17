"""Plain-language error model (T023).

Every error that crosses a service boundary is a UPS ``Problem``
(``packages/schema/jsonschema/errors.schema.json``): ``{code, message, detail?, retryable}``.
``message`` always says what happened and what to do next. Stack traces never leave the process.
"""

from __future__ import annotations

import logging
from typing import Any, Final, Literal

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pingala_schema import is_valid
from starlette.exceptions import HTTPException as StarletteHTTPException

log = logging.getLogger("pingala.errors")

PROBLEM_MEDIA_TYPE: Final = "application/problem+json"

ErrorCode = Literal[
    "UNSUPPORTED_SCHEMA_VERSION",
    "VALIDATION_FAILED",
    "NOT_FOUND",
    "FORBIDDEN",
    "UNAUTHENTICATED",
    "CONFLICT",
    "INTENT_NOT_CONFIRMED",
    "SITE_OUT_OF_RANGE",
    "BOUNDARY_UNREADABLE",
    "CONSTRAINT_VIOLATION",
    "GENERATION_FAILED",
    "TIMEOUT",
    "UPSTREAM_UNAVAILABLE",
    "INTERNAL",
]

#: Default HTTP status per code.
DEFAULT_STATUS: Final[dict[str, int]] = {
    "UNSUPPORTED_SCHEMA_VERSION": 400,
    "VALIDATION_FAILED": 422,
    "NOT_FOUND": 404,
    "FORBIDDEN": 403,
    "UNAUTHENTICATED": 401,
    "CONFLICT": 409,
    "INTENT_NOT_CONFIRMED": 409,
    "SITE_OUT_OF_RANGE": 422,
    "BOUNDARY_UNREADABLE": 422,
    "CONSTRAINT_VIOLATION": 409,
    "GENERATION_FAILED": 500,
    "TIMEOUT": 504,
    "UPSTREAM_UNAVAILABLE": 503,
    "INTERNAL": 500,
}

_RETRYABLE: Final = frozenset({"TIMEOUT", "UPSTREAM_UNAVAILABLE", "GENERATION_FAILED"})


class PingalaError(Exception):
    """An error with a stable code and a message a designer can act on."""

    def __init__(
        self,
        code: ErrorCode,
        message: str,
        *,
        retryable: bool | None = None,
        status: int | None = None,
        detail: str | None = None,
    ) -> None:
        super().__init__(message)
        self.code: ErrorCode = code
        self.message = message
        self.retryable = code in _RETRYABLE if retryable is None else retryable
        self.status = status or DEFAULT_STATUS[code]
        self.detail = detail

    def to_problem(self) -> dict[str, Any]:
        return problem(self.code, self.message, retryable=self.retryable, detail=self.detail)

    def __repr__(self) -> str:
        return f"PingalaError({self.code!r}, {self.message!r}, status={self.status})"


def problem(
    code: str, message: str, *, retryable: bool = False, detail: str | None = None
) -> dict[str, Any]:
    body: dict[str, Any] = {"code": code, "message": message, "retryable": retryable}
    if detail:
        body["detail"] = detail
    return body


def problem_response(error: PingalaError, headers: dict[str, str] | None = None) -> JSONResponse:
    return JSONResponse(
        error.to_problem(), status_code=error.status, media_type=PROBLEM_MEDIA_TYPE, headers=headers
    )


# ---------------------------------------------------------------------------------------------
# Common errors with ready-made wording


def not_found(thing: str) -> PingalaError:
    return PingalaError(
        "NOT_FOUND",
        f"We couldn't find that {thing}. It may have been deleted, or you may not have access. "
        "Check the link or ask the project owner to share it with you.",
    )


def forbidden(action: str) -> PingalaError:
    return PingalaError(
        "FORBIDDEN",
        f"Your role on this project doesn't allow you to {action}. "
        "Ask a project owner to change your role.",
    )


def unauthenticated() -> PingalaError:
    return PingalaError(
        "UNAUTHENTICATED",
        "You're not signed in, or your session has expired. Sign in again to continue.",
    )


def upstream_unavailable(module: str) -> PingalaError:
    return PingalaError(
        "UPSTREAM_UNAVAILABLE",
        f"The {module} service isn't responding right now. Your work is saved; "
        "try again in a minute.",
        retryable=True,
    )


# ---------------------------------------------------------------------------------------------
# FastAPI integration


def _field_label(loc: tuple[Any, ...] | list[Any]) -> str:
    parts = [str(p) for p in loc if p not in ("body", "query", "path", "header")]
    return ".".join(parts) or "request"


def validation_message(errors: list[dict[str, Any]]) -> tuple[str, str]:
    """Turn Pydantic errors into a plain sentence plus a compact technical detail line."""
    fields = sorted({_field_label(e.get("loc", ())) for e in errors})
    missing = sorted({_field_label(e.get("loc", ())) for e in errors if e.get("type") == "missing"})
    if missing and len(missing) == len(fields):
        message = (
            f"Some required information is missing: {', '.join(missing)}. "
            "Fill it in and try again."
        )
    else:
        message = (
            f"Some of the information sent doesn't look right: {', '.join(fields)}. "
            "Check these values and try again."
        )
    detail = "; ".join(f"{_field_label(e.get('loc', ()))}: {e.get('msg', '')}" for e in errors[:10])
    return message, detail


_HTTP_CODES: Final[dict[int, tuple[ErrorCode, str]]] = {
    400: ("VALIDATION_FAILED", "The request couldn't be understood. Check it and try again."),
    401: ("UNAUTHENTICATED", "You're not signed in, or your session has expired. Sign in again."),
    403: ("FORBIDDEN", "You don't have permission to do that. Ask a project owner for access."),
    404: ("NOT_FOUND", "We couldn't find what you were looking for. Check the address."),
    405: ("VALIDATION_FAILED", "That action isn't available here. Check the address and method."),
    409: ("CONFLICT", "That change clashes with the current state. Refresh and try again."),
    413: ("VALIDATION_FAILED", "That file is too large. Try a smaller file."),
    415: ("VALIDATION_FAILED", "That file or content type isn't supported."),
    422: ("VALIDATION_FAILED", "Some of the information sent doesn't look right. Check it."),
}


def install_error_handlers(app: FastAPI) -> None:
    """Make every error response a schema-valid ``Problem`` without internal details."""

    async def _pingala(_: Request, exc: Exception) -> JSONResponse:
        assert isinstance(exc, PingalaError)
        return problem_response(exc)

    async def _validation(_: Request, exc: Exception) -> JSONResponse:
        assert isinstance(exc, RequestValidationError)
        message, detail = validation_message(list(exc.errors()))
        return problem_response(PingalaError("VALIDATION_FAILED", message, detail=detail))

    async def _http(_: Request, exc: Exception) -> JSONResponse:
        assert isinstance(exc, StarletteHTTPException)
        code, message = _HTTP_CODES.get(
            exc.status_code, ("INTERNAL", "Something went wrong on our side. Try again shortly.")
        )
        error = PingalaError(code, message, status=exc.status_code)
        return problem_response(error, headers=getattr(exc, "headers", None))

    async def _unhandled(request: Request, exc: Exception) -> JSONResponse:
        log.exception("Unhandled error on %s %s", request.method, request.url.path, exc_info=exc)
        return problem_response(
            PingalaError(
                "INTERNAL",
                "Something went wrong on our side. Your work is saved; try again, and contact "
                "support if it keeps happening.",
                retryable=True,
            )
        )

    app.add_exception_handler(PingalaError, _pingala)
    app.add_exception_handler(RequestValidationError, _validation)
    app.add_exception_handler(StarletteHTTPException, _http)
    app.add_exception_handler(Exception, _unhandled)


def is_problem(body: Any) -> bool:
    return isinstance(body, dict) and is_valid("Problem", body)


def error_from_problem(body: Any, status: int) -> PingalaError:
    """Rebuild a ``PingalaError`` from an upstream ``Problem`` response (relay as-is)."""
    if not is_problem(body):
        return PingalaError(
            "UPSTREAM_UNAVAILABLE",
            "A service we depend on sent an unexpected reply. Try again in a minute.",
            retryable=True,
            detail=f"upstream status {status}",
        )
    return PingalaError(
        body["code"],
        body["message"],
        retryable=body["retryable"],
        status=status,
        detail=body.get("detail"),
    )
