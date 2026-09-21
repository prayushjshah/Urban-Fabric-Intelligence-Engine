"""Design options (T129): a seeded NSGA-II over intent-bounded parameter ranges, on the own kernel.

An *option* is one kernel run of the confirmed intent with a few parameters moved inside bounds
the intent itself sets (a *genome*), plus its own seed. Every option is reproducible from
``(intent, site, seed, genome)``; the genome and the parameter values it produced travel with the
variant (``DesignVariant.option``, RFC-0008; also written to the old carrier
``metrics.block_metrics.option`` for one release), and the whole set is reproducible from
``(intent, site, base seed, n)``.

Search (``Optimiser``), a (mu + lambda) NSGA-II:

1. *Explore*: ``n`` candidates. Candidate 0 is the intent exactly as briefed; the rest are a seeded
   Latin hypercube over the genes, so a small set still spans the design space. These stream to
   the designer as they finish.
2. *Improve*: ``generations`` rounds of ``offspring`` children (binary tournament on rank and
   crowding, simulated binary crossover, polynomial mutation), then environmental selection back
   to ``n`` by constraint-domination, non-dominated rank and crowding distance.

Constraint handling follows Deb's rule and Constitution V: a compliant option dominates every
non-compliant one; among non-compliant options fewer/smaller violations win. Hard limits are also
feasibility filters inside the kernel, so violations are rare, and never hidden when they happen.

Objectives (maximised, W3): the design's position among comparable real places (the precedent
library) for yield (FSI), walkability (junction density, small blocks), open space and realism
(typicality), brief fidelity on the measured form as character match, light and air
(breathability), plus context fit (street continuity, RFC-0012) when the site carries surrounding
streets; the overall score weighs them by what the brief asked — see
``pingala_generator.scoring.ranking``. Without a library the pre-W3 formulas apply.

Genes never move a parameter that is locked, set by the designer (``provenance.source == "user"``)
or required by code; they stay within the UPS valid ranges and the intent's own min/max bounds.
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

import numpy as np
from pingala_kernel import generate
from pingala_schema.factories import fid

from pingala_generator.scoring import objectives, rank_key, score_option
from pingala_generator.scoring.objectives import breathability, context_fit

MAX_SEED = 2**64 - 1
#: Children per improvement round: enough to lift the front, few enough to keep 50 options fast.
OFFSPRING_MAX = 10
DEFAULT_GENERATIONS = 1
CENTRE = 0.5
SBX_ETA = 15.0
MUTATION_ETA = 20.0
_FIXED_SOURCES = frozenset({"user", "code"})

Origin = Literal["explore", "offspring"]


# ---------------------------------------------------------------------------------------------
# Genes: intent-bounded parameter ranges


@dataclass(frozen=True)
class Target:
    """One intent parameter a gene moves. ``power`` scales a factor gene (f ** power)."""

    group: str
    name: str
    lo: float  # UPS valid range
    hi: float
    digits: int
    power: float = 1.0

    @property
    def path(self) -> str:
        return f"/{self.group}/{self.name}"


@dataclass(frozen=True)
class Gene:
    """A design lever. ``mode="factor"`` multiplies (``low``..``high`` around 1); ``"shift"`` adds
    (``low``..``high`` around 0). The gene's centre (u = 0.5) is the intent's own value."""

    name: str
    label: str
    mode: Literal["factor", "shift"]
    low: float
    high: float
    targets: tuple[Target, ...]
    #: optional intent parameters that bound the primary target, e.g. height_min/height_max
    bounds: tuple[str, str] | None = None

    def amount(self, u: float) -> float:
        centre = 1.0 if self.mode == "factor" else 0.0
        if u <= CENTRE:
            return self.low + (centre - self.low) * (u / CENTRE)
        return centre + (self.high - centre) * ((u - CENTRE) / (1 - CENTRE))


GENES: tuple[Gene, ...] = (
    Gene(
        "block_size",
        "Block size",
        "factor",
        0.7,
        1.4,
        (
            Target("blocks", "size_max", 200, 40_000, 0),
            Target("blocks", "size_min", 200, 40_000, 0),
            Target("network", "block_perimeter_max", 80, 1600, 1, power=0.5),
            Target("network", "intersection_spacing", 20, 400, 1, power=0.5),
        ),
    ),
    Gene(
        "height",
        "Building height",
        "factor",
        0.75,
        1.25,
        (Target("massing", "height_mean", 3, 300, 1),),
        bounds=("height_min", "height_max"),
    ),
    Gene(
        "coverage",
        "Ground coverage",
        "factor",
        0.8,
        1.2,
        (Target("massing", "ground_coverage", 0.05, 0.95, 3),),
    ),
    Gene(
        "open_space",
        "Open space",
        "factor",
        0.85,
        1.35,
        (Target("open_space", "ratio", 0.0, 0.6, 3),),
    ),
    Gene(
        "organicness",
        "Street pattern",
        "shift",
        -0.25,
        0.25,
        (Target("network", "organicness", 0.0, 1.0, 3),),
    ),
    Gene(
        "courtyards",
        "Courtyards",
        "shift",
        -0.3,
        0.3,
        (Target("blocks", "courtyard_presence", 0.0, 1.0, 3),),
    ),
    Gene(
        "depth",
        "Building depth",
        "factor",
        0.8,
        1.2,
        (Target("massing", "building_depth", 6, 40, 1),),
    ),
    Gene(
        "plot_width",
        "Plot width",
        "factor",
        0.8,
        1.3,
        (Target("blocks", "parcel_frontage", 4, 200, 1),),
    ),
)
GENE_BY_NAME = {g.name: g for g in GENES}


def _param(intent: dict[str, Any], group: str, name: str) -> dict[str, Any] | None:
    node = (intent.get(group) or {}).get(name)
    return node if isinstance(node, dict) else None


def _movable(node: dict[str, Any] | None) -> bool:
    if node is None or not isinstance(node.get("value"), int | float):
        return False
    if node.get("locked"):
        return False
    return (node.get("provenance") or {}).get("source") not in _FIXED_SOURCES


def active_genes(intent: dict[str, Any]) -> list[Gene]:
    """Genes whose primary parameter the optimiser may move for this intent."""
    return [g for g in GENES if _movable(_param(intent, g.targets[0].group, g.targets[0].name))]


def genome_key(genome: dict[str, float]) -> str:
    return hashlib.sha256(json.dumps(genome, sort_keys=True).encode()).hexdigest()[:16]


def apply_genome(
    intent: dict[str, Any], genome: dict[str, float]
) -> tuple[dict[str, Any], dict[str, float]]:
    """The intent with the genome's parameter values, and the values that changed (by pointer)."""
    child = copy.deepcopy(intent)
    changed: dict[str, float] = {}
    for name in sorted(genome):
        u = genome[name]
        gene = GENE_BY_NAME.get(name)
        if gene is None or u == CENTRE:
            continue
        amount = gene.amount(u)
        for index, target in enumerate(gene.targets):
            node = _param(child, target.group, target.name)
            if not _movable(node) or node is None:
                continue
            current = float(node["value"])
            new = current * amount**target.power if gene.mode == "factor" else current + amount
            lo, hi = target.lo, target.hi
            if index == 0 and gene.bounds is not None:
                bound_lo = _param(child, target.group, gene.bounds[0])
                bound_hi = _param(child, target.group, gene.bounds[1])
                if bound_lo is not None and isinstance(bound_lo.get("value"), int | float):
                    lo = max(lo, float(bound_lo["value"]))
                if bound_hi is not None and isinstance(bound_hi.get("value"), int | float):
                    hi = min(hi, float(bound_hi["value"]))
            new = round(min(hi, max(lo, new)), target.digits)
            if target.digits == 0:
                new = float(int(new))
            if new != current:
                node["value"] = new
                changed[f"{target.path}"] = new
    _keep_size_order(child, changed)
    return child, changed


