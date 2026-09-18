"""Analysis plugin registry (research R10).

An analysis is a small class declaring its catalogue metadata and a pure ``compute(ctx)``
returning a ``Result``. ``run`` wraps the result into a schema-valid UPS ``MetricValue``;
``catalogue`` lists schema-valid ``Analysis`` entries. The same registry serves M2 (library) and M7
(variant re-analysis).
"""

from __future__ import annotations

import math
from abc import ABC, abstractmethod
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any, ClassVar, Literal

from pingala_schema import validate

from pingala_analysis.context import AnalysisContext

CATALOGUE_VERSION = "0.1.0"

Category = Literal["form", "environment", "spatial", "access", "socioeconomic", "perception"]
OutputKind = Literal["scalar", "distribution", "raster"]
CostClass = Literal["cpu_light", "cpu_heavy", "gpu"]
NormMethod = Literal["minmax", "zscore", "log_minmax", "none"]


@dataclass(frozen=True, slots=True)
class Normalisation:
    method: NormMethod = "none"
    params: tuple[tuple[str, float], ...] = ()

    def as_dict(self) -> dict[str, Any]:
        return {"method": self.method, "params": dict(self.params)}

    def apply(self, value: float) -> float:
        """Map a raw value to [0, 1] (clipped)."""
        p = dict(self.params)
        if self.method == "none":
            out = value
        elif self.method == "minmax":
            out = (value - p["min"]) / (p["max"] - p["min"])
        elif self.method == "log_minmax":
            lo, hi = math.log10(p["min"]), math.log10(p["max"])
            out = (math.log10(max(value, p["min"])) - lo) / (hi - lo)
        else:  # zscore → logistic squashing
            out = 1.0 / (1.0 + math.exp(-(value - p["mean"]) / p["std"]))
        return min(1.0, max(0.0, out))


def minmax(lo: float, hi: float) -> Normalisation:
    return Normalisation("minmax", (("min", lo), ("max", hi)))


def log_minmax(lo: float, hi: float) -> Normalisation:
    return Normalisation("log_minmax", (("min", lo), ("max", hi)))


@dataclass(frozen=True, slots=True)
class Distribution:
    bin_edges: tuple[float, ...]
    counts: tuple[float, ...]

    def __post_init__(self) -> None:
        if len(self.bin_edges) != len(self.counts) + 1:
            raise ValueError("distribution needs len(bin_edges) == len(counts) + 1")


@dataclass(frozen=True, slots=True)
class Result:
    """Output of ``Analysis.compute``. Exactly one of scalar / distribution is set."""

    scalar: float | None = None
    distribution: Distribution | None = None
    estimated: bool = False
    confidence: float = 1.0


class AnalysisError(RuntimeError):
    pass


class Analysis(ABC):
    """Base class for analysis plugins. Subclasses set the ClassVars and implement ``compute``."""

    id: ClassVar[str]
    version: ClassVar[str] = "0.1.0"
    category: ClassVar[Category]
    title: ClassVar[str]
    inputs: ClassVar[tuple[str, ...]]
    output_kind: ClassVar[OutputKind] = "scalar"
    unit: ClassVar[str]
    normalisation: ClassVar[Normalisation] = Normalisation()
    cost_class: ClassVar[CostClass] = "cpu_light"

    @abstractmethod
    def compute(self, ctx: AnalysisContext) -> Result: ...

    @classmethod
    def describe(cls) -> dict[str, Any]:
        return {
            "id": cls.id,
            "version": cls.version,
            "category": cls.category,
            "title": cls.title,
            "inputs": list(cls.inputs),
            "output_kind": cls.output_kind,
            "unit": cls.unit,
            "normalisation": cls.normalisation.as_dict(),
            "cost_class": cls.cost_class,
        }


_REGISTRY: dict[str, Analysis] = {}


def register[T: type[Analysis]](cls: T) -> T:
    """Class decorator: validate catalogue metadata and add one instance to the registry."""
    entry = cls.describe()
    validate("Analysis", entry)
    if cls.id in _REGISTRY and type(_REGISTRY[cls.id]) is not cls:
        raise AnalysisError(f"analysis id already registered: {cls.id}")
    _REGISTRY[cls.id] = cls()
    return cls


def get(analysis_id: str) -> Analysis:
    _ensure_loaded()
    try:
        return _REGISTRY[analysis_id]
    except KeyError as exc:
        raise AnalysisError(f"unknown analysis: {analysis_id}") from exc


def ids() -> list[str]:
    _ensure_loaded()
    return sorted(_REGISTRY)


def analysis_versions(analysis_ids: Iterable[str] | None = None) -> dict[str, str]:
    """``{analysis_id: version}`` from the registry (UPS ``AnalysisVersions``, RFC-0005), sorted."""
    selected = sorted(analysis_ids) if analysis_ids is not None else ids()
    return {i: get(i).version for i in selected}


def catalogue() -> list[dict[str, Any]]:
    """All registered analyses as schema-valid UPS ``Analysis`` dicts, sorted by id."""
    return [_REGISTRY[i].describe() for i in ids()]


def to_metric_value(analysis: Analysis, subject_id: str, result: Result) -> dict[str, Any]:
    mv: dict[str, Any] = {
        "subject_id": subject_id,
        "analysis_id": analysis.id,
        "analysis_version": analysis.version,
        "estimated": bool(result.estimated),
        "confidence": round(min(1.0, max(0.0, result.confidence)), 6),
    }
    if analysis.output_kind == "scalar":
        if result.scalar is None or not math.isfinite(result.scalar):
            raise AnalysisError(f"{analysis.id} returned no finite scalar")
        mv["scalar"] = round(float(result.scalar), 9)
    elif analysis.output_kind == "distribution":
        if result.distribution is None:
            raise AnalysisError(f"{analysis.id} returned no distribution")
        mv["distribution"] = {
            "bin_edges": [float(e) for e in result.distribution.bin_edges],
            "counts": [round(float(c), 9) for c in result.distribution.counts],
        }
    else:
        raise AnalysisError(f"{analysis.id}: raster outputs are not produced in-process")
    validate("MetricValue", mv)
    return mv


def run(analysis_id: str, ctx: AnalysisContext) -> dict[str, Any]:
    """Run one analysis on a context and return a validated UPS ``MetricValue``."""
    analysis = get(analysis_id)
    return to_metric_value(analysis, ctx.subject_id, analysis.compute(ctx))


def run_many(
    ctx: AnalysisContext, analysis_ids: Iterable[str] | None = None
) -> dict[str, dict[str, Any]]:
    """Run several analyses (default: all, sorted by id). Returns ``{analysis_id: MetricValue}``."""
    selected: Sequence[str] = sorted(analysis_ids) if analysis_ids is not None else ids()
    return {i: run(i, ctx) for i in selected}


def _ensure_loaded() -> None:
    # Importing the plugin packages registers their analyses.
    import pingala_analysis.form  # noqa: F401
