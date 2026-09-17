"""Static library report: ``data/reports/library.html``.

One self-contained HTML file (no external scripts, fonts or images) that lets the owner see what the
pipeline aggregated: for every analysed tile an inline SVG plan (streets by class at true width,
buildings shaded by height with estimated heights hatched, open space, trees), the headline metrics
with estimates marked, data coverage, and the licence records. OSM attribution is in the footer.
"""

from __future__ import annotations

import html
import json
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from shapely.geometry import shape
from shapely.geometry.base import BaseGeometry

ATTRIBUTION = "© OpenStreetMap contributors, ODbL"

#: Height bands (upper bound, metres) -> sequential blue ramp, light to dark.
HEIGHT_BANDS: tuple[tuple[float, str, str], ...] = (
    (6.0, "#cde2fb", "under 6 m"),
    (12.0, "#9ec5f4", "6-12 m"),
    (20.0, "#5598e7", "12-20 m"),
    (30.0, "#256abf", "20-30 m"),
    (float("inf"), "#104281", "30 m and over"),
)
MAJOR = {"motorway", "trunk", "primary", "secondary"}
LOCAL = {"tertiary", "unclassified", "residential", "road", "service", "living_street", "busway"}
STREET_STYLE = {
    "major": "#a9a7a0",
    "local": "#c6c4bc",
    "pedestrian": "#dcdad2",
    "path": "#a3a198",
}

FORMATS: dict[str, tuple[str, int]] = {
    "form.block.mean_area": ("{:,.0f}", 0),
    "form.street.median_width": ("{:.1f}", 1),
    "form.network.intersection_density": ("{:.0f}", 0),
    "form.fsi": ("{:.2f}", 2),
    "form.network.orientation_entropy": ("{:.2f}", 2),
    "form.height.mean": ("{:.1f}", 1),
    "form.building.coverage": ("{:.0%}", 0),
    "form.open_space.ratio": ("{:.0%}", 0),
}


def _band(height: float) -> int:
    return next(i for i, (hi, _, _) in enumerate(HEIGHT_BANDS) if height < hi)


def _street_group(cls: str, analysis: bool) -> str:
    base = cls.removesuffix("_link")
    if not analysis and base not in ("pedestrian",):
        return "path"
    if base in MAJOR:
        return "major"
    if base in LOCAL:
        return "local"
    return "pedestrian"


class _Plan:
    """Maps local metres to SVG user units (y flipped, origin at the tile's top-left)."""

    def __init__(self, bounds: Sequence[float]) -> None:
        self.minx, self.miny, self.maxx, self.maxy = bounds
        self.w = self.maxx - self.minx
        self.h = self.maxy - self.miny

    def pt(self, x: float, y: float) -> str:
        return f"{x - self.minx:.1f} {self.maxy - y:.1f}"

    def path(self, geom: BaseGeometry) -> str:
        parts: list[str] = []
        stack = [geom]
        while stack:
            g = stack.pop()
            if g.geom_type == "Polygon":
                for ring in [g.exterior, *g.interiors]:
                    coords = list(ring.coords)
                    parts.append("M" + " L".join(self.pt(x, y) for x, y, *_ in coords) + "Z")
            elif g.geom_type == "LineString":
                coords = list(g.coords)
                parts.append("M" + " L".join(self.pt(x, y) for x, y, *_ in coords))
            elif hasattr(g, "geoms"):
                stack.extend(reversed(list(g.geoms)))
        return "".join(parts)


