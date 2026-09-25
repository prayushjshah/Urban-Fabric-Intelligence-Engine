"""The search stack: 100,000 candidates in, 20 finalists out, and the kernel still deciding.

    propose   ~100,000 genomes        deterministic Sobol over the active genes
       |
    gate      failure predictor       a hard class above 0.95 and nothing else discards
       |
    screen    surrogates              discard only where the whole interval says "fails"
       |
    shortlist ~2,000                  surrogate quality, spread across morphology cells
       |
    kernel    the real thing          geometry + code check, deterministic per seed
       |
    improve   NSGA-II                 children bred from measured results, evaluated by the kernel
       |
    full      ~200                    precedent library, context fit, ranking — the expensive score
       |
    select    20 finalists            non-dominated + crowding, then a morphology guard
       |
    geometry  finalists only          everything else is released after it has been measured

Three properties are kept on purpose, because the layer is worthless without them.

**Determinism per seed.** Every stage is a pure function of ``(intent, site, base seed)``. The
proposal sequence is a scrambled Sobol sequence seeded from the base seed; ties everywhere break on
the candidate's seed; the shortlist and the selection sort on values and then on seed. Two runs of
the same study return the same twenty designs, byte for byte, whether the surrogates are present
or absent — the surrogates change *which* candidates reach the kernel, and the kernel result for a
given candidate never depends on them.

**The kernel decides.** No metric a user sees comes from a surrogate. The screen only chooses what
not to build. If the bundle is missing, stale or above its false-rejection budget, the stack runs
the plain search and says so in ``notes``.

**Diversity.** Quality alone converges on one morphology, which is the failure mode this whole
programme exists to avoid. The shortlist spreads across cells of the *genome* (exact) and of
predicted form, the final selection is non-dominated-plus-crowding with a hard guard against any
one morphology owning more than 40% of the finalists, and :func:`spread` reports how many distinct
morphologies the twenty finalists actually cover.
"""

from __future__ import annotations

import math
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from pingala_generator.optimiser import CENTRE, Candidate, active_genes

#: research-mode defaults; the product passes smaller numbers (see ``Budget.product``)
CANDIDATES = 100_000
TO_KERNEL = 2_000
TO_FULL = 200
FINALISTS = 20
#: bins per axis when spreading the shortlist across morphologies
CELL_BINS = 5
#: the outputs the screen reads to rank and to spread candidates. Anything a rejection rule is
#: allowed to decide is added to this on top. Nothing else is computed: on a hundred thousand
#: candidates each unused output is another 40,000 tree evaluations for nobody.
RANKING_TARGETS = frozenset(
    {
        "fsi",
        "open_space_share",
        "daylight_proxy",
        "street_continuity",
        "intersection_density",
        "hard_rule_compliance",
    }
)
#: no more than this share of the finalists may sit in one morphology cell
MAX_CELL_SHARE = 0.4


