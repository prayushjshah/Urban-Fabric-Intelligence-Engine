"""One scenario through the real pipeline, in process: site -> intent -> options -> judge.

1. **Site** (``pingala_site``): the boundary is read and prepared exactly as a map-picked site
   (repair, UTM), adjacent roads come from the context streets, neighbours from the context
   buildings (as ``localdata`` fills them from the Data Hub); code constraints are the DCPR 2034
   pack for Mumbai (area type from ``jurisdiction.suggest``), else the generic limits entered as
   the designer's own limits. Merge, buildable envelope and default height cap as in the service.
2. **Intent** (``pingala_intent``): the brief reader (rules by default; pluggable, see
   :class:`BriefReader`), precedent ranking over the R&D library, the deterministic builder, hard
   limits and code conflicts. Ids and the reading time are pinned for determinism.
3. **Priors** (optional): a :class:`~pingala_rnd.memory.Prior` shifts the intent's precedent-set
   parameters part of the way (never ones the brief, the user or the code set) and seeds the
   optimiser's first population with genomes of the best past designs.
4. **Options** (``pingala_generator.optimiser``): the seeded NSGA-II on the own kernel.
5. **Judge** (:mod:`pingala_rnd.judge`) every final option, with its asked-vs-delivered report
   (``pingala_intent.gap``) and its re-analysed form vector (``pingala_analysis``).
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

from pingala_schema import validate
from pingala_schema.factories import fid
from shapely.geometry import shape

from pingala_rnd import geometry as geo
from pingala_rnd.areas import Area
from pingala_rnd.briefs import ARCHETYPE_OF
from pingala_rnd.judge import RealismReference, ScenarioJudge, context_ring_metrics, finish
from pingala_rnd.memory import (
    GENE_OF_PATH,
    PARAM_PATHS,
    Prior,
    brief_vector,
    context_vector,
    effective_params,
    param_value,
    prior_genomes,
)

PIPELINE_VERSION = "rnd-pipeline/0.1.0"
READ_AT = "2026-09-21T00:00:00Z"
N_OPTIONS = 8
GENERATIONS = 1
#: how far a confident prior moves the intent's own (precedent-set) parameters
PATCH_STRENGTH = 0.6
USER_ID = fid("user:rnd-author")
PROJECT_ID = fid("project:rnd")


class SiteBuildError(RuntimeError):
    pass


# ------------------------------------------------------------------------------ site


def build_site(
    scenario: Mapping[str, Any], area: Area, *, with_context_streets: bool = True
) -> dict[str, Any]:
    """A constrained UPS ``SiteContext`` for the scenario (deterministic id). Surrounding streets
    go to ``context.streets`` (UPS 1.4.0, RFC-0012) unless ``with_context_streets=False`` (the
    2026-09-21 run predates it)."""
    from pingala_common.errors import PingalaError
    from pingala_site import constraints, jurisdiction
    from pingala_site.context import RoadInput, build_context, widest_road_m
    from pingala_site.pipeline import prepare
    from pingala_site.readers import read_geojson_object

    sid = scenario["id"]
    site_id = fid(f"rnd-site:{sid}")
    geometry = scenario["site"]["geometry"]
    crs = scenario["site"]["crs"]
    raw = read_geojson_object({"type": "Feature", "geometry": geometry, "properties": {}},
                              fmt="map_pick")
    prepared = prepare(raw, crs=crs)
    if prepared.crs != crs:
        raise SiteBuildError(f"site CRS {prepared.crs} differs from the area CRS {crs}")
    boundary = prepared.geometry
    poly = geo.largest(boundary)
    if poly is None:
        raise SiteBuildError("empty site")
    roads = [RoadInput.model_validate(r) for r in geo.site_roads(area, poly)]
    context = None
    while context is None:
        try:
            context = build_context(boundary, prepared.crs, prepared.basis, roads)
        except PingalaError:
            if not roads:
                raise
            roads = roads[:-1]  # a road that doesn't fit is dropped, as the service does
    context["neighbours"] = geo.site_neighbours(area, poly)
    if with_context_streets:
        streets = geo.context_streets(area, poly)
        if streets:
            context["streets"] = streets  # UPS 1.4.0 (RFC-0012): the kernel continues them
    checksum = hashlib.sha256(json.dumps(geometry, sort_keys=True).encode()).hexdigest()
    site: dict[str, Any] = {
        "id": site_id,
        "project_id": PROJECT_ID,
        "source_file": {
            "format": "map_pick",
            "uri": f"memory://rnd/{sid}",
            "checksum": f"sha256:{checksum}",
        },
        "boundary": prepared.boundary,
        "crs": prepared.crs,
        "area_ha": prepared.area_ha,
        "repairs": prepared.repairs,
        "confirmed_by_user": True,
        "context": context,
        "hard_constraints": [],
        "status": "confirmed",
    }
    code = scenario["code"]
    pack = code["pack"]
    explicit: dict[str, Any] = {}
    user_limits: dict[str, Any] = dict(code.get("user_limits") or {})
    if pack == "dcpr":
        lon, lat = prepared.lonlat or (0.0, 0.0)
        suggestion = jurisdiction.suggest(lon, lat)
        if suggestion.area_type:
            explicit["area_type"] = suggestion.area_type
    inputs, _derived = constraints.resolve_inputs(
        explicit=explicit,
        zone=code.get("zone") if pack == "dcpr" else None,
        area_ha=site["area_ha"],
        widest_road_m=widest_road_m(context),
        boundary=site["boundary"],
    )
    evaluation = constraints.run_pack(pack, inputs, site_id)
    merged = constraints.merge(
        [
            *(evaluation.hard_constraints if evaluation else []),
            *(evaluation.design_constraints if evaluation else []),
            *constraints.user_constraints(site_id, user_limits, USER_ID),
        ]
    )
    envelope = constraints.buildable_envelope(shape(site["boundary"]), merged)
    merged = constraints.with_envelope_cap(site_id, merged, envelope)
    from pingala_site import catalogue

    summary = catalogue.require_pack(pack)
    site.update(
        hard_constraints=merged,
        buildable_envelope=envelope,
        code_pack={"id": pack, "version": summary["version"], "inputs": inputs},
        status="constrained",
    )
    if pack == "dcpr" and code.get("zone"):
        site["code_pack"]["zone"] = code["zone"]
    if user_limits:
        site["user_limits"] = user_limits
    validate("SiteContext", site)
    return site


# ------------------------------------------------------------------------------ intent


def scenario_mode(scenario: Mapping[str, Any]) -> str:
    """``comply`` only when the scenario sets it (``scenario["mode"]`` or ``code.mode``), else
    ``explore``, the product default for new projects (RFC-0018)."""
    mode = scenario.get("mode") or (scenario.get("code") or {}).get("mode")
    return "comply" if mode == "comply" else "explore"


class BriefReader(Protocol):
    """Pluggable brief reader (rules by default; a model provider may be added later)."""

    reader_id: str

    def read(self, text: str) -> Any: ...


class RulesReader:
    reader_id = "rules:brief-reader-v1"

    def read(self, text: str) -> Any:
        from pingala_intent.signals import read_brief_rules

        return read_brief_rules(text)


def build_intent(
    scenario: Mapping[str, Any],
    site: Mapping[str, Any],
    store: Any,
    reader: BriefReader | None = None,
) -> dict[str, Any]:
    """The confirmed DesignIntent the product would build for this brief and site."""
    from pingala_intent.app import retrieve
    from pingala_intent.builder import Builder
    from pingala_intent.conflicts import (
        add_brief_conflicts,
        add_code_conflicts,
        apply_limits,
        collect_limits,
    )

    reader = reader or RulesReader()
    sid = scenario["id"]
    text = scenario["brief"]["text"]
    signals = reader.read(text)
    precedents = retrieve(store, text, signals)
    # the data-driven builder as the product calls it (``pingala_intent.app``): the R&D library,
    # the brief text (feel words, stated amounts) and the site (local -> region -> global data);
    # Explore unless the scenario sets Comply (RFC-0018: the product default is Explore)
    intent = Builder(
        precedents, signals, USER_ID, store=store, brief_text=text, site_context=site
    ).build(
        project_id=PROJECT_ID,
        brief_id=fid(f"rnd-brief:{sid}"),
        site_context_id=site["id"],
        model_id=reader.reader_id,
        mode=scenario_mode(scenario),
    )
    intent["id"] = fid(f"rnd-intent:{sid}")
    intent["brief_reading"]["read_at"] = READ_AT
    apply_limits(intent, collect_limits(dict(site), site.get("user_limits"), USER_ID))
    add_brief_conflicts(intent, text)
    add_code_conflicts(intent, dict(site))
    intent["status"] = "confirmed"
    validate("DesignIntent", intent)
    return intent


def patch_intent(intent: dict[str, Any], prior: Prior | None) -> dict[str, float]:
    """Move the intent's own (not user / code / locked) learned parameters towards the prior.

    Mirrors the optimiser's genes: a block-size change scales its companion parameters the same
    way. Returns the changes by pointer. Provenance becomes ``default`` with a note naming the
    design memory (UPS has no ``memory`` provenance source yet)."""
    from pingala_generator.optimiser import GENE_BY_NAME

    if prior is None:
        return {}
    alpha = PATCH_STRENGTH * prior.confidence
    changes: dict[str, float] = {}
    for path in PARAM_PATHS:
        target = prior.params.get(path)
        current = param_value(intent, path)
        if target is None or current is None:
            continue
        _, group, name = path.split("/")
        node = intent[group][name]
        if node.get("locked") or (node.get("provenance") or {}).get("source") in ("user", "code"):
            continue
        gene = GENE_BY_NAME[GENE_OF_PATH[path]]
        if gene.mode == "factor" and current > 0:
            factor = math.exp(alpha * (math.log(max(target, 1e-6)) - math.log(current)))
            moves = [(t, factor**t.power) for t in gene.targets]
            for t, f in moves:
                n = (intent.get(t.group) or {}).get(t.name)
                if not isinstance(n, dict) or not isinstance(n.get("value"), int | float):
                    continue
                if (n.get("provenance") or {}).get("source") in ("user", "code") or n.get("locked"):
                    continue
                value = round(min(t.hi, max(t.lo, float(n["value"]) * f)), t.digits)
                _set(n, value, prior)
                changes[t.path] = value
        else:
            t = gene.targets[0]
            value = round(min(t.hi, max(t.lo, current + alpha * (target - current))), t.digits)
            _set(node, value, prior)
            changes[t.path] = value
    lo, hi = intent["blocks"]["size_min"], intent["blocks"]["size_max"]
    if float(lo["value"]) > float(hi["value"]):
        lo["value"] = hi["value"]
    return changes


def _set(node: dict[str, Any], value: float, prior: Prior) -> None:
    node["value"] = value
    refs = ", ".join(sorted({h.scenario_id for h in prior.sources})[:5])
    node["provenance"] = {
        "source": "default",
        "note": f"R&D design memory prior (confidence {prior.confidence:.2f}; from {refs})",
    }


# ------------------------------------------------------------------------------ scenario run


@dataclass
class ScenarioRun:
    scenario_id: str
    options: list[dict[str, Any]]
    scenario_record: dict[str, Any]
    seconds: dict[str, float] = field(default_factory=dict)


def _form_vector(variant: dict[str, Any], site: dict[str, Any]) -> list[float]:
    from pingala_analysis import AnalysisContext
    from pingala_analysis.form.vector import form_vector

    return list(form_vector(AnalysisContext.from_design_variant(variant, site))["features"])


def versions(reader_id: str) -> dict[str, str]:
    from pingala_analysis.form.vector import FEATURE_INDEX_VERSION
    from pingala_kernel import KERNEL_VERSION
    from pingala_schema import UPS_VERSION

    from pingala_rnd.judge import JUDGE_VERSION
    from pingala_rnd.memory import MEMORY_VERSION

    return {
        "pipeline": PIPELINE_VERSION,
        "kernel": KERNEL_VERSION,
        "schema": UPS_VERSION,
        "intent_reader": reader_id,
        "form_features": FEATURE_INDEX_VERSION,
        "judge": JUDGE_VERSION,
        "memory": MEMORY_VERSION,
    }


def run_scenario(
    scenario: Mapping[str, Any],
    area: Area,
    store: Any,
    reference: RealismReference,
    *,
    prior: Prior | None = None,
    model: Any = None,
    reader: BriefReader | None = None,
    n_options: int = N_OPTIONS,
    keep_variants: bool = False,
) -> tuple[ScenarioRun, dict[str, dict[str, Any]]]:
    """Run the pipeline and judge; returns the run and (optionally) the final variants.

    ``prior`` is used as given; otherwise ``model`` (a :class:`~pingala_rnd.memory.DesignMemory`)
    predicts one from the brief reading and the site."""
    from pingala_generator.optimiser import Optimiser
    from pingala_intent.gap import brief_gap

    t0 = time.perf_counter()
    reader = reader or RulesReader()
    site = build_site(scenario, area)
    t1 = time.perf_counter()
    intent = build_intent(scenario, site, store, reader)
    as_briefed = copy.deepcopy(intent)
    if prior is None and model is not None:  # the reinforcement model (a DesignMemory)
        prior = model.predict(
            brief_vector(intent["brief_reading"]["signals"]), context_vector(site)
        )
    patch = patch_intent(intent, prior)
    genomes = prior_genomes(intent, prior, limit=3) if prior is not None else []
    t2 = time.perf_counter()
    optimiser = Optimiser(intent, site, n_options, int(scenario["seed"]), generations=GENERATIONS)
    if genomes:
        optimiser.priors = genomes
    ranked, variants = optimiser.run()
    t3 = time.perf_counter()

    poly = geo.largest(shape(site["boundary"]))
    ring, ring_cov = geo.ring_of(poly, area.tile)
    judge = ScenarioJudge(
        asks=scenario["brief"]["asks"],
        typology=scenario["brief"]["typology"],
        archetype=ARCHETYPE_OF[scenario["brief"]["typology"]],
        city=scenario["city"],
        site_ha=float(site["area_ha"]),
        ring=ring,
        ring_metrics=context_ring_metrics(geo.area_massing(area, ring), ring),
        stubs=geo.street_stubs(area, poly),
        reference=reference,
    )
    signals = intent["brief_reading"]["signals"]
    bvec = brief_vector(signals).tolist()
    cvec = context_vector(site).tolist()
    stamp = versions(reader.reader_id)
    results: list[dict[str, Any]] = []
    forms: list[list[float]] = []
    finals: dict[str, dict[str, Any]] = {}
    prior_set = {json.dumps(g, sort_keys=True) for g in genomes}
    for rank, cand in enumerate(ranked):
        variant = variants[cand.variant_id or ""]
        form = _form_vector(variant, site)
        gap = brief_gap(intent, variant, site)
        result = judge.judge(variant, form, gap, site, intent=as_briefed)
        option = variant.get("option") or {}
        params = effective_params(intent, option.get("params") or {})
        results.append(
            {
                "rank": rank,
                "variant_id": variant["id"],
                "label": option.get("label"),
                "origin": option.get("origin"),
                "prior_seeded": json.dumps(cand.genome, sort_keys=True) in prior_set,
                "seed": variant["seed"],
                "front": option.get("front"),
                "genome": cand.genome,
                "params": params,
                "scores": variant["scores"],
                "gap_headline": gap.get("headline"),
                "gap_limited": gap.get("limited", 0),
                "judge": result,
                "facts": option_facts(variant),
                "form_vec": form,
                "content_hash": variant["content_hash"],
            }
        )
        forms.append(form)
        finals[variant["id"]] = variant
    finish([r["judge"] for r in results], forms)
    t4 = time.perf_counter()
    record = {
        "scenario_id": scenario["id"],
        "site_id": site["id"],
        "intent_id": intent["id"],
        "area_ha": site["area_ha"],
        "code_pack": site["code_pack"]["id"],
        "hard_constraints": [
            {"kind": c["kind"], "value": c["value"], "source": c["provenance"]["source"]}
            for c in site["hard_constraints"]
            if not c.get("depends_on_design")
        ],
        "ring_coverage": round(ring_cov, 3),
        "ring_metrics": {k: round(v, 4) for k, v in judge.ring_metrics.items()},
        "stubs": len(judge.stubs),
        "roads": len(site["context"]["adjacent_roads"]),
        "neighbours": len(site["context"]["neighbours"]),
        "signals": signals,
        "precedents": [
            {"sample_id": p["sample_id"], "name": p["name"], "weight": p["weight"]}
            for p in intent["precedents"]
        ],
        "conflicts": [c["kind"] for c in intent["conflicts"]],
        "as_briefed": effective_params(as_briefed, {}),
        "mode": as_briefed.get("mode"),
        "fsi_target": intent_fsi_target(as_briefed),
        "provenance": provenance_counts(as_briefed),
        "patched": patch,
        "prior": None
        if prior is None
        else {
            "confidence": prior.confidence,
            "params": prior.params,
            "sources": sorted({h.scenario_id for h in prior.sources}),
            "genomes": genomes,
        },
        "brief_vec": bvec,
        "context_vec": cvec,
        "versions": stamp,
    }
    run = ScenarioRun(
        scenario["id"],
        results,
        record,
        {
            "site": round(t1 - t0, 3),
            "intent": round(t2 - t1, 3),
            "options": round(t3 - t2, 3),
            "judge": round(t4 - t3, 3),
            "total": round(t4 - t0, 3),
        },
    )
    return run, (finals if keep_variants else {})


def intent_fsi_target(intent: Mapping[str, Any]) -> dict[str, Any] | None:
    """The intent's FSI target, its provenance source and density-hierarchy tier (RFC-0018)."""
    massing = intent.get("massing") or {}
    node = massing.get("fsi_target")
    if not isinstance(node, dict):
        return None
    basis = massing.get("fsi_basis") or {}
    return {
        "value": node.get("value"),
        "source": (node.get("provenance") or {}).get("source"),
        "tier": basis.get("tier"),
    }


