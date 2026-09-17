"""PLACEHOLDER synthetic vectors for the seed library (vectors_provenance = "synthetic-seed").

These are NOT measurements. They are derived deterministically from a sample's style/era tags via
small hand-written priors plus a stable per-sample jitter, so that search and blending behave
plausibly before M1-M3 run on real tiles. Every FormVector feature is flagged estimated and every
FeelVector carries a low confidence and ``perception_model = "synthetic-seed"``.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable, Mapping
from typing import Any, Final

from pingala_analysis import CATALOGUE_VERSION, FEATURE_INDEX, FEATURE_INDEX_VERSION
from pingala_schema import validate

from pingala_knowledge.embedding import FEEL_KEYS

SYNTHETIC_PROVENANCE: Final = "synthetic-seed"
SYNTHETIC_FEEL_CONFIDENCE = 0.3
SCHEMA_VERSION = "1.0.0"

FEEL_PRIORS: dict[str, dict[str, float]] = {
    "organic": {"complexity": 0.2, "enclosure": 0.15, "legibility": -0.15, "human_scale": 0.1},
    "narrow-lanes": {"enclosure": 0.2, "human_scale": 0.15, "transparency": -0.05},
    "dead-end-lanes": {"legibility": -0.15, "safety": 0.05, "enclosure": 0.1},
    "grid": {"legibility": 0.25, "complexity": -0.1},
    "courtyard": {"enclosure": 0.1, "safety": 0.05},
    "fine-grain": {"human_scale": 0.2, "complexity": 0.1, "liveliness": 0.1},
    "market": {"liveliness": 0.25, "complexity": 0.1, "transparency": 0.1},
    "bazaar": {"liveliness": 0.2, "transparency": 0.1},
    "superblock": {"human_scale": -0.2, "enclosure": -0.2, "liveliness": -0.15, "legibility": 0.1},
    "modernist": {"complexity": -0.15, "human_scale": -0.1},
    "boulevard": {"legibility": 0.15, "imageability": 0.15, "enclosure": -0.05},
    "waterfront": {"imageability": 0.25, "transparency": 0.1},
    "ghat": {"imageability": 0.2, "liveliness": 0.1},
    "canal": {"imageability": 0.2, "legibility": 0.1},
    "arcade": {"transparency": 0.1, "liveliness": 0.1, "human_scale": 0.1},
    "shophouse": {"transparency": 0.15, "liveliness": 0.15, "human_scale": 0.1},
    "perimeter-block": {"enclosure": 0.15, "legibility": 0.1},
    "hill-town": {"imageability": 0.15, "complexity": 0.15},
    "religious-core": {"imageability": 0.15},
    "squares": {"legibility": 0.1, "liveliness": 0.1, "imageability": 0.1},
    "plazas": {"legibility": 0.1, "liveliness": 0.1},
    "garden-city": {"safety": 0.1, "enclosure": -0.15, "liveliness": -0.05},
    "trees": {"safety": 0.05, "human_scale": 0.05},
    "high-density": {"liveliness": 0.1, "enclosure": 0.1, "safety": -0.05},
    "low-rise": {"human_scale": 0.15},
    "mid-rise": {"enclosure": 0.1},
    "high-rise": {"human_scale": -0.2, "imageability": 0.05},
    "pedestrian": {"safety": 0.1, "human_scale": 0.1},
    "car-free": {"safety": 0.1, "human_scale": 0.1},
    "fortified": {"imageability": 0.1},
}

FORM_PRIORS: dict[str, dict[str, float]] = {
    "organic": {
        "form.network.orientation_entropy": 0.35,
        "form.block.shape_compactness": -0.15,
        "form.network.intersection_density": 0.2,
        "form.street.median_width": -0.2,
    },
    "grid": {"form.network.orientation_entropy": -0.3, "form.block.shape_compactness": 0.2},
    "narrow-lanes": {
        "form.street.median_width": -0.3,
        "form.street.hw_ratio": 0.25,
        "form.street.width_distribution[0-4]": 0.4,
        "form.street.width_distribution[4-6]": 0.3,
    },
    "fine-grain": {"form.block.mean_area": -0.25, "form.network.intersection_density": 0.2},
    "superblock": {
        "form.block.mean_area": 0.35,
        "form.network.intersection_density": -0.3,
        "form.street.median_width": 0.3,
        "form.street.width_distribution[20-30]": 0.4,
    },
    "coarse-grain": {"form.block.mean_area": 0.25},
    "courtyard": {"form.building.coverage": 0.15, "form.open_space.ratio": -0.05},
    "high-density": {"form.building.coverage": 0.2, "form.fsi": 0.2},
    "low-rise": {"form.height.mean": -0.25, "form.height.max": -0.2, "form.street.hw_ratio": -0.1},
    "mid-rise": {"form.height.mean": 0.1, "form.street.hw_ratio": 0.1},
    "high-rise": {"form.height.mean": 0.35, "form.height.max": 0.35, "form.height.std": 0.3},
    "boulevard": {"form.street.median_width": 0.2, "form.street.width_distribution[30-45]": 0.3},
    "garden-city": {"form.open_space.ratio": 0.3, "form.building.coverage": -0.2},
    "trees": {"form.open_space.ratio": 0.05},
    "waterfront": {"form.open_space.ratio": 0.15},
    "perimeter-block": {
        "form.building.coverage": 0.1,
        "form.street.hw_ratio": 0.1,
        "form.block.shape_compactness": 0.15,
    },
    "hill-town": {"form.network.orientation_entropy": 0.2, "form.height.std": 0.1},
    "squares": {"form.open_space.ratio": 0.1},
    "plazas": {"form.open_space.ratio": 0.1},
}

_WIDTH_BIN_BASE = (0.05, 0.1, 0.2, 0.2, 0.15, 0.1, 0.1, 0.05, 0.03, 0.02)


def _jitter(label: str, amplitude: float) -> float:
    """Stable value in [-amplitude, amplitude] from a label."""
    n = int.from_bytes(hashlib.blake2b(label.encode("utf-8"), digest_size=8).digest(), "big")
    return (n / 2**64 * 2.0 - 1.0) * amplitude


def _clip(x: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return min(hi, max(lo, x))


def synthetic_feel_scores(key: str, tags: Iterable[str]) -> dict[str, float]:
    tag_list = sorted(set(tags))
    scores = {k: 0.5 + _jitter(f"feel:{key}:{k}", 0.03) for k in FEEL_KEYS}
    for tag in tag_list:
        for dim, delta in FEEL_PRIORS.get(tag, {}).items():
            scores[dim] += delta
    return {k: round(_clip(v, 0.05, 0.95), 4) for k, v in scores.items()}


def synthetic_form_features(key: str, tags: Iterable[str]) -> list[float]:
    tag_list = sorted(set(tags))
    values = {name: 0.5 + _jitter(f"form:{key}:{name}", 0.08) for name in FEATURE_INDEX}
    bin_names = [n for n in FEATURE_INDEX if n.startswith("form.street.width_distribution[")]
    for name, base in zip(bin_names, _WIDTH_BIN_BASE, strict=True):
        values[name] = base
    for tag in tag_list:
        for name, delta in FORM_PRIORS.get(tag, {}).items():
            values[name] += delta
    bins = [max(0.0, values[n]) for n in bin_names]
    total = sum(bins) or 1.0
    for name, b in zip(bin_names, bins, strict=True):
        values[name] = b / total
    return [round(_clip(values[name]), 6) for name in FEATURE_INDEX]


def synthetic_form_vector(subject_id: str, key: str, tags: Iterable[str]) -> dict[str, Any]:
    features = synthetic_form_features(key, tags)
    fv = {
        "subject_id": subject_id,
        "features": features,
        "feature_index_version": FEATURE_INDEX_VERSION,
        "estimated_mask": [True] * len(features),
        "version_stamp": {"schema": SCHEMA_VERSION, "analysis_catalogue": CATALOGUE_VERSION},
    }
    validate("FormVector", fv)
    return fv


def synthetic_feel_vector(
    subject_id: str, key: str, tags: Iterable[str], description: str
) -> dict[str, Any]:
    fv = {
        "subject_id": subject_id,
        "scores": synthetic_feel_scores(key, tags),
        "description": description,
        "confidence": SYNTHETIC_FEEL_CONFIDENCE,
        "version_stamp": {"schema": SCHEMA_VERSION, "perception_model": SYNTHETIC_PROVENANCE},
    }
    validate("FeelVector", fv)
    return fv


def feel_scores_of(feel: Mapping[str, Any]) -> dict[str, float]:
    """Accept a FeelVector dict or a bare ``{dimension: score}`` mapping."""
    scores = feel.get("scores", feel)
    return {str(k): float(v) for k, v in scores.items()}
