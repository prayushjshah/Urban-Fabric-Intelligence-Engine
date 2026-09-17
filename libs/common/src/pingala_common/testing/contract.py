"""Contract test harness (T026): one suite, many implementations.

A module's contract suite is written once against an *app factory* and run in-process through
``httpx.ASGITransport``. The same tests run against the mock today and the real service later::

    class IngestContract(ContractSuite):
        targets = {"mock": "pingala_ingest.mock:create_app",
                   "real": "pingala_ingest.app:create_app"}

        async def test_sources(self, client: ContractClient) -> None:
            await client.call("GET", "/sources", expect=200, schema=SOURCE_LIST)

    class TestIngestContract(IngestContract):
        pass

Targets whose module does not exist yet are skipped with a clear reason (not silently passed).
Select targets with ``PINGALA_CONTRACT_TARGETS=mock,real`` (default: both).
"""

from __future__ import annotations

import asyncio
import importlib
import os
import re
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import Any, ClassVar

import httpx
import pytest
import pytest_asyncio
from pingala_schema import iter_errors

from pingala_common.schemas import has_ups_schema, schema_validator, ups_errors

TARGET_NAMES = ("mock", "real")
_TRACEBACK = re.compile(r"Traceback \(most recent call last\)|File \".*\", line \d+")


class ContractFailure(AssertionError):
    pass


def load_app_factory(spec: str) -> Callable[[], Any]:
    """Import ``"package.module:factory"``."""
    module_name, _, attr = spec.partition(":")
    module = importlib.import_module(module_name)
    factory: Callable[[], Any] = getattr(module, attr or "create_app")
    return factory


def schema_errors(
    body: Any, *, ups: str | None = None, schema: dict[str, Any] | None = None
) -> list[str]:
    """Validate against a UPS object/definition name or an inline JSON Schema."""
    if ups is not None:
        if not has_ups_schema(ups):
            raise KeyError(f"Unknown UPS type {ups!r}")
        try:
            return [
                f"{'/'.join(map(str, e.absolute_path)) or '<root>'}: {e.message}"
                for e in iter_errors(ups, body)
            ]
        except KeyError:  # a $defs value object, not a registered top-level object
            return ups_errors(ups, body)
    if schema is not None:
        return [
            f"{'/'.join(map(str, e.absolute_path)) or '<root>'}: {e.message}"
            for e in schema_validator(schema).iter_errors(body)
        ]
    return []


def assert_schema(
    body: Any,
    *,
    ups: str | None = None,
    schema: dict[str, Any] | None = None,
    many: bool = False,
    context: str = "response",
) -> None:
    items = body if many else [body]
    if many and not isinstance(body, list):
        raise ContractFailure(f"{context}: expected a JSON array, got {type(body).__name__}")
    for i, item in enumerate(items):
        errors = schema_errors(item, ups=ups, schema=schema)
        if errors:
            where = f"{context}[{i}]" if many else context
            raise ContractFailure(
                f"{where} is not a valid {ups or 'object'}:\n  " + "\n  ".join(errors[:10])
            )


def assert_problem(body: Any, code: str | None = None) -> dict[str, Any]:
    """A schema-valid Problem, with the expected code and no leaked internals."""
    assert_schema(body, ups="Problem", context="problem")
    if code is not None and body["code"] != code:
        raise ContractFailure(
            f"expected problem code {code}, got {body['code']}: {body['message']}"
        )
    text = f"{body['message']} {body.get('detail', '')}"
    if _TRACEBACK.search(text):
        raise ContractFailure(f"problem leaks a stack trace: {text[:200]}")
    problem: dict[str, Any] = body
    return problem