def provenance_counts(intent: Mapping[str, Any]) -> dict[str, int]:
    """How many intent parameters carry each provenance source (``data``, ``brief``, ...)."""
    counts: dict[str, int] = {}

    def visit(node: Any) -> None:
        if isinstance(node, dict):
            prov = node.get("provenance")
            if "value" in node and isinstance(prov, dict) and prov.get("source"):
                src = str(prov["source"])
                counts[src] = counts.get(src, 0) + 1
                return
            for child in node.values():
                visit(child)
        elif isinstance(node, list):
            for child in node:
                visit(child)

    for key, group in intent.items():
        if key not in ("brief_reading", "conflicts", "precedents", "version_stamp"):
            visit(group)
    return counts


def option_facts(variant: Mapping[str, Any]) -> dict[str, Any]:
    """Measured facts for the before/after report: FSI reached, the volume goal and shortfall,
    spacing violations (kernel check of the design as built), plots at a height cap."""
    metrics = variant.get("metrics") or {}
    bm = metrics.get("block_metrics") or {}
    volume = bm.get("volume") or {}
    designed = (variant.get("previews") or {}).get("as_designed") or {}
    return {
        "mode": variant.get("mode"),
        "fsi": metrics.get("fsi_achieved"),
        "goal_m2": volume.get("goal_m2"),
        "built_m2": volume.get("built_m2"),
        "shortfall_m2": volume.get("shortfall_m2"),
        "lost_to_spacing_m2": volume.get("lost_to_spacing_m2"),
        "plots_at_cap": volume.get("plots_at_cap"),
        "spacing_violations": designed.get("spacing_violations"),
        "typology": bm.get("typology"),
    }


def summarise(options: Sequence[Mapping[str, Any]]) -> dict[str, float]:
    """Scenario-level scores: best, top-ranked (the generator's first) and mean gated totals."""
    if not options:
        return {"best": 0.0, "top": 0.0, "mean": 0.0}
    totals = [float(o["judge"]["gated_total"]) for o in options]
    return {
        "best": max(totals),
        "top": totals[0],
        "mean": sum(totals) / len(totals),
    }


__all__ = [
    "N_OPTIONS",
    "PIPELINE_VERSION",
    "BriefReader",
    "RulesReader",
    "ScenarioRun",
    "SiteBuildError",
    "build_intent",
    "build_site",
    "patch_intent",
    "run_scenario",
    "summarise",
    "versions",
]
