"""Design memory: past designs as vectors, and priors for new briefs + sites (numpy only at query).

Each record is one option of one scenario: a **brief vector** (from the recorded brief reading,
``BriefSignals``), a **context vector** (from the ``SiteContext`` alone: size, shape, code limits,
neighbours in the 60 m surroundings, adjacent roads), the **result form vector** (the precedent
library's 22 form features, re-analysed on the design), the judge scores, the parameters the
option was made with and full provenance (pipeline versions, seeds).

Query: brief + site -> the ``k`` most similar past *scenarios* (standardised, block-weighted
cosine over brief + context vectors, deterministic ties by scenario id) -> their best options by
judge score. :meth:`DesignMemory.predict` blends those options' parameters into one prior
(kernel-weighted by similarity and judge score); :func:`prior_genomes` turns parameters into
optimiser genomes for a given intent (inverse of ``pingala_generator.optimiser.apply_genome``).

Both the R&D reinforcement loop and the product's optional hook (``PINGALA_DESIGN_MEMORY=on``,
``pingala_generator.memory_hook``) use this module, so features are computed from UPS objects
only (the intent's ``brief_reading.signals`` and the ``SiteContext``).

Files (``<dir>``): ``records.parquet`` (the dataset), ``index.npz`` (standardised feature matrix
and the statistics used), ``meta.json`` (feature names, weights, versions).
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

MEMORY_VERSION = "0.1.0"

# ------------------------------------------------------------------------------ brief vector

BRIEF_KEYWORDS: tuple[str, ...] = (
    "medieval",
    "organic",
    "grid",
    "perimeter-block",
    "courtyard",
    "garden-city",
    "high-rise",
    "low-rise",
    "mid-rise",
    "waterfront",
    "market",
    "bazaar",
    "superblock",
    "narrow-lanes",
    "fine-grain",
    "boulevard",
    "plazas",
    "arcade",
    "central-park",
    "tree-lined",
    "shaded",
    "planned",
)
BRIEF_FEATURES: tuple[str, ...] = (
    *(f"kw:{k}" for k in BRIEF_KEYWORDS),
    "density:high",
    "density:medium",
    "density:low",
    "height:high",
    "height:medium",
    "height:low",
    "storeys_max",
    "has_storeys",
    "fsi_target",
    "has_fsi",
    "open_space_share",
    "has_open_space_share",
    "green",
    "car:none",
    "car:limited",
    "car:full",
    "pedestrian_priority",
    "through_traffic",
    "cycling",
    "transit",
    "courtyards",
    "arcades",
    "modern_twist",
    "use:residential",
    "use:commercial",
    "use:mixed",
    "use:civic",
    "attr:water",
    "attr:plaza",
    "attr:transit",
    "attr:landmark",
    "said_nothing",
)


def brief_vector(signals: Mapping[str, Any] | None) -> np.ndarray:
    """Fixed-length vector of a brief reading (``BriefSignals`` JSON; unsaid = 0)."""
    s = dict(signals or {})
    kw = set(s.get("style_keywords") or [])
    uses = set(s.get("uses") or [])
    attractors = set(s.get("attractors") or [])
    values: dict[str, float] = {f"kw:{k}": float(k in kw) for k in BRIEF_KEYWORDS}
    for level in ("high", "medium", "low"):
        values[f"density:{level}"] = float(s.get("density") == level)
        values[f"height:{level}"] = float(s.get("height") == level)
    storeys = s.get("storeys_max")
    values["storeys_max"] = min(1.0, float(storeys) / 30.0) if storeys else 0.0
    values["has_storeys"] = float(bool(storeys))
    fsi = s.get("fsi_target")
    values["fsi_target"] = min(1.0, float(fsi) / 6.0) if fsi else 0.0
    values["has_fsi"] = float(bool(fsi))
    share = s.get("open_space_share")
    values["open_space_share"] = float(share) if share is not None else 0.0
    values["has_open_space_share"] = float(share is not None)
    values["green"] = float(bool(s.get("green")))
    for car in ("none", "limited", "full"):
        values[f"car:{car}"] = float(s.get("car_access") == car)
    for flag in (
        "pedestrian_priority",
        "through_traffic",
        "cycling",
        "transit",
        "courtyards",
        "arcades",
        "modern_twist",
    ):
        values[flag] = float(bool(s.get(flag)))
    for use in ("residential", "commercial", "mixed", "civic"):
        values[f"use:{use}"] = float(use in uses)
    for a in ("water", "plaza", "transit", "landmark"):
        values[f"attr:{a}"] = float(a in attractors)
    said = [k for k in s if k not in ("notes", "language")]
    values["said_nothing"] = float(not said or (said == ["style_keywords"] and not kw))
    return np.array([values[name] for name in BRIEF_FEATURES], dtype=np.float64)


# ------------------------------------------------------------------------------ context vector

CONTEXT_FEATURES: tuple[str, ...] = (
    "log_area_ha",
    "compactness",
    "code:dcpr",
    "fsi_max",
    "has_fsi_max",
    "height_cap",
    "open_space_min",
    "ring_buildings_per_ha",
    "ring_mean_height",
    "ring_height_sd",
    "ring_coverage",
    "roads",
    "widest_road",
)
RING_M = 60.0


def _site_limit(site: Mapping[str, Any], kind: str, pick: Any) -> float | None:
    values = [
        float(c["value"])
        for c in site.get("hard_constraints", [])
        if c.get("kind") == kind and not c.get("depends_on_design")
    ]
    return float(pick(values)) if values else None


def context_vector(site: Mapping[str, Any]) -> np.ndarray:
    """Fixed-length vector of a ``SiteContext`` (boundary, limits, neighbours, adjacent roads)."""
    from shapely.geometry import shape

    boundary = shape(site["boundary"])
    area_ha = boundary.area / 10_000
    ring = boundary.buffer(RING_M).difference(boundary)
    ctx = site.get("context") or {}
    neighbours = ctx.get("neighbours") or []
    fp_area = 0.0
    heights: list[tuple[float, float]] = []
    for n in neighbours:
        fp = shape(n["footprint"])
        a = fp.intersection(ring).area
        if a <= 0:
            continue
        fp_area += a
        heights.append((a, float(n.get("height_m") or 0.0)))
    mean_h = sum(a * h for a, h in heights) / fp_area if fp_area else 0.0
    sd_h = (
        math.sqrt(sum(a * (h - mean_h) ** 2 for a, h in heights) / fp_area) if fp_area else 0.0
    )
    roads = ctx.get("adjacent_roads") or []
    fsi = _site_limit(site, "fsi_max", min)
    cap = (site.get("buildable_envelope") or {}).get("height_cap_m") or _site_limit(
        site, "height_max", min
    )
    values = {
        "log_area_ha": math.log(max(area_ha, 0.1)) / math.log(15.0),
        "compactness": 4 * math.pi * boundary.area / max(boundary.length**2, 1e-9),
        "code:dcpr": float((site.get("code_pack") or {}).get("id") == "dcpr"),
        "fsi_max": min(1.0, (fsi or 0.0) / 5.0),
        "has_fsi_max": float(fsi is not None),
        "height_cap": min(1.0, float(cap or 300.0) / 150.0),
        "open_space_min": float(_site_limit(site, "open_space_min", max) or 0.0),
        "ring_buildings_per_ha": min(2.0, len(heights) / max(ring.area / 10_000, 1e-6) / 40.0),
        "ring_mean_height": min(3.0, mean_h / 30.0),
        "ring_height_sd": min(3.0, sd_h / 15.0),
        "ring_coverage": fp_area / ring.area if ring.area > 0 else 0.0,
        "roads": len(roads) / 8.0,
        "widest_road": min(2.0, max((float(r["width_m"]) for r in roads), default=0.0) / 30.0),
    }
    return np.array([values[name] for name in CONTEXT_FEATURES], dtype=np.float64)


# ------------------------------------------------------------------------------ parameters

#: learned parameters (the optimiser genes' primary targets) and whether they are log-scaled
PARAMS: tuple[tuple[str, str, bool], ...] = (
    ("blocks", "size_max", True),
    ("massing", "height_mean", True),
    ("massing", "ground_coverage", False),
    ("open_space", "ratio", False),
    ("network", "organicness", False),
    ("blocks", "courtyard_presence", False),
    ("massing", "building_depth", True),
    ("blocks", "parcel_frontage", True),
)
PARAM_PATHS: tuple[str, ...] = tuple(f"/{g}/{n}" for g, n, _ in PARAMS)
GENE_OF_PATH: dict[str, str] = {
    "/blocks/size_max": "block_size",
    "/massing/height_mean": "height",
    "/massing/ground_coverage": "coverage",
    "/open_space/ratio": "open_space",
    "/network/organicness": "organicness",
    "/blocks/courtyard_presence": "courtyards",
    "/massing/building_depth": "depth",
    "/blocks/parcel_frontage": "plot_width",
}


def param_value(intent: Mapping[str, Any], path: str) -> float | None:
    _, group, name = path.split("/")
    node = (intent.get(group) or {}).get(name)
    if isinstance(node, Mapping) and isinstance(node.get("value"), int | float):
        return float(node["value"])
    return None


def effective_params(intent: Mapping[str, Any], changed: Mapping[str, float]) -> dict[str, float]:
    """Absolute values of the learned parameters for an option (changed by genome, else intent)."""
    out: dict[str, float] = {}
    for path in PARAM_PATHS:
        value = changed.get(path, param_value(intent, path))
        if value is not None:
            out[path] = float(value)
    return out


def _encode(path: str, value: float) -> float:
    log = next(lg for g, n, lg in PARAMS if f"/{g}/{n}" == path)
    return math.log(max(value, 1e-6)) if log else value


def _decode(path: str, value: float) -> float:
    log = next(lg for g, n, lg in PARAMS if f"/{g}/{n}" == path)
    return math.exp(value) if log else value


def genome_for(intent: Mapping[str, Any], params: Mapping[str, float]) -> dict[str, float]:
    """The optimiser genome (u in [0, 1] per active gene) that moves ``intent`` towards
    ``params`` as far as the gene's range allows (inverse of ``Gene.amount``)."""
    from pingala_generator.optimiser import CENTRE, GENE_BY_NAME, active_genes

    genome: dict[str, float] = {}
    active = {g.name for g in active_genes(dict(intent))}
    for path, target in sorted(params.items()):
        name = GENE_OF_PATH.get(path)
        if name is None or name not in active:
            continue
        gene = GENE_BY_NAME[name]
        current = param_value(intent, path)
        if current is None:
            continue
        if gene.mode == "factor":
            if current <= 0:
                continue
            amount = target / current
            centre = 1.0
        else:
            amount = target - current
            centre = 0.0
        if amount <= centre:
            span = centre - gene.low
            u = CENTRE * (1 - (centre - amount) / span) if span > 0 else CENTRE
        else:
            span = gene.high - centre
            u = CENTRE + (1 - CENTRE) * (amount - centre) / span if span > 0 else CENTRE
        genome[name] = round(min(1.0, max(0.0, u)), 4)
    for name in sorted(active - set(genome)):
        genome[name] = CENTRE
    return dict(sorted(genome.items()))


