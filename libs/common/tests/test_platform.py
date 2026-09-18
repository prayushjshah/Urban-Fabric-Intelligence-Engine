"""Unit tests for the shared platform: config, errors, telemetry, storage, workflows, jsonpatch."""

from __future__ import annotations

import asyncio
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from pingala_common.config import Settings, UnsafeConfiguration
from pingala_common.errors import PingalaError, error_from_problem, install_error_handlers
from pingala_common.jsonpatch import PatchError, apply_patch, resolve
from pingala_common.storage import (
    LocalStorage,
    S3Storage,
    is_checksum,
    is_storage_uri,
    legacy_storage_uri,
    sha256_bytes,
    sha256_file,
)
from pingala_common.telemetry import (
    TraceMiddleware,
    context_from_envelope,
    current_trace_id,
    format_traceparent,
    get_tracer,
    outgoing_headers,
    parse_traceparent,
    setup_tracing,
)
from pingala_common.testing.contract import assert_problem
from pingala_common.workflows import LocalJobRunner, Progress, get_job_runner
from pingala_schema import is_valid, make_envelope
from pingala_schema.factories import problem
from pydantic import BaseModel

# ---- config


def test_settings_parse_mocks_and_origins() -> None:
    s = Settings(_env_file=None, pingala_mocks="site, intent", cors_origins="http://a, http://b")
    assert s.mocked_modules == {"site", "intent"}
    assert s.uses_mock("site") and not s.uses_mock("generator")
    assert s.cors_origins == ["http://a", "http://b"]
    assert Settings(_env_file=None, pingala_mocks="none").mocked_modules == frozenset()
    assert len(Settings(_env_file=None).mocked_modules) == 8


def test_settings_reject_unknown_module() -> None:
    with pytest.raises(ValueError, match="unknown module"):
        Settings(_env_file=None, pingala_mocks="site,teleporter")


def test_env_file_with_inline_comments(tmp_path: Path) -> None:
    env = tmp_path / ".env"
    env.write_text("PINGALA_MOCKS=all                 # all | none\nDEV_AUTH=true   # dev only\n")
    s = Settings(_env_file=env)
    assert s.pingala_mocks == "all" and s.dev_auth is True


def test_dev_auth_refused_in_production() -> None:
    s = Settings(_env_file=None, pingala_env="production", dev_auth=True, pingala_mocks="none")
    assert not s.dev_auth_enabled
    with pytest.raises(UnsafeConfiguration, match="DEV_AUTH"):
        s.assert_safe()
    with pytest.raises(UnsafeConfiguration, match="PINGALA_MOCKS"):
        Settings(_env_file=None, pingala_env="production").assert_safe()


# ---- errors


class Body(BaseModel):
    name: str
    size: int


def _error_app() -> FastAPI:
    app = FastAPI()
    install_error_handlers(app)

    @app.get("/boom")
    async def boom() -> None:
        raise RuntimeError("secret internal detail")

    @app.get("/nope")
    async def nope() -> None:
        raise PingalaError("SITE_OUT_OF_RANGE", "Too small. Draw a bigger site.")

    @app.post("/body")
    async def body(payload: Body) -> Body:
        return payload

    return app