def plan_svg(bundle: Mapping[str, Any], uid: str) -> str:
    tile = shape(bundle["tile"])
    plan = _Plan(tile.bounds)
    e = html.escape
    out: list[str] = [
        f'<svg class="plan" viewBox="0 0 {plan.w:.1f} {plan.h:.1f}" role="img" '
        f'aria-label="Plan of {e(bundle["tile_key"])}: streets, buildings by height, open space">',
        "<defs>",
        f'<clipPath id="clip-{uid}"><path d="{plan.path(tile)}"/></clipPath>',
    ]
    for i, (_, colour, _) in enumerate(HEIGHT_BANDS):
        out.append(
            f'<pattern id="hatch-{uid}-{i}" patternUnits="userSpaceOnUse" width="6" height="6" '
            f'patternTransform="rotate(45)"><rect width="6" height="6" fill="{colour}"/>'
            '<line x1="1" y1="0" x2="1" y2="6" stroke="#ffffff" stroke-opacity=".6" '
            'stroke-width="2"/></pattern>'
        )
    out.append("</defs>")
    out.append(f'<rect width="{plan.w:.1f}" height="{plan.h:.1f}" fill="#fbfaf7"/>')
    out.append(f'<g clip-path="url(#clip-{uid})">')

    open_space = [o for o in bundle["open_space"]]
    if open_space:
        d = "".join(plan.path(shape(o["geometry"])) for o in open_space)
        out.append(f'<path d="{d}" fill="#dcebd3" stroke="none" fill-rule="evenodd"/>')

    groups: dict[str, list[dict[str, Any]]] = {k: [] for k in STREET_STYLE}
    for s in bundle["streets"]:
        groups[_street_group(s["class"], s["analysis"])].append(s)
    for s in groups["path"]:
        out.append(
            f'<path d="{plan.path(shape(s["geometry"]))}" fill="none" '
            f'stroke="{STREET_STYLE["path"]}" stroke-width="0.9" stroke-dasharray="3 2"/>'
        )
    for group in ("pedestrian", "local", "major"):
        for s in groups[group]:
            out.append(
                f'<path d="{plan.path(shape(s["geometry"]))}" fill="none" '
                f'stroke="{STREET_STYLE[group]}" stroke-width="{max(1.0, s["width_m"]):.1f}" '
                'stroke-linecap="round" stroke-linejoin="round">'
                f"<title>{e(s['name'] or s['class'])} · {s['width_m']:.1f} m"
                f"{' (estimated)' if s['width_estimated'] else ''}</title></path>"
            )

    for b in bundle["buildings"]:
        band = _band(float(b["height_m"]))
        fill = f"url(#hatch-{uid}-{band})" if b["height_estimated"] else HEIGHT_BANDS[band][1]
        how = b["height_source"].replace("estimate:", "estimated, ").replace("tag:", "tagged ")
        out.append(
            f'<path d="{plan.path(shape(b["geometry"]))}" fill="{fill}" stroke="#ffffff" '
            f'stroke-width="0.4"><title>{b["height_m"]:.1f} m · {e(how)}</title></path>'
        )

    trees = [t for t in bundle["trees"]]
    for t in trees:
        g = shape(t["geometry"])
        if g.geom_type == "Point":
            out.append(
                f'<circle cx="{g.x - plan.minx:.1f}" cy="{plan.maxy - g.y:.1f}" r="2.2" '
                'fill="#4f8a3c" fill-opacity=".7"/>'
            )
        else:
            out.append(
                f'<path d="{plan.path(g)}" fill="none" stroke="#4f8a3c" stroke-width="2.5" '
                'stroke-dasharray="0.1 5" stroke-linecap="round"/>'
            )
    out.append("</g>")
    out.append(f'<path d="{plan.path(tile)}" fill="none" stroke="#c3c2b7" stroke-width="1.5"/>')
    bar = 100.0
    y = plan.h - 12
    out.append(
        f'<g class="scale"><rect x="10" y="{y - 14:.1f}" width="{bar + 16:.0f}" height="24" '
        'fill="#fbfaf7" fill-opacity=".85"/>'
        f'<line x1="18" y1="{y:.1f}" x2="{18 + bar:.0f}" y2="{y:.1f}" stroke="#0b0b0b" '
        'stroke-width="2"/>'
        f'<text x="18" y="{y - 4:.1f}" font-size="10" fill="#52514e">100 m</text></g>'
    )
    out.append("</svg>")
    return "".join(out)