def _keep_size_order(intent: dict[str, Any], changed: dict[str, float]) -> None:
    lo, hi = _param(intent, "blocks", "size_min"), _param(intent, "blocks", "size_max")
    if lo is None or hi is None:
        return
    numbers = isinstance(lo.get("value"), int | float) and isinstance(hi.get("value"), int | float)
    if numbers and float(lo["value"]) > float(hi["value"]) and "/blocks/size_min" in changed:
        lo["value"] = hi["value"]
        changed["/blocks/size_min"] = float(hi["value"])


# ---------------------------------------------------------------------------------------------
# One option


def option_id(
    intent: dict[str, Any], site: dict[str, Any], seed: int, genome: dict[str, float]
) -> str:
    return str(fid(f"option:{intent['id']}:{site['id']}:{seed}:{genome_key(genome)}"))


def realise(
    intent: dict[str, Any],
    site: dict[str, Any],
    seed: int,
    genome: dict[str, float],
    *,
    label: str = "Option",
    index: int = 0,
    base_seed: int | None = None,
    origin: Origin = "explore",
    on_stage: Callable[[int, str], None] | None = None,
    set_id: str | None = None,
) -> dict[str, Any]:
    """Generate one option with the own kernel and score it against the original intent."""
    child, params = apply_genome(intent, genome)
    variant: dict[str, Any] = generate(child, site, seed, on_stage)
    variant["id"] = option_id(intent, site, seed, genome)
    variant["intent_id"] = intent["id"]
    scored = score_option(variant, intent, site)
    variant["scores"] = scored["scores"]
    bm = variant["metrics"].setdefault("block_metrics", {})
    bm["character_match_method"] = scored["character_method"]
    # W3: objectives measured against real places, weights from the brief, with provenance
    bm["ranking"] = scored["ranking"]
    option: dict[str, Any] = {
        "method": "nsga2",
        "label": label,
        "index": index,
        "origin": origin,
        "base_seed": seed if base_seed is None else base_seed,
        "genome": dict(sorted(genome.items())),
        "params": dict(sorted(params.items())),
    }
    if set_id is not None:
        option["set_id"] = set_id
    write_option(variant, option, scored)
    return variant


