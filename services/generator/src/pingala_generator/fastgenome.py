"""The optimiser's genome -> parameter map, without building an intent.

:func:`pingala_generator.optimiser.apply_genome` deep-copies the whole intent for every
candidate. That is right when the candidate is about to be built — the copy is what the kernel
reads — but a surrogate screen looks at a hundred thousand candidates and never builds most of
them, and a hundred thousand deep copies of a UPS intent cost minutes.

:func:`param_values` computes the same numbers arithmetically from a small table read once per
study. It is a duplicate of a rule, which is normally a mistake, so it is kept honest by a test
that asserts the two agree on random genomes (``tests/test_fastgenome.py``). If they ever
disagree, :func:`param_values` is the one that is wrong.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from pingala_generator.optimiser import CENTRE, GENE_BY_NAME, Gene, _movable, _param


@dataclass(frozen=True)
class Plan:
    """What the fast path needs about one intent: which genes move what, within what bounds."""

    genes: tuple[str, ...]
    #: (gene, target index, group, name, base value, lo, hi, digits, power)
    moves: tuple[tuple[str, int, str, str, float, float, float, int, float], ...]
    base: dict[str, float]

    def pointers(self) -> tuple[str, ...]:
        return tuple(sorted({f"/{group}/{name}" for _, _, group, name, *_ in self.moves}))


def build_plan(intent: Mapping[str, Any], genes: Sequence[Gene] | None = None) -> Plan:
    """Read the intent once: the base value and effective bounds of every parameter a gene moves."""
    from pingala_generator.optimiser import active_genes

    chosen = list(genes) if genes is not None else active_genes(dict(intent))
    moves: list[tuple[str, int, str, str, float, float, float, int, float]] = []
    base: dict[str, float] = {}
    for gene in chosen:
        for index, target in enumerate(gene.targets):
            node = _param(dict(intent), target.group, target.name)
            if not _movable(node) or node is None:
                continue
            current = float(node["value"])
            lo, hi = target.lo, target.hi
            if index == 0 and gene.bounds is not None:
                for which, bound_name in enumerate(gene.bounds):
                    bound = _param(dict(intent), target.group, bound_name)
                    if bound is None or not isinstance(bound.get("value"), int | float):
                        continue
                    if which == 0:
                        lo = max(lo, float(bound["value"]))
                    else:
                        hi = min(hi, float(bound["value"]))
            moves.append(
                (gene.name, index, target.group, target.name, current, lo, hi,
                 target.digits, target.power)
            )
            base[f"/{target.group}/{target.name}"] = current
    return Plan(tuple(g.name for g in chosen), tuple(moves), base)


def param_values(plan: Plan, genome: Mapping[str, float]) -> dict[str, float]:
    """The parameter values one genome produces, as ``{"/group/name": value}`` (all of them).

    Unlike ``apply_genome``'s ``changed`` dict this returns every parameter a gene touches, changed
    or not, because a feature row needs the value, not the delta.
    """
    out = dict(plan.base)
    for gene_name, index, group, name, current, lo, hi, digits, power in plan.moves:
        u = genome.get(gene_name, CENTRE)
        gene = GENE_BY_NAME.get(gene_name)
        if gene is None or u == CENTRE:
            continue
        amount = gene.amount(float(u))
        new = current * amount**power if gene.mode == "factor" else current + amount
        new = round(min(hi, max(lo, new)), digits)
        if digits == 0:
            new = float(int(new))
        out[f"/{group}/{name}"] = new
        _ = index
    _keep_size_order(out, plan)
    return out


def _keep_size_order(values: dict[str, float], plan: Plan) -> None:
    """Mirror ``optimiser._keep_size_order``: a block minimum never exceeds the maximum."""
    lo, hi = values.get("/blocks/size_min"), values.get("/blocks/size_max")
    if lo is None or hi is None or lo <= hi:
        return
    if plan.base.get("/blocks/size_min") != lo:  # only a *changed* minimum is pulled down
        values["/blocks/size_min"] = hi


def feature_rows(
    plan: Plan,
    genomes: Sequence[Mapping[str, float]],
    intent_half: Mapping[str, float | None],
    site_half: Mapping[str, float | None],
) -> list[dict[str, float | None]]:
    """Rows for many genomes: the intent half patched per candidate, the site half shared."""
    from pingala_surrogate.features import FEATURE_NAMES

    rows: list[dict[str, float | None]] = []
    shared: dict[str, float | None] = {**intent_half, **site_half}
    for genome in genomes:
        row = dict(shared)
        for pointer, value in param_values(plan, genome).items():
            row[f"p{pointer.replace('/', '_')}"] = value
        rows.append({name: row.get(name) for name in FEATURE_NAMES})
    return rows


__all__ = ["Plan", "build_plan", "feature_rows", "param_values"]