def _fmt(analysis_id: str, value: float) -> str:
    pattern, _ = FORMATS.get(analysis_id, ("{:.2f}", 2))
    return pattern.format(value)


def _legend() -> str:
    swatches = "".join(
        f'<li><span class="sw" style="background:{c}"></span>{html.escape(label)}</li>'
        for _, c, label in HEIGHT_BANDS
    )
    return (
        '<div class="legend" aria-label="Legend">'
        f'<ul><li class="lh">Building height</li>{swatches}'
        '<li><span class="sw hatch"></span>hatched = height estimated</li></ul>'
        '<ul><li class="lh">Streets (drawn at estimated true width)</li>'
        f'<li><span class="ln" style="background:{STREET_STYLE["major"]}"></span>main roads</li>'
        f'<li><span class="ln" style="background:{STREET_STYLE["local"]}"></span>local streets</li>'
        f'<li><span class="ln" style="background:{STREET_STYLE["pedestrian"]}"></span>'
        "pedestrian streets</li>"
        '<li><span class="ln dash"></span>footways and paths (not used for blocks)</li>'
        '<li><span class="sw" style="background:#dcebd3"></span>open space</li>'
        '<li><span class="dot"></span>trees</li></ul>'
        "</div>"
    )


def _metrics_table(samples: Sequence[Mapping[str, Any]]) -> str:
    ids = [row[0] for row in _headline_order(samples)]
    labels = dict(_headline_order(samples))
    head = "".join(f"<th scope=col>{html.escape(s['name'])}</th>" for s in samples)
    rows = []
    for analysis_id in ids:
        cells = []
        for s in samples:
            m = next(
                (h for h in s["run"]["headline_metrics"] if h["analysis_id"] == analysis_id), None
            )
            if m is None:
                cells.append("<td>-</td>")
                continue
            mark = (
                '<span class="est" title="uses estimated inputs">≈</span>' if m["estimated"] else ""
            )
            cells.append(f"<td>{mark}{_fmt(analysis_id, m['value'])}</td>")
        label, unit = labels[analysis_id]
        unit_html = (
            f' <span class="unit">{html.escape(unit)}</span>' if unit and unit != "share" else ""
        )
        rows.append(f"<tr><th scope=row>{html.escape(label)}{unit_html}</th>{''.join(cells)}</tr>")
    return (
        '<div class="tablewrap"><table class="metrics"><thead><tr><th scope=col>Measure</th>'
        f"{head}</tr></thead><tbody>{''.join(rows)}</tbody></table></div>"
    )


def _headline_order(samples: Sequence[Mapping[str, Any]]) -> list[tuple[str, tuple[str, str]]]:
    seen: dict[str, tuple[str, str]] = {}
    for s in samples:
        for h in s["run"]["headline_metrics"]:
            seen.setdefault(h["analysis_id"], (h["label"], h["unit"]))
    return list(seen.items())


