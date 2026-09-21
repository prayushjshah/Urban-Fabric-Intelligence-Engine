"""Pingala 1 own geometry kernel (M7). Pure and deterministic: no I/O, no clock."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from pingala_schema import validate
from pingala_schema.factories import content_hash, fid

from pingala_kernel import evaluate, rules
from pingala_kernel.core import (
    KERNEL_VERSION,
    Ctx,
    KernelOptions,
    binding_site,
    design_mode,
    make_ctx,
)
from pingala_kernel.stages import (
    s1_network,
    s2_attractors,
    s3_parcels,
    s4_massing,
    s5_street_edge,
    s6_facade,
    s7_open_space,
    s8_parking,
)

STAGES: list[tuple[int, str, Callable[[Ctx], None]]] = [
    (1, "Laying out streets", s1_network.run),
    (2, "Placing squares and landmarks", s2_attractors.run),
    (3, "Dividing blocks into plots", s3_parcels.run),
    (4, "Shaping buildings", s4_massing.run),
    (5, "Setting street edges", s5_street_edge.run),
    (6, "Detailing facades", s6_facade.run),
    (7, "Adding open space and paths", s7_open_space.run),
    (8, "Allocating parking", s8_parking.run),
]


def generate(
    intent: dict[str, Any],
    site: dict[str, Any],
    seed: int,
    on_stage: Callable[[int, str], None] | None = None,
    options: KernelOptions | None = None,
) -> dict[str, Any]:
    """Generate one schema-valid DesignVariant from a confirmed intent and a constrained site.

    The code-aware typologies follow the intent's massing switches ``plot_amalgamation`` and
    ``podium`` (``auto | off``, absent = ``auto``; RFC-0007). ``options`` overrides them (tests and
    benchmarks); the options used are recorded in ``version_stamp.kernel_options``. Same inputs,
    seed and kernel version give byte-identical output.
    """
    # RFC-0018: in Explore mode the statutory code is not binding; the design is made on the
    # site without it and then measured against it (``constraint_report.baseline``)
    mode = design_mode(intent)
    ctx = make_ctx(intent, binding_site(site) if mode == "explore" else site, seed, options)
    for number, label, run in STAGES:
        if on_stage is not None:
            on_stage(number, label)
        run(ctx)

    m = evaluate.metrics(ctx)
    stamp: dict[str, Any] = {
        **intent.get("version_stamp", {"schema": "1.0.0"}),
        "kernel": KERNEL_VERSION,
        "kernel_options": ctx.options.to_json(),
    }
    stamp.pop("data_versions", None)
    pinned = rules.data_versions(site)  # the local data this design was made with (FR-024)
    if pinned:
        stamp["data_versions"] = pinned
    variant: dict[str, Any] = {
        "id": fid(f"variant:{intent['id']}:{site['id']}:{seed}"),
        "intent_id": intent["id"],
        "site_context_id": site["id"],
        "seed": seed,
        "version_stamp": stamp,
        "status": "ready",
        "stage": 8,
        "network": {"edges": [e.to_json() for e in ctx.state["edges"]]},
        "blocks": [b.to_json() for b in ctx.state["blocks"]],
        "parcels": [p.to_json() for p in ctx.state["parcels"]],
        "buildings": [b.to_json() for b in ctx.state["buildings"]],
        "open_spaces": [s.to_json() for s in ctx.state["open_spaces"]],
        "attractors": [a.to_json() for a in ctx.state["attractors"]],
        "parking": ctx.state["parking"],
        "rules": rules.build(ctx),
        "scores": evaluate.scores(ctx, m),
        "metrics": m,
        "constraint_report": evaluate.constraint_report(ctx, m),
    }
    if "mode" in intent:  # recorded on the variant (UPS 1.9.0); absent = Comply
        variant["mode"] = mode
    if mode == "explore":
        baseline = evaluate.baseline_report(ctx, m, site)
        if baseline is not None:
            variant["constraint_report"]["baseline"] = baseline
    if ctx.state.get("previews"):  # RFC-0019: the same built-up area, three massings
        variant["previews"] = ctx.state["previews"]
    variant["content_hash"] = content_hash(variant)
    validate("DesignVariant", variant)
    return variant


__all__ = ["KERNEL_VERSION", "STAGES", "KernelOptions", "generate"]
