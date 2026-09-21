"""Golden-site regression runner (``pingala golden run``).

For each site in ``benchmarks/golden-sites/GS-*``: obtain a variant from a pluggable provider, run
the shared ``pingala_analysis`` catalogue on it, score the metrics against ``expected.json`` ranges,
write JSON + Markdown reports and compare with the previous report. Exit code 1 on regression.

    uv run python -m benchmarks.runner.golden [--suite DIR] [--out DIR] [--baseline FILE]
        [--sites GS-01,GS-02] [--provider module:callable] [--label latest]
"""

from __future__ import annotations

import argparse
import copy
import importlib
import json
import sys
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pingala_analysis import CATALOGUE_VERSION, AnalysisContext, ids, run
from pingala_schema import factories, validate
from shapely.geometry import MultiPolygon, Polygon, shape

BENCHMARKS_DIR = Path(__file__).resolve().parents[1]
DEFAULT_SUITE = BENCHMARKS_DIR / "golden-sites"
DEFAULT_OUT = BENCHMARKS_DIR / "reports"
SCORE_TOLERANCE = 1e-6


@dataclass(frozen=True)
class GoldenSite:
    id: str
    path: Path
    brief: str
    boundary: dict[str, Any]  # GeoJSON geometry
    site: dict[str, Any]
    expected: dict[str, Any]

    @property
    def geometry(self) -> Polygon | MultiPolygon:
        g = shape(self.boundary)
        if not isinstance(g, Polygon | MultiPolygon):
            raise ValueError(f"{self.id}: boundary must be a Polygon or MultiPolygon")
        return g


VariantProvider = Callable[[GoldenSite], tuple[dict[str, Any], dict[str, Any]]]


def load_site(path: Path) -> GoldenSite:
    fc = json.loads((path / "boundary.geojson").read_text(encoding="utf-8"))
    features = fc["features"] if fc.get("type") == "FeatureCollection" else [fc]
    if len(features) != 1:
        raise ValueError(f"{path.name}: boundary.geojson must contain exactly one feature")
    return GoldenSite(
        id=path.name,
        path=path,
        brief=(path / "brief.md").read_text(encoding="utf-8"),
        boundary=features[0]["geometry"],
        site=json.loads((path / "site.json").read_text(encoding="utf-8")),
        expected=json.loads((path / "expected.json").read_text(encoding="utf-8")),
    )


def discover_sites(suite: Path, only: Iterable[str] | None = None) -> list[GoldenSite]:
    wanted = set(only) if only else None
    sites = [
        load_site(p)
        for p in sorted(suite.iterdir())
        if p.is_dir() and p.name.startswith("GS-") and (wanted is None or p.name in wanted)
    ]
    if wanted is not None and {s.id for s in sites} != wanted:
        raise ValueError(f"unknown sites: {sorted(wanted - {s.id for s in sites})}")
    return sites


# ---------------------------------------------------------------------------------------------
# Providers


def _map_coords(obj: Any, fn: Callable[[float, float], tuple[float, float]]) -> Any:
    if isinstance(obj, list) and len(obj) >= 2 and all(isinstance(v, int | float) for v in obj):
        x, y = fn(float(obj[0]), float(obj[1]))
        return [round(x, 3), round(y, 3), *obj[2:]]
    if isinstance(obj, list):
        return [_map_coords(v, fn) for v in obj]
    return obj


def _transform_geometries(node: Any, fn: Callable[[float, float], tuple[float, float]]) -> Any:
    if isinstance(node, dict):
        if "type" in node and "coordinates" in node:
            return {**node, "coordinates": _map_coords(node["coordinates"], fn)}
        return {k: _transform_geometries(v, fn) for k, v in node.items()}
    if isinstance(node, list):
        return [_transform_geometries(v, fn) for v in node]
    return node


def mock_provider(site: GoldenSite) -> tuple[dict[str, Any], dict[str, Any]]:
    """Schema-factory variant scaled/translated onto the site's bounding box (harness mock only)."""
    variant = factories.design_variant(label=site.id)
    context = factories.site_context(label=site.id)
    x0, y0 = factories.ORIGIN
    minx, miny, maxx, maxy = site.geometry.bounds
    sx, sy = (maxx - minx) / factories.SITE_W, (maxy - miny) / factories.SITE_H

    def fn(x: float, y: float) -> tuple[float, float]:
        return minx + (x - x0) * sx, miny + (y - y0) * sy

    for key in ("network", "blocks", "parcels", "buildings", "open_spaces", "attractors"):
        variant[key] = _transform_geometries(variant[key], fn)
    variant["content_hash"] = factories.content_hash(variant)
    validate("DesignVariant", variant)

    context = copy.deepcopy(context)
    context["boundary"] = site.boundary
    context["crs"] = site.site["crs"]
    context["area_ha"] = round(site.geometry.area / 10_000, 3)
    context["user_limits"] = site.site.get("user_limits", {})
    context["context"]["adjacent_roads"] = []
    context["context"]["access_points"] = []
    context.pop("buildable_envelope", None)
    context["hard_constraints"] = []
    context["status"] = "confirmed"
    validate("SiteContext", context)
    return variant, context