def _tile_section(s: Mapping[str, Any], uid: str) -> str:
    e = html.escape
    run, sample, bundle = s["run"], s["sample"], s["layers"]
    counts, cov = run["counts"], run["coverage"]
    lon0, lat0, lon1, lat1 = run["bbox_wgs84"]
    heights = cov["height_sources"]
    tagged = sum(v for k, v in heights.items() if k.startswith("tag:"))
    estimated = cov["buildings"] - tagged
    facts = [
        (
            "Streets used for measuring",
            f"{counts['streets_analysis']} ({counts['streets_all']} incl. paths)",
        ),
        ("Buildings", f"{counts['buildings']:,}"),
        (
            "Heights tagged / estimated",
            f"{tagged:,} / {estimated:,} ({cov['height_pct']:.0%} tagged)",
        ),
        (
            "Street width from tags or geometry",
            f"{cov['width_measured_length_pct']:.0%} of length measured",
        ),
        ("Blocks", f"{counts['blocks_interior']} whole, {counts['blocks']} incl. tile edges"),
        ("Trees · places of interest", f"{counts['trees']} · {counts['pois']}"),
        ("Area", f"{sample['area_ha']:.1f} ha · {e(sample['local_crs'])}"),
        (
            "Processing time",
            f"{run['timings_s']['total']:.1f} s ({run['requests_made']} download(s), "
            f"{run['cache_hits']} from cache)",
        ),
    ]
    facts_html = "".join(f"<div><dt>{e(k)}</dt><dd>{v}</dd></div>" for k, v in facts)
    datasets = "".join(
        f"<tr><td>{e(d['kind'])}</td><td>{e(d['licence'])}</td><td>{e(d['access_mode'])}</td>"
        f"<td>{e(d['acquired_at'])}</td><td><code>{e(d['checksum'][7:19])}…</code></td></tr>"
        for d in sample["datasets"]
    )
    notes = [
        f"Blocks measured on: {e(run['basis']['blocks_basis'])}.",
        "Street-level feel for this sample is still a placeholder (synthetic from curated tags) "
        "until street imagery is analysed.",
    ]
    return f"""
<section class="tile" id="{e(run["key"])}">
  <header>
    <h2>{e(sample["name"])}</h2>
    <p class="sub">{e(sample["city"])}, {e(sample["country"])} · {lat0:.4f}-{lat1:.4f} N,
    {lon0:.4f}-{lon1:.4f} E · OSM data as of {e(run["source_version"].split("osm_base=")[-1])}</p>
  </header>
  <div class="grid">
    <figure>{plan_svg(bundle, uid)}</figure>
    <div>
      <dl class="facts">{facts_html}</dl>
      <details><summary>How this was measured</summary>
        <ul class="notes">{"".join(f"<li>{n}</li>" for n in notes)}</ul>
      </details>
      <details><summary>Licence records ({len(sample["datasets"])})</summary>
        <div class="tablewrap"><table class="small"><thead><tr><th>Layer</th><th>Licence</th>
        <th>Access</th><th>Acquired</th><th>Checksum</th></tr></thead>
        <tbody>{datasets}</tbody></table></div>
      </details>
    </div>
  </div>
</section>"""


CSS = """
:root{--bg:#f9f9f7;--card:#fcfcfb;--ink:#0b0b0b;--ink2:#52514e;--muted:#898781;--line:#e1e0d9;
--accent:#2a78d6}
@media (prefers-color-scheme: dark){:root:not([data-theme="light"]){--bg:#0d0d0d;--card:#1a1a19;
--ink:#ffffff;--ink2:#c3c2b7;--muted:#898781;--line:#2c2c2a;--accent:#3987e5}}
:root[data-theme="dark"]{--bg:#0d0d0d;--card:#1a1a19;--ink:#ffffff;--ink2:#c3c2b7;--muted:#898781;
--line:#2c2c2a;--accent:#3987e5}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);
font:15px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif;padding-inline:16px}
main{max-width:1120px;margin:0 auto;padding-block:32px 48px}
h1{font-size:26px;font-weight:600;margin:0 0 4px}
h2{font-size:19px;font-weight:600;margin:0}
.lead{color:var(--ink2);margin:0 0 24px;max-width:70ch}
.sub{color:var(--muted);margin:2px 0 0;font-size:13px}
.card,.tile{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:20px;
margin:0 0 20px}
.tablewrap{overflow-x:auto}
table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}
th,td{text-align:right;padding:8px 10px;border-bottom:1px solid var(--line);white-space:nowrap}
th:first-child,td:first-child{text-align:left}
thead th{color:var(--ink2);font-weight:500;font-size:13px}
tbody th{font-weight:500}
.unit{color:var(--muted);font-weight:400;font-size:12px}
.est{color:var(--muted);margin-right:3px}
table.small{font-size:13px}
table.small th,table.small td{text-align:left}
.grid{display:grid;grid-template-columns:minmax(0,1.25fr) minmax(0,1fr);gap:24px;margin-top:16px}
@media (max-width:820px){.grid{grid-template-columns:1fr}}
figure{margin:0}
.plan{width:100%;height:auto;display:block;border-radius:8px;border:1px solid var(--line)}
.facts{display:grid;grid-template-columns:1fr;gap:0;margin:0}
.facts div{display:flex;justify-content:space-between;gap:16px;padding:7px 0;
border-bottom:1px solid var(--line)}
.facts dt{color:var(--ink2)}
.facts dd{margin:0;text-align:right;font-variant-numeric:tabular-nums}
details{margin-top:14px}
summary{cursor:pointer;color:var(--ink2)}
.notes{color:var(--ink2);padding-left:18px;margin:8px 0}
.legend{display:flex;flex-wrap:wrap;gap:8px 40px;font-size:13px;color:var(--ink2)}
.legend ul{list-style:none;padding:0;margin:0;display:flex;flex-wrap:wrap;gap:6px 14px}
.legend .lh{width:100%;color:var(--ink);font-weight:500}
.sw{display:inline-block;width:14px;height:14px;border-radius:3px;margin-right:6px;
vertical-align:-2px;border:1px solid rgba(0,0,0,.08)}
.sw.hatch{background:repeating-linear-gradient(45deg,#5598e7 0 3px,#bcd6f5 3px 5px)}
.ln{display:inline-block;width:22px;height:5px;border-radius:3px;margin-right:6px;vertical-align:2px}
.ln.dash{height:0;border-top:2px dashed #a3a198;border-radius:0}
.dot{display:inline-block;width:8px;height:8px;border-radius:50%;background:#4f8a3c;margin-right:6px}
footer{color:var(--muted);font-size:13px;margin-top:28px;line-height:1.6}
code{font-size:12px}
"""