# ------------------------------------------------------------------------------ the memory

#: weights of the two feature blocks in the similarity (the brief says more than the site)
BLOCK_WEIGHTS = {"brief": 1.0, "context": 0.6}
STD_FLOOR = 0.05


@dataclass(frozen=True)
class Hit:
    scenario_id: str
    similarity: float
    option: dict[str, Any]


@dataclass(frozen=True)
class Prior:
    """A predicted parameter set with its confidence and the past designs it came from."""

    params: dict[str, float]
    confidence: float
    sources: tuple[Hit, ...]


class DesignMemory:
    """Scenario-level kNN over brief + context vectors; options carry params and judge scores."""

    def __init__(
        self,
        brief: np.ndarray,
        context: np.ndarray,
        scenario_ids: Sequence[str],
        options: Sequence[Sequence[dict[str, Any]]],
    ) -> None:
        if len(brief) != len(scenario_ids) or len(context) != len(scenario_ids):
            raise ValueError("one brief and one context vector per scenario")
        self.scenario_ids = list(scenario_ids)
        self.options = [list(o) for o in options]
        nb, nc = len(BRIEF_FEATURES), len(CONTEXT_FEATURES)
        brief = np.asarray(brief, dtype=np.float64).reshape(len(self.scenario_ids), nb)
        context = np.asarray(context, dtype=np.float64).reshape(len(self.scenario_ids), nc)
        raw = np.hstack([brief, context])
        self.mean = raw.mean(axis=0) if len(raw) else np.zeros(nb + nc)
        self.std = np.maximum(raw.std(axis=0), STD_FLOOR) if len(raw) else np.ones(nb + nc)
        self.weights = np.concatenate(
            [
                np.full(nb, BLOCK_WEIGHTS["brief"] / math.sqrt(nb)),
                np.full(nc, BLOCK_WEIGHTS["context"] / math.sqrt(nc)),
            ]
        )
        self.matrix = self._embed(raw) if len(raw) else raw

    def __len__(self) -> int:
        return len(self.scenario_ids)

    def _embed(self, raw: np.ndarray) -> np.ndarray:
        z = (raw - self.mean) / self.std * self.weights
        norm = np.linalg.norm(z, axis=-1, keepdims=True)
        return z / np.maximum(norm, 1e-9)

    def embed(self, brief: np.ndarray, context: np.ndarray) -> np.ndarray:
        return self._embed(np.concatenate([brief, context])[None, :])[0]

    def query(
        self,
        brief: np.ndarray,
        context: np.ndarray,
        k: int = 8,
        *,
        exclude: set[str] | None = None,
    ) -> list[tuple[str, float, list[dict[str, Any]]]]:
        """The ``k`` most similar scenarios: ``(scenario_id, cosine, options best first)``."""
        if not len(self):
            return []
        sims = self.matrix @ self.embed(brief, context)
        order = sorted(
            range(len(sims)), key=lambda i: (-round(float(sims[i]), 9), self.scenario_ids[i])
        )
        out = []
        for i in order:
            sid = self.scenario_ids[i]
            if exclude and sid in exclude:
                continue
            best = sorted(
                self.options[i],
                key=lambda o: (-float(o.get("gated_total", 0.0)), str(o.get("variant_id", ""))),
            )
            out.append((sid, float(sims[i]), best))
            if len(out) == k:
                break
        return out

    def best(
        self, brief: np.ndarray, context: np.ndarray, k: int = 3, *, per_scenario: int = 1
    ) -> list[Hit]:
        """Best past options for this brief + site (the query API)."""
        hits = []
        for sid, sim, options in self.query(brief, context, k=k):
            hits.extend(Hit(sid, sim, o) for o in options[:per_scenario])
        return hits

    def predict(
        self,
        brief: np.ndarray,
        context: np.ndarray,
        k: int = 8,
        *,
        per_scenario: int = 2,
        min_total: float = 0.0,
        exclude: set[str] | None = None,
    ) -> Prior | None:
        """Kernel-weighted blend of the neighbours' best options' parameters (log-scale where
        the parameter is multiplicative). Confidence = mean cosine of the neighbours used."""
        found = self.query(brief, context, k=k, exclude=exclude)
        rows: list[tuple[float, Hit]] = []
        for sid, sim, options in found:
            for o in options[:per_scenario]:
                total = float(o.get("gated_total", 0.0))
                if total <= min_total or not o.get("params"):
                    continue
                w = max(sim, 0.0) ** 2 * total
                if w > 0:
                    rows.append((w, Hit(sid, sim, o)))
        if not rows:
            return None
        params: dict[str, float] = {}
        for path in PARAM_PATHS:
            pairs = [(w, h.option["params"][path]) for w, h in rows if path in h.option["params"]]
            if not pairs:
                continue
            total_w = sum(w for w, _ in pairs)
            enc = sum(w * _encode(path, float(v)) for w, v in pairs) / total_w
            params[path] = round(_decode(path, enc), 4)
        sims = [h.similarity for _, h in rows]
        confidence = max(0.0, min(1.0, float(np.mean(sims))))
        rows.sort(key=lambda r: (-r[0], r[1].scenario_id))
        return Prior(params, round(confidence, 4), tuple(h for _, h in rows))

    # -- persistence --------------------------------------------------------------------------

    @classmethod
    def from_records(
        cls, records: Sequence[Mapping[str, Any]], *, splits: Sequence[str] = ("train",)
    ) -> DesignMemory:
        """Group option records by scenario (only the given splits)."""
        by: dict[str, list[Mapping[str, Any]]] = {}
        for r in records:
            if r.get("split", "train") in splits:
                by.setdefault(str(r["scenario_id"]), []).append(r)
        ids = sorted(by)
        brief = np.array([by[s][0]["brief_vec"] for s in ids], dtype=np.float64).reshape(
            len(ids), len(BRIEF_FEATURES)
        )
        context = np.array([by[s][0]["context_vec"] for s in ids], dtype=np.float64).reshape(
            len(ids), len(CONTEXT_FEATURES)
        )
        options = [
            [
                {
                    "variant_id": o.get("variant_id"),
                    "gated_total": float(o.get("gated_total", 0.0)),
                    "params": _params_of(o),
                    "genome": _json_of(o.get("genome")),
                    "run_key": o.get("run_key"),
                }
                for o in by[s]
            ]
            for s in ids
        ]
        return cls(brief, context, ids, options)

    @classmethod
    def load(cls, directory: Path, *, splits: Sequence[str] = ("train",)) -> DesignMemory:
        import pyarrow.parquet as pq

        table = pq.read_table(directory / "records.parquet")
        return cls.from_records(table.to_pylist(), splits=splits)