def write_option(variant: dict[str, Any], option: dict[str, Any], scored: dict[str, Any]) -> None:
    """Write an option's provenance and scores as typed UPS fields (RFC-0008): ``option``
    (``front`` omitted until ranked), ``scores.open_space`` and ``metrics.fsi_permissible``.

    Dual write for one release: the same facts also go to ``metrics.block_metrics.option``, the
    carrier older readers use (with ``front: None`` until ranked)."""
    variant["option"] = dict(option)
    variant["scores"]["open_space"] = scored["open_space_score"]
    if scored["fsi_permissible"] is not None:
        variant["metrics"]["fsi_permissible"] = scored["fsi_permissible"]
    bm = variant["metrics"].setdefault("block_metrics", {})
    bm["option"] = {
        **{k: v for k, v in option.items() if k != "set_id"},
        "open_space_score": scored["open_space_score"],
        "open_space_target": scored["open_space_target"],
        "fsi_permissible": scored["fsi_permissible"],
        "front": None,
    }


def set_front(variant: dict[str, Any], front: int) -> None:
    """Record an option's Pareto front in both the typed field and the old carrier."""
    if isinstance(variant.get("option"), dict):
        variant["option"]["front"] = front
    carrier = (variant["metrics"].get("block_metrics") or {}).get("option")
    if isinstance(carrier, dict):
        carrier["front"] = front


def option_facts(variant: dict[str, Any]) -> dict[str, Any]:
    """An option's facts, typed UPS fields first, then the old ``block_metrics.option`` carrier."""
    legacy = (variant["metrics"].get("block_metrics") or {}).get("option") or {}
    typed = variant.get("option") or {}
    facts: dict[str, Any] = {**legacy, **typed}
    if "open_space" in variant["scores"]:
        facts["open_space_score"] = variant["scores"]["open_space"]
    if "fsi_permissible" in variant["metrics"]:
        facts["fsi_permissible"] = variant["metrics"]["fsi_permissible"]
    return facts


def summary(variant: dict[str, Any]) -> dict[str, Any]:
    """Gallery card facts for one option (no geometry)."""
    option = option_facts(variant)
    report = variant["constraint_report"]
    return {
        "variant_id": variant["id"],
        "label": option.get("label", "Option"),
        "index": option.get("index", 0),
        "as_briefed": not option.get("params"),
        "seed": variant["seed"],
        "scores": {**variant["scores"], "open_space": option.get("open_space_score")},
        "fsi_achieved": variant["metrics"]["fsi_achieved"],
        "fsi_permissible": option.get("fsi_permissible"),
        "open_space_ratio": variant["metrics"]["open_space_ratio"],
        "open_space_target": option.get("open_space_target"),
        "built_area_m2": variant["metrics"]["built_area_m2"],
        "buildings": len(variant["buildings"]),
        "passed": bool(report["passed"]),
        "violations": len(report["violations"]),
        # RFC-0015: rules that could not be checked (never counted as broken)
        "unchecked": sum(int(u.get("rule_count", 1)) for u in report.get("unchecked") or []),
        "front": option.get("front"),
        "changes": [
            {"path": path, "value": value} for path, value in (option.get("params") or {}).items()
        ],
        **_mode_facts(variant),
    }


