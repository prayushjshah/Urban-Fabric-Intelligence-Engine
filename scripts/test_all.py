"""Run every Python test suite, one package per process, and print a summary.

Why separate processes: on Windows, loading rasterio's bundled GDAL/GEOS DLLs and Shapely's GEOS
in the same interpreter can crash the process with a native access violation. Each package gets
a fresh interpreter, so one package's native libraries never meet another's.

Usage:
  uv run python scripts/test_all.py            # all packages
  uv run python scripts/test_all.py libs/kernel services/site   # a subset
Exit code is non-zero if any package fails or crashes.
"""

from __future__ import annotations

import re
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
PACKAGES = [
    "packages/schema",
    "libs/kernel",
    "libs/codepacks",
    "libs/analysis",
    "libs/common",
    "libs/methods",
    "libs/typology",
    "libs/surrogate",
    "services/datahub",
    "services/rnd",
    "services/site",
    "services/intent",
    "services/generator",
    "services/gateway",
    "services/ingest",
    "services/knowledge",
    "services/fabric",
    "services/perception",
    "benchmarks",
]
SUMMARY = re.compile(r"=+ (.+ in [\d.]+s.*?) =+\s*$")


def run(package: str) -> tuple[bool, str, float]:
    start = time.perf_counter()
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", package, "-q", "-p", "no:cacheprovider"],
        cwd=REPO,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    elapsed = time.perf_counter() - start
    lines = [ln for ln in proc.stdout.splitlines() if ln.strip()]
    match = next((SUMMARY.search(ln) for ln in reversed(lines) if SUMMARY.search(ln)), None)
    summary = match.group(1) if match else (lines[-1] if lines else "no output")
    ok = proc.returncode in (0, 5)  # 5 = no tests collected
    if proc.returncode not in (0, 1, 2, 5):
        summary = f"CRASHED (exit {proc.returncode}): {summary}"
    return ok, summary, elapsed


def main(argv: list[str]) -> int:
    packages = argv or PACKAGES
    failures = 0
    for package in packages:
        ok, summary, elapsed = run(package)
        failures += not ok
        print(f"{'ok  ' if ok else 'FAIL'} {package:<22} {summary}  [{elapsed:.1f}s]", flush=True)
    print(f"\n{len(packages) - failures}/{len(packages)} packages passed")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