def _json_of(value: Any) -> Any:
    if isinstance(value, str):
        try:
            return json.loads(value)
        except ValueError:
            return value
    return value


def _params_of(record: Mapping[str, Any]) -> dict[str, float]:
    params = _json_of(record.get("params")) or {}
    return {k: float(v) for k, v in params.items() if isinstance(v, int | float)}


def prior_genomes(
    intent: Mapping[str, Any], prior: Prior | None, *, limit: int = 3
) -> list[dict[str, float]]:
    """Genomes for the optimiser's first population: the blended prior, then the parameters of
    the best single past designs (deduplicated, at most ``limit``)."""
    if prior is None or limit <= 0:
        return []
    genomes: list[dict[str, float]] = []
    candidates = [prior.params, *(h.option["params"] for h in prior.sources)]
    for params in candidates:
        genome = genome_for(intent, params)
        if genome and genome not in genomes and any(v != 0.5 for v in genome.values()):
            genomes.append(genome)
        if len(genomes) == limit:
            break
    return genomes


def priors_for(
    intent: Mapping[str, Any],
    site: Mapping[str, Any],
    *,
    memory_dir: Path,
    limit: int = 3,
) -> list[dict[str, float]]:
    """Product hook entry point: genomes from the design memory for this intent + site."""
    memory = _cached_memory(str(memory_dir))
    if memory is None or not len(memory):
        return []
    signals = (intent.get("brief_reading") or {}).get("signals") or {}
    prior = memory.predict(brief_vector(signals), context_vector(site))
    return prior_genomes(intent, prior, limit=limit)


_CACHE: dict[str, tuple[float, DesignMemory | None]] = {}


def _cached_memory(directory: str) -> DesignMemory | None:
    path = Path(directory) / "records.parquet"
    try:
        stamp = path.stat().st_mtime
    except OSError:
        return None
    cached = _CACHE.get(directory)
    if cached is None or cached[0] != stamp:
        _CACHE[directory] = (stamp, DesignMemory.load(Path(directory)))
    return _CACHE[directory][1]


__all__ = [
    "BRIEF_FEATURES",
    "CONTEXT_FEATURES",
    "MEMORY_VERSION",
    "PARAMS",
    "PARAM_PATHS",
    "DesignMemory",
    "Hit",
    "Prior",
    "brief_vector",
    "context_vector",
    "effective_params",
    "genome_for",
    "param_value",
    "prior_genomes",
    "priors_for",
]
