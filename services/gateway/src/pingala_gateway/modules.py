"""Clients for module services. Mocked modules are called in-process through
``httpx.ASGITransport``; real ones over HTTP at ``<MODULE>_URL``. Upstream ``Problem`` responses are
relayed unchanged.

``<MODULE>_URL=inprocess`` runs the *real* module app inside the gateway process (single-machine
preview without Docker or separate servers). Never use it in production."""

from __future__ import annotations

import importlib
from collections.abc import Callable
from typing import Any

import httpx
from pingala_common.config import MODULES, Settings
from pingala_common.errors import PingalaError, error_from_problem, upstream_unavailable
from pingala_common.telemetry import outgoing_headers

INPROCESS = "inprocess"

LABELS = {
    "ingest": "data ingestion",
    "fabric": "fabric analysis",
    "perception": "perception",
    "knowledge": "precedent library",
    "intent": "design intent",
    "site": "site processing",
    "generator": "design generation",
    "datahub": "local city data",
}


def _mock_factories(settings: Settings) -> dict[str, Callable[[], Any]]:
    delay = settings.mock_stage_delay_s

    def ingest() -> Any:
        from pingala_ingest.mock import create_app

        return create_app(stage_delay_s=delay)

    def fabric() -> Any:
        from pingala_fabric.mock import create_app

        return create_app(stage_delay_s=delay)

    def perception() -> Any:
        from pingala_perception.mock import create_app

        return create_app(stage_delay_s=delay)

    def knowledge() -> Any:
        from pingala_knowledge.mock import create_app

        return create_app()

    def intent() -> Any:
        from pingala_intent.mock import create_app

        return create_app()

    def site() -> Any:
        from pingala_site.mock import create_app

        return create_app()

    def generator() -> Any:
        from pingala_generator.mock import create_app

        return create_app(stage_delay_s=delay)

    def datahub() -> Any:
        from pingala_datahub.mock import create_app

        return create_app()

    return {
        "ingest": ingest,
        "fabric": fabric,
        "perception": perception,
        "knowledge": knowledge,
        "intent": intent,
        "site": site,
        "generator": generator,
        "datahub": datahub,
    }


class ModuleClient:
    def __init__(self, name: str, http: httpx.AsyncClient | None, *, mocked: bool) -> None:
        self.name = name
        self.mocked = mocked
        self._http = http

    async def request(
        self,
        method: str,
        path: str,
        *,
        json: Any = None,
        params: dict[str, Any] | None = None,
        files: dict[str, Any] | None = None,
        data: dict[str, Any] | None = None,
    ) -> Any:
        body, _ = await self.request_with_headers(
            method, path, json=json, params=params, files=files, data=data
        )
        return body

    async def request_with_headers(
        self,
        method: str,
        path: str,
        *,
        json: Any = None,
        params: dict[str, Any] | None = None,
        files: dict[str, Any] | None = None,
        data: dict[str, Any] | None = None,
    ) -> tuple[Any, httpx.Headers]:
        """Like :meth:`request`, but also returns the upstream response headers."""
        if self._http is None:
            raise PingalaError(
                "UPSTREAM_UNAVAILABLE",
                f"The {LABELS[self.name]} service isn't configured on this server. "
                "Ask an administrator to enable it.",
                retryable=False,
                detail=f"{self.name.upper()}_URL is not set and the module is not mocked",
            )
        headers = dict(outgoing_headers())
        try:
            response = await self._http.request(
                method, path, json=json, params=params, files=files, data=data, headers=headers
            )
        except httpx.TransportError as exc:
            raise upstream_unavailable(LABELS[self.name]) from exc
        try:
            body = response.json()
        except ValueError:
            body = response.text
        if response.status_code >= 400:
            raise error_from_problem(body, response.status_code)
        return body, response.headers

    async def get(self, path: str, **kwargs: Any) -> Any:
        return await self.request("GET", path, **kwargs)

    async def post(self, path: str, **kwargs: Any) -> Any:
        return await self.request("POST", path, **kwargs)

    async def aclose(self) -> None:
        if self._http is not None:
            await self._http.aclose()


class ModuleRegistry:
    def __init__(self, settings: Settings) -> None:
        factories = _mock_factories(settings)
        self._clients: dict[str, ModuleClient] = {}
        for name in MODULES:
            if settings.uses_mock(name):
                transport = httpx.ASGITransport(app=factories[name]())
                http = httpx.AsyncClient(
                    transport=transport, base_url=f"http://{name}.mock", timeout=30
                )
                self._clients[name] = ModuleClient(name, http, mocked=True)
            elif settings.module_url(name) == INPROCESS:
                module = importlib.import_module(f"pingala_{name}.app")
                # A module that other in-process modules also call (the Data Hub) exposes one
                # shared app per process, so every caller sees the same queue and database.
                factory = getattr(module, "shared_app", None) or module.create_app
                app = factory()
                http = httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=app),
                    base_url=f"http://{name}.local",
                    timeout=120,
                )
                self._clients[name] = ModuleClient(name, http, mocked=False)
            else:
                url = settings.module_url(name)
                remote = httpx.AsyncClient(base_url=url, timeout=30) if url else None
                self._clients[name] = ModuleClient(name, remote, mocked=False)

    def __getitem__(self, name: str) -> ModuleClient:
        return self._clients[name]

    async def aclose(self) -> None:
        for client in self._clients.values():
            await client.aclose()