class ContractClient:
    """Thin wrapper over ``httpx.AsyncClient`` that asserts status codes and body schemas."""

    def __init__(self, http: httpx.AsyncClient) -> None:
        self.http = http

    async def request(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        return await self.http.request(method, path, **kwargs)

    async def call(
        self,
        method: str,
        path: str,
        *,
        expect: int,
        ups: str | None = None,
        schema: dict[str, Any] | None = None,
        many: bool = False,
        **kwargs: Any,
    ) -> Any:
        response = await self.http.request(method, path, **kwargs)
        body = _json(response)
        if response.status_code != expect:
            raise ContractFailure(
                f"{method} {path}: expected HTTP {expect}, got {response.status_code}: "
                f"{str(body)[:500]}"
            )
        if ups or schema:
            assert_schema(body, ups=ups, schema=schema, many=many, context=f"{method} {path}")
        return body

    async def problem(
        self, method: str, path: str, *, expect: int, code: str | None = None, **kwargs: Any
    ) -> dict[str, Any]:
        response = await self.http.request(method, path, **kwargs)
        body = _json(response)
        if response.status_code != expect:
            raise ContractFailure(
                f"{method} {path}: expected HTTP {expect}, got {response.status_code}: "
                f"{str(body)[:500]}"
            )
        return assert_problem(body, code)

    async def wait_for_job(
        self,
        path: str,
        *,
        timeout_s: float = 10.0,
        interval_s: float = 0.01,
        job_schema: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        """Poll a Job resource until it reaches a terminal state; returns every seen stage."""
        deadline = asyncio.get_running_loop().time() + timeout_s
        while True:
            job: dict[str, Any] = await self.call(
                "GET", path, expect=200, schema=job_schema or JOB_SCHEMA, **kwargs
            )
            if job["status"] in ("succeeded", "failed", "cancelled"):
                return job
            if asyncio.get_running_loop().time() > deadline:
                raise ContractFailure(f"job at {path} did not finish within {timeout_s}s: {job}")
            await asyncio.sleep(interval_s)


def _json(response: httpx.Response) -> Any:
    try:
        return response.json()
    except ValueError:
        return response.text


@asynccontextmanager
async def contract_client(
    app: Any,
    *,
    base_url: str = "http://contract.test",
    headers: dict[str, str] | None = None,
    raise_app_exceptions: bool = False,
) -> AsyncIterator[ContractClient]:
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=raise_app_exceptions)
    async with httpx.AsyncClient(transport=transport, base_url=base_url, headers=headers) as http:
        yield ContractClient(http)


def enabled_targets() -> tuple[str, ...]:
    raw = os.environ.get("PINGALA_CONTRACT_TARGETS", ",".join(TARGET_NAMES))
    return tuple(t.strip() for t in raw.split(",") if t.strip())


class ContractSuite:
    """Base class for module contract suites (see module docstring).

    Subclasses define ``targets`` mapping target name (``mock`` / ``real``) to an app factory
    spec. Tests receive a :class:`ContractClient` via the ``client`` fixture.
    """

    targets: ClassVar[dict[str, str]] = {}
    pytestmark: ClassVar[list[pytest.MarkDecorator]] = [pytest.mark.asyncio, pytest.mark.contract]

    @pytest.fixture(params=TARGET_NAMES)
    def target(self, request: pytest.FixtureRequest) -> str:
        name: str = request.param
        if name not in enabled_targets():
            pytest.skip(f"contract target '{name}' disabled by PINGALA_CONTRACT_TARGETS")
        if name not in self.targets:
            pytest.skip(f"no '{name}' implementation registered for this contract")
        return name

    def make_app(self, target: str) -> Any:
        spec = self.targets[target]
        module_name = spec.partition(":")[0]
        try:
            factory = load_app_factory(spec)
        except ModuleNotFoundError as exc:
            if exc.name and module_name.startswith(exc.name):
                pytest.skip(f"'{target}' implementation {module_name} does not exist yet")
            raise
        return factory()

    @pytest_asyncio.fixture
    async def client(self, target: str) -> AsyncIterator[ContractClient]:
        async with contract_client(self.make_app(target)) as client:
            yield client

    # Cross-cutting contract every module honours (inherited by each suite) -------------------

    async def test_health(self, client: ContractClient) -> None:
        body = await client.call("GET", "/healthz", expect=200)
        assert body["status"] == "ok"

    async def test_rejects_unsupported_schema_major(self, client: ContractClient) -> None:
        await client.problem(
            "GET",
            "/healthz",
            expect=400,
            code="UNSUPPORTED_SCHEMA_VERSION",
            headers={"x-ups-version": "2.0.0"},
        )

    async def test_unknown_route_is_plain_problem(self, client: ContractClient) -> None:
        await client.problem("GET", "/no-such-endpoint", expect=404, code="NOT_FOUND")


# ---------------------------------------------------------------------------------------------
# Shared non-UPS response shapes (public API components / module interfaces)

JOB_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["id", "kind", "status", "progress", "result_ids"],
    "properties": {
        "id": {"type": "string", "minLength": 1},
        "kind": {
            "enum": ["generation", "regeneration", "export", "fingerprint", "ingest", "perception"]
        },
        "status": {"enum": ["queued", "running", "succeeded", "failed", "cancelled"]},
        "progress": {
            "type": "object",
            "required": ["stage", "of", "label"],
            "properties": {
                "stage": {"type": "integer", "minimum": 0},
                "of": {"type": "integer", "minimum": 1},
                "label": {"type": "string", "minLength": 1},
            },
        },
        "result_ids": {"type": "array", "items": {"type": "string"}},
    },
}

PRECEDENT_MATCH_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["sample_id", "name", "similarity", "headline_metrics"],
    "properties": {
        "sample_id": {"type": "string", "pattern": "^[0-9A-HJKMNP-TV-Z]{26}$"},
        "name": {"type": "string", "minLength": 1},
        "similarity": {"type": "number", "minimum": 0, "maximum": 1},
        "headline_metrics": {"type": "object"},
    },
}

EXPLANATION_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["statement", "rationale", "provenance"],
    "properties": {
        "statement": {"type": "string", "minLength": 1},
        "rationale": {"type": "string", "minLength": 1},
        "provenance": {
            "$ref": "https://schema.pingala.dev/ups/v1/common.schema.json#/$defs/Provenance"
        },
    },
}