def _mode_facts(variant: dict[str, Any]) -> dict[str, Any]:
    """RFC-0018: the option's design mode and, in Explore mode, its statutory baseline in brief
    (so a card never says "keeps every rule" for a design beyond the code)."""
    if "mode" not in variant:
        return {}
    out: dict[str, Any] = {"mode": variant["mode"]}
    base = variant["constraint_report"].get("baseline")
    if variant["mode"] == "explore" and isinstance(base, dict):
        out["baseline"] = {
            "status": base["status"],
            "label": base.get("label", base["pack"].upper()),
            "items": len(base.get("items") or []),
            "fsi_permissible": base.get("fsi_permissible"),
        }
    return out


# ---------------------------------------------------------------------------------------------
# NSGA-II


@dataclass
class Candidate:
    index: int
    seed: int
    genome: dict[str, float]
    origin: Origin
    label: str
    variant_id: str | None = None
    scored: dict[str, Any] | None = None
    objectives: tuple[float, ...] = ()
    violation: float = 0.0
    rank: int = 0
    crowding: float = 0.0

    @property
    def feasible(self) -> bool:
        return self.violation == 0.0

    def key(self) -> tuple[Any, ...]:
        assert self.scored is not None
        return rank_key(self.scored, self.seed)


def violation_amount(variant: dict[str, Any]) -> float:
    """Total relative violation (0 when compliant) for constraint-domination."""
    total = 0.0
    for v in variant["constraint_report"]["violations"]:
        limit = abs(float(v["limit"])) or 1.0
        total += 1.0 + abs(float(v["actual"]) - float(v["limit"])) / limit
    return total


def dominates(a: Candidate, b: Candidate) -> bool:
    if a.feasible != b.feasible:
        return a.feasible
    if not a.feasible:
        return a.violation < b.violation
    better = False
    for x, y in zip(a.objectives, b.objectives, strict=True):
        if x < y:
            return False
        if x > y:
            better = True
    return better


def non_dominated_sort(pop: Sequence[Candidate]) -> list[list[Candidate]]:
    """Deb's fast non-dominated sort; also sets ``rank`` (1 = best front)."""
    dominated: list[list[int]] = [[] for _ in pop]
    counts = [0] * len(pop)
    fronts: list[list[int]] = [[]]
    for i, a in enumerate(pop):
        for j, b in enumerate(pop):
            if i == j:
                continue
            if dominates(a, b):
                dominated[i].append(j)
            elif dominates(b, a):
                counts[i] += 1
        if counts[i] == 0:
            fronts[0].append(i)
    k = 0
    while fronts[k]:
        nxt: list[int] = []
        for i in fronts[k]:
            for j in dominated[i]:
                counts[j] -= 1
                if counts[j] == 0:
                    nxt.append(j)
        k += 1
        fronts.append(nxt)
    result = []
    for number, front in enumerate(fronts[:-1], start=1):
        members = [pop[i] for i in sorted(front, key=lambda i: pop[i].seed)]
        for c in members:
            c.rank = number
        result.append(members)
    return result


def crowding_distance(front: Sequence[Candidate]) -> None:
    for c in front:
        c.crowding = 0.0
    if len(front) <= 2:
        for c in front:
            c.crowding = math.inf
        return
    for m in range(len(front[0].objectives)):
        ordered = sorted(front, key=lambda c: (c.objectives[m], c.seed))
        lo, hi = ordered[0].objectives[m], ordered[-1].objectives[m]
        ordered[0].crowding = ordered[-1].crowding = math.inf
        if hi - lo <= 0:
            continue
        for prev, cur, nxt in zip(ordered, ordered[1:], ordered[2:], strict=False):
            cur.crowding += (nxt.objectives[m] - prev.objectives[m]) / (hi - lo)