def load_library_samples(library_dir: Path) -> list[dict[str, Any]]:
    index_path = library_dir / "index.json"
    if not index_path.is_file():
        return []
    index = json.loads(index_path.read_text(encoding="utf-8"))
    out = []
    for key, meta in sorted(index.get("samples", {}).items()):
        d = library_dir / meta["dir"]
        try:
            out.append(
                {
                    "key": key,
                    "name": meta["name"],
                    "sample": json.loads((d / "sample.json").read_text(encoding="utf-8")),
                    "layers": json.loads((d / "layers.json").read_text(encoding="utf-8")),
                    "run": json.loads((d / "run.json").read_text(encoding="utf-8")),
                }
            )
        except FileNotFoundError:
            continue
    return out


def render_report(samples: Sequence[Mapping[str, Any]], generated_at: str | None = None) -> str:
    e = html.escape
    when = generated_at or datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
    if not samples:
        body = (
            '<section class="card"><p>No analysed tiles yet. Run '
            '<code>pingala ingest --name "Pune — Kasba Peth" --bbox …</code> first.</p></section>'
        )
    else:
        body = (
            '<section class="card"><h2>Headline measures</h2>'
            '<p class="sub">≈ marks values that rely on estimated inputs '
            "(modelled street widths or building heights).</p>"
            f"{_metrics_table(samples)}</section>"
            f'<section class="card">{_legend()}</section>'
            + "".join(_tile_section(s, f"t{i}") for i, s in enumerate(samples))
        )
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Pingala library</title>
<style>{CSS}</style></head>
<body><main>
<h1>City library</h1>
<p class="lead">{len(samples)} tile{"s" if len(samples) != 1 else ""} downloaded from
OpenStreetMap, turned into streets, blocks and buildings, and measured. Generated {e(when)}.</p>
{body}
<footer>Map data {e(ATTRIBUTION)} (openstreetmap.org/copyright). Building heights and street
widths are partly estimated where OpenStreetMap has no tags; estimates are hatched or marked ≈.
Street-level feel scores are placeholders until street imagery is analysed.</footer>
</main></body></html>
"""


def write_report(library_dir: Path, out_path: Path) -> Path:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(render_report(load_library_samples(library_dir)), encoding="utf-8")
    return out_path
