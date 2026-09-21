"""CPU tests: pickle review, environment scrubbing, localhost-only binding, API error shape."""

from __future__ import annotations

import base64
import os
import pickle
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from pingala_opengen.app import Runtimes, create_app
from pingala_opengen.isolation import check_bind_host, scrub_environment
from pingala_opengen.pickle_review import review


class _Evil:
    def __reduce__(self):
        return (os.system, ("echo pwned",))


def test_review_flags_code_execution_without_running_it(tmp_path: Path) -> None:
    p = tmp_path / "evil.pkl"
    p.write_bytes(pickle.dumps({"w": [1.0, 2.0], "x": _Evil()}))
    rep = review(p)
    assert any(g.endswith(".system") for g in rep.risky_globals)
    clean = tmp_path / "clean.pkl"
    clean.write_bytes(pickle.dumps({"w": [1.0, 2.0]}))
    assert review(clean).unsafe_globals == []


def test_review_extracts_embedded_source(tmp_path: Path) -> None:
    src = "import torch\n\nclass Net:\n    pass\n" + "# pad\n" * 60 + "import subprocess\n"
    p = tmp_path / "persist.pkl"
    p.write_bytes(pickle.dumps({"module_src": src}))
    rep = review(p)
    assert rep.sources and "process" in rep.sources[0]["findings"]


def test_scrub_environment_removes_secrets(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    monkeypatch.setenv("DATABASE_URL", "postgres://x")
    monkeypatch.setenv("OPENGEN_DEVICE", "cpu")
    removed = scrub_environment()
    assert "GEMINI_API_KEY" in removed and "GEMINI_API_KEY" not in os.environ
    assert "DATABASE_URL" not in os.environ and os.environ["OPENGEN_DEVICE"] == "cpu"


def test_only_localhost() -> None:
    assert check_bind_host("127.0.0.1") == "127.0.0.1"
    with pytest.raises(SystemExit):
        check_bind_host("0.0.0.0")


def _client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    for k in ("OPENGEN_WEIGHTS_DIR", "OPENGEN_ASSETS_DIR", "OPENGEN_STYLEGAN3_DIR",
              "OPENGEN_DATAHUB_DB"):
        monkeypatch.delenv(k, raising=False)
    return TestClient(create_app(Runtimes()), raise_server_exceptions=False)


def _is_problem(body: dict) -> bool:
    return set(body) <= {"code", "message", "detail", "retryable"} and body["message"] and \
        isinstance(body["retryable"], bool)


def test_problems_when_models_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    c = _client(monkeypatch)
    assert c.get("/healthz").json()["status"] == "ok"
    r = c.post("/inpaint", json={"window": {"centre": [72.84, 19.12], "size_m": 600},
                                 "mask": {"type": "Polygon", "coordinates": [[[72.84, 19.12],
                                          [72.841, 19.12], [72.841, 19.121], [72.84, 19.12]]]}})
    assert r.status_code == 503 and r.headers["content-type"].startswith("application/problem+json")
    assert _is_problem(r.json()) and r.json()["code"] == "UPSTREAM_UNAVAILABLE"
    r = c.post("/generate", json={"city_label": "Berlin"})
    assert r.status_code == 503 and _is_problem(r.json())
    r = c.post("/inpaint", json={"window": {"centre": [72.84, 19.12], "size_m": 5000}, "mask": {}})
    assert r.status_code == 422 and r.json()["code"] == "VALIDATION_FAILED"


def test_vectorise_route(monkeypatch: pytest.MonkeyPatch) -> None:
    c = _client(monkeypatch)
    a = np.zeros((4, 128, 128), np.uint8)
    a[[0, 2, 3]] = 0
    a[2, 60:68, :] = 255  # one street across
    a[0, 20:50, 20:50] = 255
    a[1, 20:50, 20:50] = 160
    body = {"raster": {"b64": base64.b64encode(a.tobytes()).decode(), "shape": [4, 128, 128],
                       "layout": "bytes"}, "size_m": 400, "centre": [13.4, 52.5]}
    r = c.post("/vectorise", json=body)
    assert r.status_code == 200, r.text
    fc = r.json()
    kinds = {f["properties"]["layer"] for f in fc["features"]}
    assert {"building", "street_centreline", "block"} <= kinds
    assert fc["georef"]["crs"] == "EPSG:32633"
    bad = {**body, "raster": {**body["raster"], "shape": [3, 128, 128]}}
    assert c.post("/vectorise", json=bad).status_code == 422