def environmental_selection(pop: Sequence[Candidate], size: int) -> list[Candidate]:
    chosen: list[Candidate] = []
    for front in non_dominated_sort(pop):
        crowding_distance(front)
        if len(chosen) + len(front) <= size:
            chosen.extend(front)
            continue
        rest = sorted(front, key=lambda c: (-c.crowding, c.seed))
        chosen.extend(rest[: size - len(chosen)])
        break
    return chosen


def _better(a: Candidate, b: Candidate) -> Candidate:
    if a.rank != b.rank:
        return a if a.rank < b.rank else b
    if a.crowding != b.crowding:
        return a if a.crowding > b.crowding else b
    return a if a.seed < b.seed else b


def _sbx(rng: np.random.Generator, x: float, y: float) -> tuple[float, float]:
    if rng.random() > 0.9 or abs(x - y) < 1e-9:
        return x, y
    r = float(rng.random())
    spread = 2 * r if r <= 0.5 else 1 / (2 * (1 - r))
    beta = spread ** (1 / (SBX_ETA + 1))
    c1 = 0.5 * ((1 + beta) * x + (1 - beta) * y)
    c2 = 0.5 * ((1 - beta) * x + (1 + beta) * y)
    return min(1.0, max(0.0, c1)), min(1.0, max(0.0, c2))


def _mutate(rng: np.random.Generator, x: float, rate: float) -> float:
    if rng.random() >= rate:
        return x
    r = rng.random()
    if r < 0.5:
        delta = (2 * r) ** (1 / (MUTATION_ETA + 1)) - 1
    else:
        delta = 1 - (2 * (1 - r)) ** (1 / (MUTATION_ETA + 1))
    return min(1.0, max(0.0, float(x + delta)))


def latin_hypercube(rng: np.random.Generator, n: int, dims: int) -> np.ndarray:
    """``n`` points in ``[0, 1]^dims``, one per stratum of every dimension."""
    points = np.empty((n, dims))
    for d in range(dims):
        points[:, d] = (rng.permutation(n) + rng.random(n)) / n
    return points


