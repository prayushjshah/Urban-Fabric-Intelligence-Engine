"""Tracing (T020): OpenTelemetry setup, W3C ``traceparent`` propagation and Envelope trace ids.

- :func:`setup_tracing` installs a tracer provider once per process (console export optional).
- :class:`TraceMiddleware` continues an incoming ``traceparent`` (or starts a trace), exposes the
  trace id on ``request.state.trace_id`` and echoes ``traceparent`` / ``x-trace-id`` on responses.
- :func:`context_from_envelope` continues the trace carried by a UPS ``Envelope`` (``trace_id``),
  so work started from a queue message or workflow joins the originating request's trace.
- :func:`outgoing_headers` injects the current context into calls to other modules.
"""

from __future__ import annotations

import re
import secrets
from collections.abc import Mapping, MutableMapping
from contextvars import ContextVar
from typing import Any, Final

from opentelemetry import context as otel_context
from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import ConsoleSpanExporter, SimpleSpanProcessor, SpanExporter
from opentelemetry.trace import NonRecordingSpan, SpanContext, SpanKind, TraceFlags
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator
from starlette.types import ASGIApp, Message, Receive, Scope, Send

TRACEPARENT: Final = "traceparent"
TRACE_ID_HEADER: Final = "x-trace-id"
_TRACEPARENT_RE = re.compile(r"^00-([0-9a-f]{32})-([0-9a-f]{16})-([0-9a-f]{2})$")

_propagator = TraceContextTextMapPropagator()
_current_trace_id: ContextVar[str | None] = ContextVar("pingala_trace_id", default=None)
_provider: TracerProvider | None = None


def setup_tracing(
    service_name: str,
    *,
    exporter: SpanExporter | None = None,
    console: bool = False,
) -> TracerProvider:
    """Install (once) and return the process tracer provider; later calls add exporters only."""
    global _provider
    if _provider is None:
        _provider = TracerProvider(resource=Resource.create({"service.name": service_name}))
        trace.set_tracer_provider(_provider)
    if exporter is not None:
        _provider.add_span_processor(SimpleSpanProcessor(exporter))
    if console:
        _provider.add_span_processor(SimpleSpanProcessor(ConsoleSpanExporter()))
    return _provider


def get_tracer(name: str = "pingala") -> trace.Tracer:
    return trace.get_tracer(name)


# ---------------------------------------------------------------------------------------------
# W3C trace context helpers


def parse_traceparent(value: str | None) -> tuple[str, str] | None:
    """Return ``(trace_id, parent_span_id)`` for a valid header, else ``None``."""
    if not value:
        return None
    match = _TRACEPARENT_RE.match(value.strip().lower())
    if not match or set(match.group(1)) == {"0"} or set(match.group(2)) == {"0"}:
        return None
    return match.group(1), match.group(2)


def format_traceparent(trace_id: str, span_id: str, sampled: bool = True) -> str:
    return f"00-{trace_id}-{span_id}-{'01' if sampled else '00'}"


def current_trace_id() -> str | None:
    """Trace id of the active span, or the one bound by the middleware."""
    ctx = trace.get_current_span().get_span_context()
    if ctx.is_valid:
        return f"{ctx.trace_id:032x}"
    return _current_trace_id.get()


def context_from_trace_id(trace_id: str) -> otel_context.Context:
    """A context whose remote parent carries ``trace_id`` (32 lowercase hex chars)."""
    span_context = SpanContext(
        trace_id=int(trace_id, 16),
        span_id=int(secrets.token_hex(8), 16) or 1,
        is_remote=True,
        trace_flags=TraceFlags(TraceFlags.SAMPLED),
    )
    return trace.set_span_in_context(NonRecordingSpan(span_context))


def context_from_envelope(envelope: Mapping[str, Any]) -> otel_context.Context:
    """Continue the trace of a UPS ``Envelope``."""
    return context_from_trace_id(str(envelope["trace_id"]))


def outgoing_headers(headers: MutableMapping[str, str] | None = None) -> MutableMapping[str, str]:
    """Inject the current trace context (``traceparent``) into outgoing request headers."""
    carrier: MutableMapping[str, str] = headers if headers is not None else {}
    _propagator.inject(carrier)
    if TRACEPARENT not in carrier:
        trace_id = _current_trace_id.get()
        if trace_id:
            carrier[TRACEPARENT] = format_traceparent(trace_id, secrets.token_hex(8))
    return carrier


# ---------------------------------------------------------------------------------------------
# ASGI middleware


class TraceMiddleware:
    """Pure ASGI middleware: one server span per HTTP request, ``traceparent`` in and out."""

    def __init__(self, app: ASGIApp, service_name: str = "pingala") -> None:
        self.app = app
        self.tracer = get_tracer(service_name)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = {k.decode("latin-1"): v.decode("latin-1") for k, v in scope.get("headers", [])}
        parsed = parse_traceparent(headers.get(TRACEPARENT))
        parent_ctx = _propagator.extract(headers) if parsed else otel_context.Context()
        name = f"{scope.get('method', 'HTTP')} {scope.get('path', '')}"

        with self.tracer.start_as_current_span(
            name, context=parent_ctx, kind=SpanKind.SERVER
        ) as span:
            span_ctx = span.get_span_context()
            if span_ctx.is_valid:
                trace_id, span_id = f"{span_ctx.trace_id:032x}", f"{span_ctx.span_id:016x}"
            else:  # tracing not configured: still propagate ids
                trace_id = parsed[0] if parsed else secrets.token_hex(16)
                span_id = secrets.token_hex(8)
            token = _current_trace_id.set(trace_id)
            scope.setdefault("state", {})["trace_id"] = trace_id
            traceparent = format_traceparent(trace_id, span_id).encode()

            async def send_with_trace(message: Message) -> None:
                if message["type"] == "http.response.start":
                    raw = [
                        (k, v)
                        for k, v in message.get("headers", [])
                        if k.lower() not in (b"traceparent", b"x-trace-id")
                    ]
                    raw += [(b"traceparent", traceparent), (b"x-trace-id", trace_id.encode())]
                    message["headers"] = raw
                    span.set_attribute("http.status_code", message["status"])
                await send(message)

            try:
                await self.app(scope, receive, send_with_trace)
            finally:
                _current_trace_id.reset(token)