def reference_provider(site: GoldenSite) -> tuple[dict[str, Any], dict[str, Any]]:
    """Expert reference design: ``reference/variant.json`` (+ optional ``site_context.json``)."""
    ref = site.path / "reference"
    variant = json.loads((ref / "variant.json").read_text(encoding="utf-8"))
    validate("DesignVariant", variant)
    _, context = mock_provider(site)
    ctx_file = ref / "site_context.json"
    if ctx_file.exists():
        context = json.loads(ctx_file.read_text(encoding="utf-8"))
        validate("SiteContext", context)
    return variant, context


def load_provider(spec: str) -> VariantProvider:
    builtin: dict[str, VariantProvider] = {"mock": mock_provider, "reference": reference_provider}
    if spec in builtin:
        return builtin[spec]
    module_name, _, attr = spec.partition(":")
    if not attr:
        raise ValueError("provider must be 'mock', 'reference' or 'module:callable'")
    provider: VariantProvider = getattr(importlib.import_module(module_name), attr)
    return provider


# ---------------------------------------------------------------------------------------------
# Scoring


def evaluate_site(site: GoldenSite, provider: VariantProvider) -> dict[str, Any]:
    variant, context = provider(site)
    ctx = AnalysisContext.from_design_variant(variant, context)
    known = set(ids())
    checks: list[dict[str, Any]] = []
    for metric_id, rng in sorted(site.expected["metrics"].items()):
        if metric_id not in known:
            raise ValueError(f"{site.id}: expected.json references unknown analysis {metric_id}")
        mv = run(metric_id, ctx)
        value = float(mv["scalar"])
        lo, hi = float(rng["min"]), float(rng["max"])
        checks.append(
            {
                "analysis_id": metric_id,
                "value": round(value, 6),
                "min": lo,
                "max": hi,
                "hard": bool(rng.get("hard", False)),
                "passed": lo <= value <= hi,
                "estimated": bool(mv["estimated"]),
            }
        )
    passed = sum(c["passed"] for c in checks)
    bm = (variant.get("metrics") or {}).get("block_metrics") or {}
    return {
        "site_id": site.id,
        "variant_id": variant["id"],
        "variant_content_hash": variant["content_hash"],
        "score": round(passed / len(checks), 6) if checks else 1.0,
        "passed": passed,
        "total": len(checks),
        "hard_failures": [c["analysis_id"] for c in checks if c["hard"] and not c["passed"]],
        "checks": checks,
        # RFC-0012 context fit: share of the surrounding streets reaching the site that the design
        # continues (None when the site carries no context streets); reported, not gated
        "street_continuity": bm.get("street_continuity"),
    }


def run_suite(
    sites: Sequence[GoldenSite], provider: VariantProvider, provider_name: str
) -> dict[str, Any]:
    results = [evaluate_site(s, provider) for s in sites]
    return {
        "suite": "golden-sites",
        "generated_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "analysis_catalogue": CATALOGUE_VERSION,
        "provider": provider_name,
        "sites": results,
        "summary": {
            "sites": len(results),
            "mean_score": round(sum(r["score"] for r in results) / len(results), 6)
            if results
            else 0.0,
            "checks_passed": sum(r["passed"] for r in results),
            "checks_total": sum(r["total"] for r in results),
            "hard_failures": sum(len(r["hard_failures"]) for r in results),
        },
    }


def compare(current: Mapping[str, Any], baseline: Mapping[str, Any] | None) -> list[str]:
    """Regressions of ``current`` versus ``baseline`` (empty list when none or no baseline)."""
    if not baseline:
        return []
    regressions: list[str] = []
    now = {r["site_id"]: r for r in current["sites"]}
    for old in baseline["sites"]:
        sid = old["site_id"]
        new = now.get(sid)
        if new is None:
            regressions.append(f"{sid}: missing from current run")
            continue
        if new["score"] < old["score"] - SCORE_TOLERANCE:
            regressions.append(f"{sid}: score dropped {old['score']:.3f} -> {new['score']:.3f}")
        new_checks = {c["analysis_id"]: c for c in new["checks"]}
        for c in old["checks"]:
            nc = new_checks.get(c["analysis_id"])
            if c["passed"] and (nc is None or not nc["passed"]):
                value = "missing" if nc is None else f"{nc['value']:g}"
                regressions.append(
                    f"{sid}: {c['analysis_id']} no longer within "
                    f"[{c['min']:g}, {c['max']:g}] ({value})"
                )
    return regressions