@dataclass
class Optimiser:
    """Step-wise NSGA-II so a caller can evaluate candidates one at a time (streaming, off-loop)."""

    intent: dict[str, Any]
    site: dict[str, Any]
    n: int
    base_seed: int
    generations: int = DEFAULT_GENERATIONS
    offspring: int | None = None
    population: list[Candidate] = field(default_factory=list)
    evaluated: list[Candidate] = field(default_factory=list)
    #: the options study (generation job) these options belong to, recorded as ``option.set_id``
    set_id: str | None = None
    #: optional prior genomes (design memory, ``memory_hook``) explored right after the intent
    #: as briefed, in place of the last Latin-hypercube points; empty = unchanged behaviour
    priors: list[dict[str, float]] = field(default_factory=list)

    def __post_init__(self) -> None:
        if not 1 <= self.n <= 50:
            raise ValueError("n must be between 1 and 50")
        self.genes = [g.name for g in active_genes(self.intent)]
        self._next_index = 0
        self._generation = 0
        if self.n < 3 or not self.genes:
            self.generations = 0  # nothing to evolve
        self.children = min(self.n, self.offspring if self.offspring is not None else OFFSPRING_MAX)

    @property
    def total_evaluations(self) -> int:
        return self.n + self.generations * self.children

    def _rng(self, stream: int) -> np.random.Generator:
        return np.random.default_rng(
            np.random.SeedSequence([self.base_seed & MAX_SEED, 0x0917, stream])
        )

    def _candidate(self, genome: dict[str, float], origin: Origin) -> Candidate:
        index = self._next_index
        self._next_index += 1
        label = "As briefed" if index == 0 else f"Option {index + 1}"
        return Candidate(
            index=index,
            seed=(self.base_seed + index) % (MAX_SEED + 1),
            genome={k: round(float(v), 4) for k, v in sorted(genome.items())},
            origin=origin,
            label=label,
        )

    def explore(self) -> list[Candidate]:
        """The first ``n`` candidates: the intent as briefed, then a Latin hypercube."""
        points = latin_hypercube(self._rng(0), max(1, self.n - 1), len(self.genes))
        out = [self._candidate({g: CENTRE for g in self.genes}, "explore")]
        for prior in self.priors[: self.n - 1]:
            genome = {g: min(1.0, max(0.0, float(prior.get(g, CENTRE)))) for g in self.genes}
            out.append(self._candidate(genome, "explore"))
        for row in points[: self.n - len(out)]:
            out.append(self._candidate(dict(zip(self.genes, row, strict=True)), "explore"))
        return out

    def record(self, candidate: Candidate, variant: dict[str, Any]) -> None:
        candidate.variant_id = variant["id"]
        candidate.scored = {
            "scores": variant["scores"],
            "open_space_score": variant["scores"]["open_space"],
            "passed": variant["constraint_report"]["passed"],
            "violations": len(variant["constraint_report"]["violations"]),
            "context_fit": context_fit(variant),  # RFC-0012; None without context streets
            "breathability": breathability(variant),  # RFC-0013; None if not measured
            # W3: the data-positioned objectives (absent on variants scored before W3)
            "ranking": (variant["metrics"].get("block_metrics") or {}).get("ranking"),
        }
        candidate.objectives = objectives(candidate.scored)
        candidate.violation = violation_amount(variant)
        self.evaluated.append(candidate)
        if candidate.origin == "explore":
            self.population.append(candidate)

    def breed(self) -> list[Candidate]:
        """Children for the next improvement round (empty when the search is done)."""
        if self._generation >= self.generations or len(self.population) < 2:
            return []
        self._generation += 1
        rng = self._rng(self._generation)
        for front in non_dominated_sort(self.population):
            crowding_distance(front)
        pop = sorted(self.population, key=lambda c: c.seed)
        children: list[Candidate] = []
        rate = 1.0 / max(1, len(self.genes))
        while len(children) < self.children:
            parents = []
            for _ in range(2):
                a, b = rng.choice(len(pop), size=2, replace=False)
                parents.append(_better(pop[int(a)], pop[int(b)]))
            g1: dict[str, float] = {}
            g2: dict[str, float] = {}
            for name in self.genes:
                x = parents[0].genome.get(name, CENTRE)
                y = parents[1].genome.get(name, CENTRE)
                c1, c2 = _sbx(rng, x, y)
                g1[name], g2[name] = _mutate(rng, c1, rate), _mutate(rng, c2, rate)
            for genome in (g1, g2):
                if len(children) < self.children:
                    children.append(self._candidate(genome, "offspring"))
        return children

    def survive(self, children: Sequence[Candidate]) -> None:
        pool = [*self.population, *(c for c in children if c.scored is not None)]
        self.population = environmental_selection(pool, self.n)

    def result(self) -> list[Candidate]:
        """The final options, gallery order (compliant first, then overall score)."""
        fronts = non_dominated_sort(self.population)
        for front in fronts:
            crowding_distance(front)
        return sorted(self.population, key=Candidate.key)

    def run(
        self,
        realise_fn: Callable[[Candidate], dict[str, Any]] | None = None,
    ) -> tuple[list[Candidate], dict[str, dict[str, Any]]]:
        """Synchronous search (tests, benchmarks). Returns ranked candidates and all variants."""
        variants: dict[str, dict[str, Any]] = {}
        fn = realise_fn or self.realise
        for c in self.explore():
            v = fn(c)
            variants[v["id"]] = v
            self.record(c, v)
        while children := self.breed():
            for c in children:
                v = fn(c)
                variants[v["id"]] = v
                self.record(c, v)
            self.survive(children)
        ranked = self.result()
        finalise(ranked, variants)
        return ranked, variants

    def realise(
        self, candidate: Candidate, on_stage: Callable[[int, str], None] | None = None
    ) -> dict[str, Any]:
        return realise(
            self.intent,
            self.site,
            candidate.seed,
            candidate.genome,
            label=candidate.label,
            index=candidate.index,
            base_seed=self.base_seed,
            origin=candidate.origin,
            on_stage=on_stage,
            set_id=self.set_id,
        )


def finalise(ranked: Sequence[Candidate], variants: dict[str, dict[str, Any]]) -> None:
    """Write each surviving option's Pareto front into its stored variant."""
    for c in ranked:
        if c.variant_id and c.variant_id in variants:
            set_front(variants[c.variant_id], c.rank)


__all__ = [
    "GENES",
    "Candidate",
    "Gene",
    "Optimiser",
    "active_genes",
    "apply_genome",
    "crowding_distance",
    "dominates",
    "environmental_selection",
    "finalise",
    "genome_key",
    "latin_hypercube",
    "non_dominated_sort",
    "option_facts",
    "option_id",
    "realise",
    "set_front",
    "summary",
    "write_option",
]