@dataclass(frozen=True)
class Budget:
    """How many candidates each stage may pass on."""

    candidates: int = CANDIDATES
    to_kernel: int = TO_KERNEL
    to_full: int = TO_FULL
    finalists: int = FINALISTS
    #: How many of ``to_kernel`` are spent on children bred from *measured* results rather than on
    #: screened proposals. ``-1`` (the default) means a third of the budget, capped at 200, which
    #: keeps the reserve sensible whether the caller passes 16 kernel runs or 2,000. One round of
    #: real feedback beat the whole screen when it was left out; see :meth:`SearchStack.run`.
    offspring: int = -1
    generations: int = 1

    def resolved_offspring(self) -> int:
        """The offspring reserve in candidates, with the default worked out from ``to_kernel``."""
        if self.offspring >= 0:
            return min(self.offspring, max(0, self.to_kernel - 1))
        return min(200, max(0, self.to_kernel // 3))

    def initial(self) -> int:
        """Screened proposals the kernel builds before any breeding, given the offspring reserve."""
        reserved = self.resolved_offspring() * max(0, self.generations)
        return max(1, self.to_kernel - reserved)

    @staticmethod
    def product(finalists: int = 8) -> Budget:
        """The product's own budget: the same funnel, at the kernel budget the product spends today.

        NSGA-II with ``n = finalists`` and one improvement round spends ``n + min(n, 10)`` kernel
        runs, so the stack is given the same number. A larger budget would make every comparison
        against the current engine meaningless.
        """
        return Budget(
            candidates=20_000,
            to_kernel=finalists + min(finalists, 10),
            to_full=finalists + min(finalists, 10),
            finalists=finalists,
            offspring=min(finalists, 10),
            generations=1,
        )


@dataclass
class StageCount:
    name: str
    inputs: int
    outputs: int
    seconds: float
    note: str = ""

    def to_json(self) -> dict[str, Any]:
        return {
            "stage": self.name,
            "in": self.inputs,
            "out": self.outputs,
            "seconds": round(self.seconds, 3),
            "note": self.note,
        }


@dataclass
class SearchResult:
    """What a study produced, and what each stage cost."""

    finalists: list[Candidate]
    variants: dict[str, dict[str, Any]]
    stages: list[StageCount] = field(default_factory=list)
    notes: dict[str, Any] = field(default_factory=dict)
    discards: dict[str, Any] = field(default_factory=dict)

    def timings(self) -> dict[str, Any]:
        """Stage costs, and the total number of times the kernel actually ran.

        Both kernel-running stages count: the screened starting population and the children bred
        from what it measured. Reporting only the first would understate the budget by the size of
        the improvement round and make every equal-budget comparison wrong.
        """
        kernel_stages = [s for s in self.stages if s.name in ("kernel", "improve")]
        return {
            "stages": [s.to_json() for s in self.stages],
            "total_seconds": round(sum(s.seconds for s in self.stages), 3),
            "kernel_runs": sum(s.outputs for s in kernel_stages) or len(self.variants),
        }

    def spread(self) -> dict[str, Any]:
        return spread(self.finalists, self.variants)


# ------------------------------------------------------------------------------------- proposing


def sobol_genomes(n: int, genes: Sequence[str], base_seed: int) -> list[dict[str, float]]:
    """``n`` genomes: the intent as briefed first, then a scrambled Sobol sequence.

    Sobol rather than a plain hypercube because at 100,000 points in 8 dimensions the low-
    discrepancy property is what makes the screen see the whole space instead of a cloud.
    """
    import warnings

    import numpy as np

    out: list[dict[str, float]] = [dict.fromkeys(genes, CENTRE)]
    if n <= 1 or not genes:
        return out[:n] or out
    engine = None
    try:
        from scipy.stats import qmc

        engine = qmc.Sobol(d=len(genes), scramble=True, seed=base_seed % (2**32))
    except Exception:  # scipy absent: a seeded uniform draw still covers the space
        engine = None
    if engine is not None:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)
            points = engine.random(n - 1)
    else:
        points = np.random.default_rng(base_seed % (2**32)).random((n - 1, len(genes)))
    for row in points:
        out.append({g: float(u) for g, u in zip(genes, row, strict=True)})
    return out


# ------------------------------------------------------------------------------------- screening


@dataclass
class Screen:
    """The surrogate screen for one study: the failure gate, then the rejection rule."""

    bundle: Any | None
    predictor: Any | None
    rule: Any | None
    #: the measured false-rejection rate the bundle was published with
    false_rejection: float | None = None
    enabled: bool = True
    reason: str = ""
    #: what :meth:`apply` computed, kept so the shortlist does not pay for it a second time
    last_predictions: dict[str, Any] = field(default_factory=dict)
    last_failure_probabilities: dict[str, Any] = field(default_factory=dict)

    @staticmethod
    def build(intent: Mapping[str, Any], bundle: Any | None, predictor: Any | None) -> Screen:
        """Assemble the screen, refusing it whenever it cannot be trusted."""
        from pingala_surrogate.reject import MAX_FALSE_REJECTION, Rule

        if bundle is None:
            return Screen(None, None, None, enabled=False, reason="no surrogate bundle installed")
        if not bundle.usable():
            return Screen(
                None, None, None, enabled=False,
                reason="the bundle was trained on a different kernel or feature contract",
            )
        measured = ((bundle.metrics or {}).get("false_rejection") or {}).get(
            "false_rejection_rate"
        )
        if measured is not None and float(measured) > MAX_FALSE_REJECTION:
            return Screen(
                None, None, None, enabled=False,
                reason=f"measured false-rejection rate {float(measured):.3%} is above the "
                f"{MAX_FALSE_REJECTION:.0%} budget",
            )
        rule = Rule.from_bundle(intent, bundle)
        gate = predictor if predictor is not None and predictor.usable() else None
        return Screen(bundle, gate, rule, false_rejection=measured)

    def rankable(self) -> list[str]:
        """Outputs whose held-out error is inside the threshold their metric needs.

        The permission to *order* candidates, which is stricter than the permission to decide a
        coarse requirement: see :func:`predicted_quality` for the measurement that made the
        distinction necessary.
        """
        if self.bundle is None:
            return []
        return list(self.bundle.usable_targets())

    def apply(self, rows: Sequence[Mapping[str, float | None]]) -> tuple[list[int], dict[str, Any]]:
        """Indices that survive, plus what each layer threw away and why."""
        import numpy as np
        from pingala_surrogate.features import matrix

        if not self.enabled or self.bundle is None:
            return list(range(len(rows))), {"enabled": False, "reason": self.reason}
        x = matrix(list(rows))
        survivors = np.ones(x.shape[0], dtype=bool)
        report: dict[str, Any] = {"enabled": True, "candidates": int(x.shape[0])}
        if self.predictor is not None:
            self.last_failure_probabilities = self.predictor.predict(x)
            gated, reasons = self.predictor.discard(x)
            survivors &= ~gated
            report["failure_gate"] = {
                "discarded": int(gated.sum()),
                "by_class": _count(reasons, np.nonzero(gated)[0]),
            }
        # only the outputs the screen uses, and an interval only where a discard could follow
        needed = sorted(RANKING_TARGETS | set(self.rule.allowed if self.rule else ()))
        predictions = self.bundle.predict(
            x, names=needed, intervals=sorted(self.rule.allowed) if self.rule else []
        )
        self.last_predictions = predictions
        rejected, reasons = self.rule.reject(predictions) if self.rule else (None, [])
        if rejected is not None:
            survivors &= ~np.asarray(rejected)
            report["rejection_rule"] = {
                "discarded": int(np.asarray(rejected).sum()),
                "by_requirement": _count(reasons, np.nonzero(np.asarray(rejected))[0]),
                "requirements_allowed": sorted(self.rule.allowed) if self.rule else [],
                "false_rejection_rate_published": self.false_rejection,
            }
        report["survivors"] = int(survivors.sum())
        report["ranked_on"] = self.rankable()
        return [int(i) for i in np.nonzero(survivors)[0]], report


def _count(reasons: Sequence[Sequence[str]], indices: Any) -> dict[str, int]:
    out: dict[str, int] = {}
    for i in indices:
        for reason in reasons[int(i)] if int(i) < len(reasons) else []:
            key = reason.split(" p=")[0]
            out[key] = out.get(key, 0) + 1
    return dict(sorted(out.items()))


# ----------------------------------------------------------------------------- surrogate quality


def predicted_quality(
    intent: Mapping[str, Any],
    predictions: Mapping[str, Any],
    indices: Sequence[int],
    rankable: Sequence[str] | None = None,
) -> Any:
    """A 0-1 score per candidate from the surrogates alone, used to order what goes to the kernel.

    ``rankable`` names the outputs whose held-out error is small enough to *order* candidates. This
    is not the same permission as deciding a requirement, and the difference was measured the hard
    way. With FSI in the ranking the stack chose candidates whose predicted FSI was nearer the ask
    and whose delivered FSI was further from it: over eight held-out scenarios the FSI hit rate went
    from 62.5% (plain search) to 50.0%, and brief fidelity from 0.844 to 0.823. The FSI surrogate's
    error is 0.365 while the differences between the plausible candidates on one site are smaller
    than that, so ordering on it is ordering on noise — and ordering on noise is worse than not
    ordering at all, because it overrides the sampler's even coverage.

    So a surrogate must earn the right to rank by being inside the threshold its metric needs. When
    none of them is, this returns a flat score, the shortlist becomes pure spreading across genome
    and predicted-form cells, and the kernel's budget is spent on an evenly covered, diverse set —
    which is what the plain search does, and no worse.

    It never ranks what a user sees. That is the kernel's measurements, always.
    """
    import numpy as np
    from pingala_surrogate.features import param_value

    size = len(indices)
    allowed = set(predictions) if rankable is None else set(rankable)
    parts: list[Any] = []
    weights: list[float] = []

    def adherence(values: Any, target: float) -> Any:
        return np.clip(1.0 - np.abs(values - target) / max(target, 1e-6), 0.0, 1.0)

    def usable(name: str) -> bool:
        return name in predictions and name in allowed

    fsi_target = param_value(intent, "/massing/fsi_target")
    if usable("fsi") and fsi_target:
        parts.append(adherence(np.asarray(predictions["fsi"].mean)[indices], float(fsi_target)))
        weights.append(3.0)
    share = param_value(intent, "/open_space/ratio")
    if usable("open_space_share") and share:
        parts.append(
            adherence(np.asarray(predictions["open_space_share"].mean)[indices], float(share))
        )
        weights.append(2.0)
    if usable("daylight_proxy"):
        parts.append(np.clip(np.asarray(predictions["daylight_proxy"].mean)[indices], 0.0, 1.0))
        weights.append(1.0)
    if usable("street_continuity"):
        parts.append(np.clip(np.asarray(predictions["street_continuity"].mean)[indices], 0.0, 1.0))
        weights.append(1.0)
    if usable("hard_rule_compliance"):
        parts.append(
            np.clip(np.asarray(predictions["hard_rule_compliance"].mean)[indices], 0.0, 1.0)
        )
        weights.append(1.0)
    if not parts:
        return np.zeros(size)
    stack = np.vstack(parts)
    w = np.asarray(weights).reshape(-1, 1)
    return (stack * w).sum(axis=0) / w.sum()


def _demote_likely_failures(
    quality: Any,
    screen: Screen,
    rows: Sequence[Mapping[str, float | None]],
    survivors: Sequence[int],
) -> Any:
    """Lower the queue position of candidates the failure predictor thinks will miss.

    The soft classes — an FSI miss, a dark courtyard, a weak connection — are design judgements, so
    the rule forbids discarding on them. Ordering is different: a candidate the predictor is
    confident about still goes to the kernel, just later, and only if there is room. Nothing is
    lost, and the kernel's budget goes to the candidates most likely to be worth building.

    The probabilities are the ones the screen already computed; on a hundred thousand candidates a
    second pass over five classifiers would cost seconds for an answer already in hand.
    """
    import numpy as np
    from pingala_surrogate.targets import SOFT_CLASSES

    probabilities = screen.last_failure_probabilities
    if not probabilities or not survivors:
        return quality
    index = np.asarray(survivors, dtype=int)
    penalty = np.zeros(len(survivors))
    for name in SOFT_CLASSES:
        p = probabilities.get(name)
        if p is not None:
            penalty += np.asarray(p)[index]
    _ = rows
    return np.asarray(quality) - 0.2 * penalty / max(1, len(SOFT_CLASSES))


#: genes whose bins make up the design half of a shortlist cell, in order
CELL_GENES: tuple[str, ...] = ("height", "coverage", "open_space", "block_size")
#: bins per gene; 3 (low, middle, high) keeps the cell count workable at four genes
GENE_BINS = 3


def morphology_cells(
    predictions: Mapping[str, Any],
    indices: Sequence[int],
    bins: int = CELL_BINS,
    genomes: Sequence[Mapping[str, float]] | None = None,
) -> list[tuple[int, ...]]:
    """A coarse cell per candidate: where its genome sits, and where its predicted form sits.

    The genome half matters more than it looks. Spreading the shortlist over *predicted* metrics
    alone collapses, because the predictions are correlated and carry the model's error: measured on
    held-out scenarios, a shortlist built that way returned fewer distinct morphologies than the
    plain NSGA-II search it replaced (1-3 against 3-4 over eight scenarios). The genome is known
    exactly — it is the input, not a guess — so binning it guarantees that the kernel's budget is
    spent on genuinely different designs, and the predicted axes then spread the outcomes within
    that.
    """
    import numpy as np

    columns: list[Any] = []
    if genomes is not None:
        for gene in CELL_GENES:
            values = np.array([float(genomes[i].get(gene, 0.5)) for i in indices])
            columns.append(np.clip(values, 0.0, 0.999) * GENE_BINS // 1)
    axes = [
        ("fsi", 0.0, 6.0),
        ("open_space_share", 0.0, 0.6),
        ("intersection_density", 0.0, 320.0),
    ]
    for name, lo, hi in axes:
        p = predictions.get(name)
        if p is None:
            continue
        values = np.asarray(p.mean)[indices]
        scaled = np.clip((values - lo) / max(hi - lo, 1e-9), 0.0, 0.999)
        columns.append((scaled * bins) // 1)
    if not columns:
        return [(0,) for _ in indices]
    return [tuple(int(c[i]) for c in columns) for i in range(len(indices))]


def shortlist(
    quality: Any, cells: Sequence[tuple[int, ...]], seeds: Sequence[int], k: int
) -> list[int]:
    """The best ``k`` positions, spread over morphology cells: best of each, round after round.

    Taking the top ``k`` by quality alone would fill the shortlist with one morphology, because
    near-identical genomes score near-identically. Round-robin over cells keeps the kernel's
    budget spent on genuinely different designs. Deterministic: cells are ordered by their best
    quality then by seed, and members within a cell the same way.
    """
    import numpy as np

    quality = np.asarray(quality, dtype=np.float64)
    buckets: dict[tuple[int, ...], list[int]] = {}
    for position, cell in enumerate(cells):
        buckets.setdefault(cell, []).append(position)
    for members in buckets.values():
        members.sort(key=lambda p: (-quality[p], seeds[p]))
    order = sorted(
        buckets,
        key=lambda cell: (-quality[buckets[cell][0]], seeds[buckets[cell][0]], cell),
    )
    picked: list[int] = []
    depth = 0
    while len(picked) < k:
        added = False
        for cell in order:
            members = buckets[cell]
            if depth < len(members):
                picked.append(members[depth])
                added = True
                if len(picked) >= k:
                    break
        if not added:
            break
        depth += 1
    return picked


# ------------------------------------------------------------------------------ diversity of 20


def spread(
    finalists: Sequence[Candidate], variants: Mapping[str, dict[str, Any]]
) -> dict[str, Any]:
    """How many distinct morphologies the finalists cover, measured on what the kernel built."""
    cells: dict[tuple[int, ...], int] = {}
    for candidate in finalists:
        variant = variants.get(candidate.variant_id or "")
        if variant is None:
            continue
        cell = _measured_cell(variant)
        cells[cell] = cells.get(cell, 0) + 1
    total = sum(cells.values()) or 1
    largest = max(cells.values()) if cells else 0
    return {
        "finalists": total,
        "distinct_morphologies": len(cells),
        "largest_cell_share": round(largest / total, 3),
        "converged": bool(largest / total > MAX_CELL_SHARE),
    }


def _measured_cell(variant: Mapping[str, Any]) -> tuple[int, ...]:
    metrics = variant.get("metrics") or {}
    bm = metrics.get("block_metrics") or {}
    axes = [
        (float(metrics.get("fsi_achieved") or 0.0), 0.0, 6.0),
        (float(metrics.get("open_space_ratio") or 0.0), 0.0, 0.6),
        (float(bm.get("intersections_per_km2") or 0.0), 0.0, 320.0),
        (float(bm.get("mean_block_area_m2") or 0.0), 0.0, 40_000.0),
    ]
    return tuple(
        min(CELL_BINS - 1, max(0, int((value - lo) / max((hi - lo) / CELL_BINS, 1e-9) // 1)))
        for value, lo, hi in axes
    )


def enforce_spread(
    chosen: list[Candidate],
    pool: Sequence[Candidate],
    variants: Mapping[str, dict[str, Any]],
    *,
    max_share: float = MAX_CELL_SHARE,
) -> tuple[list[Candidate], int]:
    """Swap the weakest duplicates out until no single morphology owns more than ``max_share``.

    A system that converges on one morphology has failed, so this is a hard guard rather than a
    preference: if selection returns twenty variations of one block type, the worst of them are
    replaced by the best candidates from morphologies nobody picked. Returns the list and how many
    swaps it took.
    """
    if not chosen:
        return chosen, 0
    limit = max(1, math.floor(max_share * len(chosen)))
    by_cell: dict[tuple[int, ...], list[Candidate]] = {}
    for candidate in chosen:
        variant = variants.get(candidate.variant_id or "")
        if variant is None:
            continue
        by_cell.setdefault(_measured_cell(variant), []).append(candidate)
    spare = [c for c in pool if c not in chosen and c.variant_id in variants]
    spare.sort(key=lambda c: (c.rank, -c.crowding, c.seed))
    swaps = 0
    for cell, members in sorted(by_cell.items()):
        if len(members) <= limit:
            continue
        members.sort(key=lambda c: (c.rank, -c.crowding, c.seed))
        for victim in members[limit:]:
            replacement = next(
                (
                    c
                    for c in spare
                    if _measured_cell(variants[c.variant_id or ""]) not in by_cell
                ),
                None,
            )
            if replacement is None:
                break
            chosen[chosen.index(victim)] = replacement
            by_cell.setdefault(_measured_cell(variants[replacement.variant_id or ""]), []).append(
                replacement
            )
            spare.remove(replacement)
            swaps += 1
        _ = cell
    return chosen, swaps


# ------------------------------------------------------------------------------------- the stack


@dataclass
class SearchStack:
    """The funnel. ``realise`` builds one candidate with the kernel; the rest is selection."""

    intent: dict[str, Any]
    site: dict[str, Any]
    base_seed: int
    budget: Budget = field(default_factory=Budget)
    bundle: Any | None = None
    predictor: Any | None = None
    discard_log: Any | None = None
    study: str = "study"

    def __post_init__(self) -> None:
        self.genes = [g.name for g in active_genes(self.intent)]

    def run(
        self,
        realise: Callable[[Candidate], dict[str, Any]],
        score: Callable[[Candidate, dict[str, Any]], None] | None = None,
        *,
        keep_geometry: bool = True,
    ) -> SearchResult:
        """Run the whole funnel. ``realise`` must be deterministic for a candidate's seed."""
        from pingala_surrogate.features import intent_features, site_features

        from pingala_generator.fastgenome import build_plan, feature_rows
        from pingala_generator.optimiser import (
            crowding_distance,
            environmental_selection,
            finalise,
            non_dominated_sort,
        )

        stages: list[StageCount] = []
        notes: dict[str, Any] = {"genes": list(self.genes)}

        t0 = time.perf_counter()
        genomes = sobol_genomes(self.budget.candidates, self.genes, self.base_seed)
        stages.append(
            StageCount("propose", 0, len(genomes), time.perf_counter() - t0,
                       "scrambled Sobol over the active genes, as briefed first")
        )

        t0 = time.perf_counter()
        plan = build_plan(self.intent)
        mode = str(self.intent.get("mode") or "explore")
        rows = feature_rows(
            plan,
            genomes,
            intent_features(self.intent),
            site_features(self.site, mode=mode),
        )
        stages.append(
            StageCount("features", len(genomes), len(rows), time.perf_counter() - t0,
                       "intent parameters + site descriptors, no geometry")
        )

        t0 = time.perf_counter()
        screen = Screen.build(self.intent, self.bundle, self.predictor)
        survivors, report = screen.apply(rows)
        notes["screen"] = report
        if not screen.enabled:
            notes["screen_off_reason"] = screen.reason
        stages.append(
            StageCount("screen", len(rows), len(survivors), time.perf_counter() - t0,
                       screen.reason or "failure gate then rejection rule")
        )
        if self.discard_log is not None and screen.enabled:
            discarded = sorted(set(range(len(rows))) - set(survivors))
            self.discard_log.record(
                stage="screen", study=self.study, candidates=len(rows), discarded=discarded,
                reasons=[[] for _ in rows], kernel_version=str(
                    getattr(self.bundle, "kernel_version", "?")
                ),
            )

        t0 = time.perf_counter()
        seeds = [(self.base_seed + i) % (2**62) for i in range(len(genomes))]
        if screen.enabled and screen.last_predictions:
            predictions = screen.last_predictions
            quality = predicted_quality(
                self.intent, predictions, survivors, rankable=screen.rankable()
            )
            # a soft failure class may never discard, but ignoring it would waste real signal:
            # it lowers a candidate's place in the queue instead
            quality = _demote_likely_failures(quality, screen, rows, survivors)
            cells = morphology_cells(predictions, survivors, genomes=genomes)
            picked = shortlist(quality, cells, [seeds[i] for i in survivors],
                               self.budget.initial())
            chosen = [survivors[p] for p in picked]
        else:  # no surrogates: the first slice of the Sobol sequence, which is already spread
            chosen = survivors[: self.budget.initial()]
        # the intent exactly as briefed is always built, and always first: it is the option a
        # designer compares everything else against, and the screen may not take it away
        chosen = [0, *(i for i in chosen if i != 0)][: max(1, self.budget.initial())]
        stages.append(
            StageCount("shortlist", len(survivors), len(chosen), time.perf_counter() - t0,
                       "surrogate quality, spread across morphology cells")
        )

        t0 = time.perf_counter()
        candidates: list[Candidate] = []
        variants: dict[str, dict[str, Any]] = {}
        for order, index in enumerate(chosen):
            candidate = Candidate(
                index=order,
                seed=seeds[index],
                genome={k: round(float(v), 4) for k, v in sorted(genomes[index].items())},
                origin="explore",
                label="As briefed" if index == 0 else f"Option {order + 1}",
            )
            variant = realise(candidate)
            candidate.variant_id = variant["id"]
            variants[variant["id"]] = variant
            if score is not None:  # breeding needs measured objectives, so score as we build
                score(candidate, variant)
            candidates.append(candidate)
        stages.append(
            StageCount("kernel", len(chosen), len(candidates), time.perf_counter() - t0,
                       "the kernel builds and checks; nothing here comes from a model")
        )

        t0 = time.perf_counter()
        bred = self._improve(candidates, variants, realise, score)
        candidates.extend(bred)
        stages.append(
            StageCount("improve", len(candidates) - len(bred), len(bred),
                       time.perf_counter() - t0,
                       "children bred from what the kernel measured, not from what a model guessed")
        )

        t0 = time.perf_counter()
        ranked = sorted(candidates, key=lambda c: (_measured_rank(variants[c.variant_id or ""]),
                                                   c.seed))
        full = ranked[: self.budget.to_full]
        for candidate in full:
            if score is not None and candidate.scored is None:
                score(candidate, variants[candidate.variant_id or ""])
        stages.append(
            StageCount("full", len(candidates), len(full), time.perf_counter() - t0,
                       "precedent library, context fit and ranking for the best measured designs")
        )

        t0 = time.perf_counter()
        pool = [c for c in full if c.scored is not None] or full
        for front in non_dominated_sort(pool):
            crowding_distance(front)
        finalists = environmental_selection(pool, self.budget.finalists)
        finalists, swaps = enforce_spread(list(finalists), pool, variants)
        finalise(finalists, variants)
        # Gallery order is the product's own, not NSGA-II's internal one: compliant first, then
        # fewer violations, then the higher overall score, then the seed (``Candidate.key``, which
        # is ``scoring.rank_key``). Ordering the finalists by Pareto rank and crowding instead put
        # a different design first from the one the plain search would have shown, which made every
        # "top option" comparison measure the ordering rather than the search.
        finalists.sort(key=Candidate.key)
        notes["diversity_swaps"] = swaps
        stages.append(
            StageCount("select", len(pool), len(finalists), time.perf_counter() - t0,
                       "non-dominated rank and crowding, the morphology guard, gallery order")
        )

        if not keep_geometry:
            keep = {c.variant_id for c in finalists}
            variants = {k: v for k, v in variants.items() if k in keep}
            notes["geometry_kept"] = "finalists only"
        result = SearchResult(finalists=finalists, variants=variants, stages=stages, notes=notes,
                              discards=report)
        notes["spread"] = result.spread()
        return result


    def _improve(
        self,
        candidates: list[Candidate],
        variants: dict[str, dict[str, Any]],
        realise: Callable[[Candidate], dict[str, Any]],
        score: Callable[[Candidate, dict[str, Any]], None] | None,
    ) -> list[Candidate]:
        """Breed children from what the kernel *measured*, using the optimiser's own NSGA-II.

        This is the part the first version of the stack got wrong, and the measurement was
        unambiguous. Replacing NSGA-II's improvement round with surrogate-guided selection cost
        design quality: over ten held-out scenarios at equal kernel budget the FSI hit rate fell
        from 60% to 30%. One round of real crossover and mutation on measured results is worth more
        than any amount of screening, because the kernel's answer is true and the surrogate's is
        0.358 FSI away from it.

        So the screen no longer *replaces* the improvement round; it chooses the starting
        population the round works from. The breeding is the optimiser's, unchanged —
        ``Optimiser.breed`` and ``Optimiser.survive`` — seeded with the candidates the screen picked
        out of a hundred thousand instead of a hypercube of two dozen.
        """
        from pingala_generator.optimiser import Optimiser

        reserve = self.budget.resolved_offspring()
        if reserve <= 0 or self.budget.generations <= 0 or len(candidates) < 2:
            return []
        measured = [c for c in candidates if c.scored is not None]
        if len(measured) < 2:  # nothing scored: score what the kernel built, then breed
            for candidate in candidates:
                if score is not None and candidate.scored is None:
                    score(candidate, variants[candidate.variant_id or ""])
            measured = [c for c in candidates if c.scored is not None]
        if len(measured) < 2:
            return []
        optimiser = Optimiser(
            self.intent,
            self.site,
            max(3, min(50, len(measured))),
            self.base_seed,
            generations=self.budget.generations,
            offspring=reserve,
        )
        optimiser.population = list(measured)
        optimiser._next_index = max(c.index for c in candidates) + 1
        optimiser._generation = 0
        bred: list[Candidate] = []
        while children := optimiser.breed():
            for child in children:
                variant = realise(child)
                child.variant_id = variant["id"]
                variants[variant["id"]] = variant
                if score is not None:
                    score(child, variant)
                bred.append(child)
            optimiser.survive([c for c in children if c.scored is not None])
        return bred


def _measured_rank(variant: Mapping[str, Any]) -> tuple[float, ...]:
    """Order kernel-built candidates by what the kernel measured: compliant first, then overall."""
    report = variant.get("constraint_report") or {}
    scores = variant.get("scores") or {}
    return (
        0.0 if report.get("passed") else 1.0,
        float(len(report.get("violations") or [])),
        -float(scores.get("overall") or 0.0),
    )


__all__ = [
    "CANDIDATES",
    "CELL_BINS",
    "FINALISTS",
    "MAX_CELL_SHARE",
    "TO_FULL",
    "TO_KERNEL",
    "Budget",
    "Screen",
    "SearchResult",
    "SearchStack",
    "StageCount",
    "enforce_spread",
    "morphology_cells",
    "predicted_quality",
    "shortlist",
    "sobol_genomes",
    "spread",
]