def to_markdown(report: Mapping[str, Any], regressions: Sequence[str]) -> str:
    s = report["summary"]
    lines = [
        "# Golden-site regression report",
        "",
        f"- Generated: {report['generated_at']}",
        f"- Provider: `{report['provider']}` (analysis catalogue {report['analysis_catalogue']})",
        f"- Mean score: **{s['mean_score']:.3f}** across {s['sites']} sites "
        f"({s['checks_passed']}/{s['checks_total']} checks; {s['hard_failures']} hard failures)",
        f"- Regressions vs previous report: **{len(regressions)}**",
        "",
    ]
    if report["provider"] == "mock":
        lines += [
            "> Mock provider: scores exercise the harness only, not design quality.",
            "",
        ]
    if regressions:
        lines += ["## Regressions", "", *[f"- {r}" for r in regressions], ""]
    lines += [
        "## Sites",
        "",
        "| Site | Score | Passed | Hard failures | Street continuity |",
        "|---|---|---|---|---|",
    ]
    for r in report["sites"]:
        hard = ", ".join(f"`{h}`" for h in r["hard_failures"]) or "—"
        sc = r.get("street_continuity")
        cont = "—" if sc is None else f"{sc:.2f}"
        lines.append(
            f"| {r['site_id']} | {r['score']:.3f} | {r['passed']}/{r['total']} | {hard} | {cont} |"
        )
    lines += [
        "",
        "Street continuity (RFC-0012): share of the surrounding streets reaching the site that the "
        "design continues; — when the site has no context streets. See also "
        "`context-continuity-latest.md` (before/after on sites with real surroundings).",
    ]
    for r in report["sites"]:
        lines += [
            "",
            f"### {r['site_id']}",
            "",
            "| Metric | Value | Range | Hard | Result |",
            "|---|---|---|---|---|",
        ]
        for c in r["checks"]:
            est = " (est.)" if c["estimated"] else ""
            result = "pass" if c["passed"] else "FAIL"
            lines.append(
                f"| `{c['analysis_id']}` | {c['value']:.3f}{est} | {c['min']:g} to {c['max']:g} | "
                f"{'yes' if c['hard'] else 'no'} | {result} |"
            )
    return "\n".join(lines) + "\n"


def write_report(
    report: Mapping[str, Any], regressions: Sequence[str], out_dir: Path, label: str
) -> tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / f"golden-{label}.json"
    md_path = out_dir / f"golden-{label}.md"
    payload = {**report, "regressions": list(regressions)}
    json_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    md_path.write_text(to_markdown(report, regressions), encoding="utf-8")
    return json_path, md_path


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the golden-site regression suite.")
    parser.add_argument("--suite", type=Path, default=DEFAULT_SUITE)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument(
        "--label", default="latest", help="report name suffix (golden-<label>.json)"
    )
    parser.add_argument(
        "--baseline",
        type=Path,
        default=None,
        help="previous report (default: the existing golden-<label>.json in --out)",
    )
    parser.add_argument("--sites", default=None, help="comma-separated site ids (default: all)")
    parser.add_argument(
        "--provider", default="mock", help="'mock', 'reference' or 'module:callable'"
    )
    args = parser.parse_args(argv)

    sites = discover_sites(args.suite, args.sites.split(",") if args.sites else None)
    if not sites:
        print(f"No golden sites found in {args.suite}", file=sys.stderr)
        return 2
    baseline_path = args.baseline or (args.out / f"golden-{args.label}.json")
    baseline = (
        json.loads(baseline_path.read_text(encoding="utf-8")) if baseline_path.exists() else None
    )
    if baseline is not None and args.sites:
        wanted = {s.id for s in sites}
        baseline = {**baseline, "sites": [r for r in baseline["sites"] if r["site_id"] in wanted]}

    report = run_suite(sites, load_provider(args.provider), args.provider)
    regressions = compare(report, baseline)
    json_path, md_path = write_report(report, regressions, args.out, args.label)

    s = report["summary"]
    print(
        f"Golden sites: {s['sites']} | mean score {s['mean_score']:.3f} | "
        f"{s['checks_passed']}/{s['checks_total']} checks | hard failures {s['hard_failures']}"
    )
    print(f"Report: {json_path} , {md_path}")
    if baseline is None:
        print("No previous report found; this run becomes the baseline.")
    for r in regressions:
        print(f"REGRESSION {r}", file=sys.stderr)
    return 1 if regressions else 0


if __name__ == "__main__":
    sys.exit(main())
