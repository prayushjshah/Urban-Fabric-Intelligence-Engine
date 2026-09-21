"""DCPR yield benchmark: achieved vs permissible FSI on the Mumbai demo, before and after.

Runs the own kernel on the Mumbai demo site and intent (``libs/kernel/tests/fixtures``, DCPR 2034
pack, suburbs, residential zone, 18 m access road) for a fixed list of seeds, once per kernel option
set, and reports achieved FSI, permissible FSI, DCPR compliance pass rate and generation time.

    uv run python -m benchmarks.runner.dcpr_yield [--seeds 1,2,3] [--repeats 3]
        [--lengths 30,45,60,0] [--json benchmarks/reports/dcpr-yield-latest.json]

"Before" is the kernel with ``amalgamate`` and ``podium`` off, which reproduces kernel 0.1.0
output byte for byte apart from the version stamp. ``--lengths`` also sweeps the longest building
allowed on an amalgamated plot (``MAX_AMALGAMATED_BUILDING_LENGTH_M``; 0 = no limit).
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from pingala_kernel import KERNEL_VERSION, KernelOptions, generate
from pingala_kernel.stages import s4_massing

REPO = Path(__file__).resolve().parents[2]
FIXTURES = REPO / "libs" / "kernel" / "tests" / "fixtures"
DEFAULT_SEEDS = (1, 2, 3, 5, 7, 11, 42, 99, 2024, 122801817285787)
CONFIGS: dict[str, KernelOptions] = {
    "before (options off)": KernelOptions(amalgamate=False, podium=False, typology=False),
    "amalgamation": KernelOptions(amalgamate=True, podium=False, typology=False),
    "amalgamation + podium": KernelOptions(typology=False),
    "+ block typologies (default, RFC-0013)": KernelOptions(),
}


@dataclass(frozen=True)
class Row:
    config: str
    max_building_length_m: float | None
    seeds: int
    fsi_mean: float
    fsi_min: float
    fsi_max: float
    permissible_fsi: float
    share_of_permissible: float
    pass_rate: float
    time_median_s: float
    buildings_mean: float
    mean_height_m: float
    podiums: int


def load_demo() -> tuple[dict[str, Any], dict[str, Any]]:
    site = json.loads((FIXTURES / "mumbai_demo_site.json").read_text(encoding="utf-8"))
    intent = json.loads((FIXTURES / "mumbai_demo_intent.json").read_text(encoding="utf-8"))
    return site, intent


def permissible_fsi(site: dict[str, Any]) -> float:
    return min(
        (float(h["value"]) for h in site["hard_constraints"] if h["kind"] == "fsi_max"),
        default=float("inf"),
    )


@contextmanager
def max_length(value: float | None) -> Iterator[None]:
    old = s4_massing.MAX_AMALGAMATED_BUILDING_LENGTH_M
    if value is not None:
        s4_massing.MAX_AMALGAMATED_BUILDING_LENGTH_M = value if value > 0 else 1e9
    try:
        yield
    finally:
        s4_massing.MAX_AMALGAMATED_BUILDING_LENGTH_M = old


def measure(
    config: str,
    options: KernelOptions,
    seeds: Sequence[int],
    repeats: int = 1,
    length: float | None = None,
) -> Row:
    site, intent = load_demo()
    with max_length(length):
        generate(intent, site, seed=0, options=options)  # warm caches
        fsis, passed, times, counts, heights, podiums = [], 0, [], [], [], 0
        for seed in seeds:
            runs = []
            for _ in range(max(1, repeats)):
                start = time.perf_counter()
                variant = generate(intent, site, seed=seed, options=options)
                runs.append(time.perf_counter() - start)
            times.append(statistics.median(runs))
            fsis.append(variant["metrics"]["fsi_achieved"])
            passed += bool(variant["constraint_report"]["passed"])
            towers = [b for b in variant["buildings"] if b["use"] != "parking"]
            podiums += len(variant["buildings"]) - len(towers)
            counts.append(len(towers))
            heights.append(statistics.fmean(b["height_m"] for b in towers))
    permissible = permissible_fsi(site)
    return Row(
        config=config,
        max_building_length_m=(
            s4_massing.MAX_AMALGAMATED_BUILDING_LENGTH_M if length is None else length
        )
        if options.amalgamate
        else None,
        seeds=len(seeds),
        fsi_mean=round(statistics.fmean(fsis), 3),
        fsi_min=min(fsis),
        fsi_max=max(fsis),
        permissible_fsi=permissible,
        share_of_permissible=round(statistics.fmean(fsis) / permissible, 3),
        pass_rate=round(passed / len(seeds), 3),
        time_median_s=round(statistics.median(times), 3),
        buildings_mean=round(statistics.fmean(counts), 1),
        mean_height_m=round(statistics.fmean(heights), 1),
        podiums=podiums,
    )


def markdown(rows: Sequence[Row]) -> str:
    head = (
        "| Kernel options | Longest building on amalgamated plot | Achieved FSI mean (min-max) "
        "| Permissible FSI | Share of permissible | DCPR pass rate | Generation time (median) "
        "| Buildings | Mean height |\n|---|---|---|---|---|---|---|---|---|\n"
    )
    body = ""
    for r in rows:
        length = (
            "-"
            if r.max_building_length_m is None
            else ("no limit" if r.max_building_length_m <= 0 else f"{r.max_building_length_m:g} m")
        )
        body += (
            f"| {r.config} | {length} | {r.fsi_mean:.2f} ({r.fsi_min:.2f}-{r.fsi_max:.2f}) "
            f"| {r.permissible_fsi:g} | {r.share_of_permissible:.0%} | {r.pass_rate:.0%} "
            f"| {r.time_median_s:.2f} s | {r.buildings_mean:g} | {r.mean_height_m:g} m |\n"
        )
    return head + body


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="DCPR yield on the Mumbai demo, before and after.")
    parser.add_argument("--seeds", default=",".join(map(str, DEFAULT_SEEDS)))
    parser.add_argument("--repeats", type=int, default=3, help="timing repeats per seed")
    parser.add_argument(
        "--lengths", default="", help="also sweep the longest amalgamated building (m; 0 = none)"
    )
    parser.add_argument("--json", type=Path, default=None, help="write the rows as JSON here")
    args = parser.parse_args(argv)
    seeds = [int(s) for s in args.seeds.split(",") if s.strip()]
    rows = [measure(name, opts, seeds, args.repeats) for name, opts in CONFIGS.items()]
    for value in [float(v) for v in args.lengths.split(",") if v.strip()]:
        rows.append(measure("amalgamation + podium", KernelOptions(), seeds, args.repeats, value))
    print(f"Kernel {KERNEL_VERSION}, Mumbai demo, {len(seeds)} seeds\n")
    print(markdown(rows))
    if args.json is not None:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        payload = {"kernel": KERNEL_VERSION, "seeds": seeds, "rows": [asdict(r) for r in rows]}
        args.json.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