@pytest.mark.asyncio
async def test_errors_are_plain_problems() -> None:
    transport = httpx.ASGITransport(app=_error_app(), raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://t") as client:
        r = await client.get("/boom")
        assert r.status_code == 500 and r.headers["content-type"] == "application/problem+json"
        assert_problem(r.json(), "INTERNAL")
        assert "secret" not in r.text and "Traceback" not in r.text

        r = await client.get("/nope")
        assert r.status_code == 422 and assert_problem(r.json(), "SITE_OUT_OF_RANGE")

        r = await client.post("/body", json={"size": "big"})
        body = assert_problem(r.json(), "VALIDATION_FAILED")
        assert r.status_code == 422 and "name" in body["message"] and "size" in body["message"]

        r = await client.post("/body", json={})
        assert "missing" in r.json()["message"]

        r = await client.get("/missing")
        assert r.status_code == 404 and assert_problem(r.json(), "NOT_FOUND")


def test_error_from_problem_round_trip() -> None:
    err = error_from_problem(problem("BOUNDARY_UNREADABLE"), 422)
    assert err.code == "BOUNDARY_UNREADABLE" and err.status == 422
    assert is_valid("Problem", err.to_problem())
    garbage = error_from_problem("<html>bad gateway</html>", 502)
    assert garbage.code == "UPSTREAM_UNAVAILABLE" and garbage.retryable


# ---- telemetry


def test_traceparent_parsing() -> None:
    tid, sid = "4bf92f3577b34da6a3ce929d0e0e4736", "00f067aa0ba902b7"
    assert parse_traceparent(format_traceparent(tid, sid)) == (tid, sid)
    assert parse_traceparent("00-" + "0" * 32 + "-" + sid + "-01") is None
    assert parse_traceparent("garbage") is None and parse_traceparent(None) is None


@pytest.mark.asyncio
async def test_middleware_continues_incoming_trace() -> None:
    exporter = InMemorySpanExporter()
    setup_tracing("pingala-test", exporter=exporter)
    app = FastAPI()
    seen: dict[str, str | None] = {}

    @app.get("/")
    async def root() -> dict[str, str]:
        seen["trace_id"] = current_trace_id()
        seen["outgoing"] = outgoing_headers().get("traceparent")
        return {}

    tid = "4bf92f3577b34da6a3ce929d0e0e4736"
    wrapped = TraceMiddleware(app, service_name="test")
    transport = httpx.ASGITransport(app=wrapped)
    async with httpx.AsyncClient(transport=transport, base_url="http://t") as client:
        r = await client.get(
            "/", headers={"traceparent": format_traceparent(tid, "00f067aa0ba902b7")}
        )
        assert r.headers["x-trace-id"] == tid and tid in r.headers["traceparent"]
        assert seen["trace_id"] == tid and tid in (seen["outgoing"] or "")
        fresh = await client.get("/")
        assert fresh.headers["x-trace-id"] != tid
    assert any(f"{s.context.trace_id:032x}" == tid for s in exporter.get_finished_spans())


def test_envelope_trace_context() -> None:
    setup_tracing("pingala-test")
    envelope = make_envelope("Problem", problem())
    with get_tracer().start_as_current_span("work", context=context_from_envelope(envelope)):
        assert current_trace_id() == envelope["trace_id"]


# ---- storage


def test_local_storage_round_trip(tmp_path: Path) -> None:
    store = LocalStorage(tmp_path)
    obj = store.put_bytes("exports/a/model.geojson", b"{}", "application/geo+json")
    assert obj.checksum == sha256_bytes(b"{}") and is_checksum(obj.checksum)
    assert obj.size_bytes == 2 and store.exists("exports/a/model.geojson")
    assert store.get_verified("exports/a/model.geojson", obj.checksum) == b"{}"
    assert sha256_file(tmp_path / "exports/a/model.geojson") == obj.checksum
    # UPS 1.3.0 StorageUri (RFC-0005): a key relative to the root, never a local path.
    assert obj.uri == "store://exports/a/model.geojson" == store.uri_for(obj.key)
    assert is_storage_uri(obj.uri)
    assert store.path_for_uri(obj.uri) == (tmp_path / "exports/a/model.geojson").resolve()
    assert store.download_url(obj.key).startswith("file:")  # dev-only browser link
    store.delete("exports/a/model.geojson")
    assert not store.exists("exports/a/model.geojson")
    with pytest.raises(PingalaError) as missing:
        store.get_bytes("exports/a/model.geojson")
    assert missing.value.code == "NOT_FOUND"


def test_local_storage_uris_and_legacy_file_uris(tmp_path: Path) -> None:
    store = LocalStorage(tmp_path / "root")
    path = store.root / "osm" / "cells" / "a.json"
    path.parent.mkdir(parents=True)
    path.write_bytes(b"{}")
    assert store.uri_for_path(path) == "store://osm/cells/a.json"
    legacy = path.as_uri()  # what 1.2.0-era records hold (file:///C:/Users/...)
    assert store.key_for_uri(legacy) == "osm/cells/a.json"
    assert store.key_for_uri("store://osm/cells/a.json") == "osm/cells/a.json"
    assert legacy_storage_uri(legacy, store.root) == "store://osm/cells/a.json"
    # Without a root, the raw-data root convention: what follows the last /raw/ segment.
    assert legacy_storage_uri("file:///C:/Users/x/data/raw/osm/k.json") == "store://osm/k.json"
    assert legacy_storage_uri("file:///tmp/elsewhere.json") == "file:///tmp/elsewhere.json"
    assert legacy_storage_uri("s3://b/k") == "s3://b/k"
    outside = (tmp_path / "other.json").as_uri()
    for bad in (outside, "s3://b/k", "store://../x"):
        with pytest.raises(PingalaError):
            store.key_for_uri(bad)
    with pytest.raises(PingalaError):
        store.uri_for_path(tmp_path / "other.json")
    for uri in ("store://a/b.json", "s3://bucket/k", "seed://library/x/osm/streets"):
        assert is_storage_uri(uri)
    for uri in (legacy, "C:/x.json", "/home/x", "store:///C:/x", "https://x.test/a", ""):
        assert not is_storage_uri(uri)


@pytest.mark.parametrize("key", ["../escape.txt", "/abs.txt", "a//b", ""])
def test_storage_rejects_unsafe_keys(tmp_path: Path, key: str) -> None:
    with pytest.raises(PingalaError):
        LocalStorage(tmp_path).put_bytes(key, b"x")


def test_s3_storage_with_fake_client() -> None:
    class FakeS3:
        def __init__(self) -> None:
            self.objects: dict[str, bytes] = {}

        def put_object(self, Bucket: str, Key: str, Body: bytes, **_: object) -> None:
            self.objects[Key] = Body

        def get_object(self, Bucket: str, Key: str) -> dict[str, object]:
            import io

            return {"Body": io.BytesIO(self.objects[Key])}

    store = S3Storage("pingala", client=FakeS3())
    obj = store.put_bytes("x/y.bin", b"abc")
    assert obj.uri == "s3://pingala/x/y.bin" and store.get_bytes("x/y.bin") == b"abc"


# ---- workflows


@pytest.mark.asyncio
async def test_local_job_runner_progress_and_failure() -> None:
    runner = LocalJobRunner()

    async def ok(progress: Progress) -> None:
        for i in range(1, 4):
            progress.stage(i, f"Step {i}")
            await asyncio.sleep(0)
        progress.add_result("R1")

    async def bad(progress: Progress) -> None:
        raise ValueError("internal")

    job = runner.submit("generation", ok, stages=3)
    done = await runner.wait(job.id)
    assert done.to_api() == {
        "id": job.id,
        "kind": "generation",
        "status": "succeeded",
        "progress": {"stage": 3, "of": 3, "label": "Step 3"},
        "result_ids": ["R1"],
    }
    failed = await runner.wait(runner.submit("export", bad).id)
    assert failed.status == "failed" and "internal" not in failed.label
    with pytest.raises(PingalaError):
        runner.get("missing")


@pytest.mark.asyncio
async def test_runner_falls_back_without_temporal() -> None:
    choice = await get_job_runner(Settings(_env_file=None, pingala_mocks="none"))
    assert choice.temporal_client is None and isinstance(choice.runner, LocalJobRunner)


# ---- jsonpatch


def test_json_patch_operations() -> None:
    doc = {"a": {"b": [1, 2]}, "c": 1}
    out = apply_patch(
        doc,
        [
            {"op": "add", "path": "/a/b/-", "value": 3},
            {"op": "replace", "path": "/c", "value": 2},
            {"op": "copy", "from": "/c", "path": "/d"},
            {"op": "move", "from": "/d", "path": "/e"},
            {"op": "remove", "path": "/a/b/0"},
            {"op": "test", "path": "/e", "value": 2},
        ],
    )
    assert out == {"a": {"b": [2, 3]}, "c": 2, "e": 2}
    assert doc == {"a": {"b": [1, 2]}, "c": 1}, "original untouched"
    assert resolve({"x~y": {"a/b": 1}}, "/x~0y/a~1b") == 1
    with pytest.raises(PatchError):
        apply_patch(doc, [{"op": "replace", "path": "/zzz", "value": 1}])
    with pytest.raises(PatchError):
        apply_patch(doc, [{"op": "test", "path": "/c", "value": 99}])
