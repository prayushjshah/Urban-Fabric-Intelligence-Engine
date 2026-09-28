"""Deterministic DesignIntent builder: brief + precedents + site data -> UPS DesignIntent (W1).

1. Every number comes from data (``estimate.py``): the ranked precedents' measured metrics, the
   typology profiles and the library's street / open-space layer statistics, with the hierarchy
   precedents -> local -> region -> global. Each value carries ``source: "data"`` provenance with
   a ``data_ref`` (level, datasets, statistic, n; RFC-0014) and a plain-language note that the
   "Why?" explanation reads. There are no archetype presets any more: archetype names survive
   only as labels for data-backed typologies (``estimate.ARCHETYPE_TYPOLOGY``).
2. Explicit brief asks override data (``user`` provenance, the brief author; RFC-0003): storeys,
   FSI, open-space %, car-free, cycling, arcades. Qualitative cues ("green", "big central park",
   "tree-lined", "strict grid", "car-free", "supports car traffic") move a value to a stated
   quantile of the measured library distribution (``estimate.CUE_QUANTILE``), so the number is
   still data; the provenance keeps both the brief note and the ``data_ref``.
3. Hard limits from the site are applied later by ``conflicts.py`` (code caps win).
4. A value no dataset covers at any level (facade, feel, parking supply, ...) is a placeholder
   with ``source: "default"`` and the note "Not considered: no data." (``NO_DATA``).
5. The reading behind the intent is recorded as ``brief_reading`` (RFC-0003); its ``reader`` is
   the same string as ``version_stamp.intent_model``.
6. The ``summary`` headline describes the brief's design intent (``summary.py``); a close lead
   precedent is only named as a source of cues, never pasted in as the design's character.
"""

from __future__ import annotations

import hashlib
import math
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from pingala_knowledge.store import SampleRecord, VectorStore
from pingala_schema import UPS_VERSION, new_id
from pingala_schema.factories import fid

from pingala_intent.density import Density, resolve_density
from pingala_intent.distilled import priors as distilled_priors
from pingala_intent.estimate import (
    CUE_QUANTILE,
    UPPER_HEIGHT,
    DataContext,
    Estimate,
    Estimator,
    choose_typology,
    combined,
    library_records,
    load_profiles,
    locate_site,
    methods_catchment,
    no_data,
    use_estimate,
)
from pingala_intent.layer_stats import LayerStats, load_layer_stats, with_uses
from pingala_intent.precedents import CLOSE_MATCH
from pingala_intent.signals import (
    BriefSignals,
    Confidentiality,
    SignalView,
    reading,
    signal_values,
    stated_height_max,
)
from pingala_intent.summary import compose_summary
from pingala_intent.use_stats import load_use_stats

FLOOR_M = 3.2
#: the lowest building height UPS allows (``DesignIntent.massing.height_*``): no derived height
#: may fall below it, or the intent cannot be written at all
MIN_HEIGHT_M = 3.0
#: RFC-0020: a superblock is 3 x 3 blocks (Barcelona's superilla model: Barcelona Urban Mobility
#: Plan 2013-2018, Agencia d'Ecologia Urbana de Barcelona; about 400 m square), a design rule the
#: brief names, not a measured value
SUPERBLOCK_BLOCKS = 3
#: RFC-0021: share of a named place's built block area one building type must hold before it is
#: reported as that place's building type (see ``Builder._named_place_form``).
NAMED_TYPOLOGY_SHARE = 0.35
SUPERBLOCK_NOTE = (
    "The brief asks for superblocks: groups of 3 x 3 blocks whose interior streets are calmed "
    "(pedestrian priority, no through traffic) and whose perimeter streets carry the traffic, as "
    "in Barcelona's superilles (Urban Mobility Plan 2013-2018)."
)
KERNEL_CHOOSES: dict[str, Any] = {
    "source": "default",
    "note": "Pingala chooses per plot where the local code permits more floor area.",
}
LEVELS = ("arterial", "collector", "local", "lane", "pedestrian")
LEVEL_LABEL = {
    "arterial": "Arterial right-of-way",
    "collector": "Collector right-of-way",
    "local": "Local street right-of-way",
    "lane": "Lane right-of-way",
    "pedestrian": "Pedestrian street width",
}

#: Placeholders used ONLY where no dataset covers a value at any level. Each one is written with
#: ``source: "default"`` and "Not considered: no data." plus why. They are the kernel's own
#: fallbacks where it has one (``pval(..., default)``), otherwise a neutral middle value.
NO_DATA: dict[str, Any] = {
    "fsi_target": 1.5,
    "ground_coverage": 0.5,
    "height_mean": 12.0,
    "height_max": 20.0,
    "height_min": 6.0,
    "height_variance": 3.0,
    "building_depth": 14.0,
    "row": {"arterial": 24.0, "collector": 15.0, "local": 9.0, "lane": 5.0, "pedestrian": 4.0},
    "split": {"arterial": 0.65, "collector": 0.6, "local": 0.5},
    "intersection_spacing": 100.0,
    "block_perimeter_max": 400.0,
    "organicness": 0.3,
    "shape_irregularity": 0.3,
    "size_min": 2500.0,
    "size_max": 8000.0,
    "parcel_frontage": 10.0,
    "parcel_depth": 22.0,
    "courtyard_presence": 0.3,
    "open_space_ratio": 0.12,
    "tree_cover_target": 0.15,
    "wall_continuity": 0.8,
    "setback": 0.0,
    "hw_ratio": 1.0,
    "hierarchy_levels": 4,
    "pedestrian_only_share": 0.2,
    "one_way_ratio": 0.3,
    # never measured in our data (W2 wires or hides them)
    "parking_ratio": 1.0,
    "parking_mix": {"on_street": 0.1, "podium": 0.3, "basement": 0.6},
    "connectivity_index": 0.75,
    "dead_end_ratio": 0.1,
    "active_frontage_share": 0.5,
    "attractor_radius": 120.0,
    "attractor_transit_radius": 150.0,
    "wwr": {"wwr_ground": 0.5, "wwr_middle": 0.3, "wwr_top": 0.3},
    "bay_width": 4.5,
    "feel": 0.5,
}
FEEL_KEYS = ("enclosure", "complexity", "legibility", "human_scale", "transparency", "liveliness")

ARCHETYPE_TAGS: list[tuple[str, set[str]]] = [
    (
        "courtyard_cluster",
        {"pol", "hutong", "siheyuan", "courtyard", "haveli", "wada", "medina", "souk"},
    ),
    (
        "organic",
        {
            "medieval",
            "organic",
            "narrow-lanes",
            "hill-town",
            "peth",
            "stone-town",
            "laneways",
            "dead-end-lanes",
            "steep-streets",
        },
    ),
    (
        "perimeter_grid",
        {"perimeter-block", "chamfered", "grid", "boulevard", "planned", "row-house", "canal"},
    ),
    ("garden_city", {"garden-city", "modernist", "superblock", "sector", "coarse-grain"}),
    (
        "dense_mixed",
        {
            "bazaar",
            "market",
            "shophouse",
            "five-foot-way",
            "shopfronts",
            "high-density",
            "mixed-use",
            "arcade",
            "chawl",
            "katra",
            "tube-house",
        },
    ),
]


def archetype_for(tags: list[str] | tuple[str, ...]) -> str:
    """A fabric *label* from style tags (R&D library labelling; ``estimate.ARCHETYPE_TYPOLOGY``
    maps labels to data-backed typologies). Never a source of numbers."""
    scores = {name: len(set(tags) & members) for name, members in ARCHETYPE_TAGS}
    best = max(ARCHETYPE_TAGS, key=lambda item: (scores[item[0]], -ARCHETYPE_TAGS.index(item)))
    return best[0] if scores[best[0]] else "dense_mixed"


@dataclass(frozen=True)
class Precedent:
    sample_id: str
    name: str
    similarity: float
    weight: float
    style_tags: tuple[str, ...]
    #: the library record (with its measured metrics); looked up in the store when absent
    record: SampleRecord | None = None


def normalise_weights(matches: list[Precedent]) -> list[Precedent]:
    total = sum(max(m.similarity, 1e-6) for m in matches)
    raw = [round(max(m.similarity, 1e-6) / total, 4) for m in matches]
    raw[0] = round(raw[0] + (1.0 - sum(raw)), 4)  # exact sum to 1 for provenance invariant
    return [replace(m, weight=w) for m, w in zip(matches, raw, strict=True)]


# ------------------------------------------------------------------------------ data loading

_CACHE: dict[tuple[str, str, float], Any] = {}


def _cached(kind: str, path: Path, load: Callable[[], Any]) -> Any:
    try:
        stamp = path.stat().st_mtime
    except OSError:
        stamp = -1.0
    key = (kind, str(path), stamp)
    if key not in _CACHE:
        for old in [k for k in _CACHE if k[:2] == key[:2]]:
            del _CACHE[old]
        _CACHE[key] = load()
    return _CACHE[key]


def default_layer_stats() -> LayerStats:
    """``<LIBRARY_DIR>/layer_stats.json`` (built from the layers once when missing or stale,
    unless ``PINGALA_LAYER_STATS_AUTOBUILD=0``)."""
    import os

    from pingala_knowledge.analysed import default_library_dir

    lib = default_library_dir()
    build = os.environ.get("PINGALA_LAYER_STATS_AUTOBUILD", "1") != "0"
    stats: LayerStats = load_layer_stats(lib, build=build)
    return with_uses(stats, load_use_stats(lib, build=build))


def default_profiles() -> list[dict[str, Any]]:
    from pingala_typology.store import default_root

    root = default_root()
    profiles: list[dict[str, Any]] = _cached(
        "profiles", root / "profiles.jsonl", lambda: load_profiles(root)
    )
    return profiles


def data_context(
    precedents: list[Precedent],
    signals: BriefSignals,
    *,
    store: VectorStore | None = None,
    brief_text: str = "",
    site_context: Mapping[str, Any] | None = None,
    layers: LayerStats | None = None,
    profiles: list[dict[str, Any]] | None = None,
) -> DataContext:
    """Everything the estimator reads: ranked precedent records, the library, layer statistics,
    typology profiles, where the site is and the matched typology."""
    if store is None:
        from pingala_intent.app import knowledge_store

        store = knowledge_store()
    records: list[tuple[SampleRecord, float]] = []
    for p in precedents:
        record = p.record or store.get(p.sample_id)
        if record is not None:
            records.append((record, p.weight))
    layers = default_layer_stats() if layers is None else layers
    profiles = default_profiles() if profiles is None else profiles
    library = library_records(store)
    site = locate_site(site_context, layers)
    # the places comparable with this brief and site: context, then the brief's own form
    # (``retrieval.py``). Statistics come from these before any global quantile.
    from pingala_intent import retrieval
    from pingala_intent.precedents import query_text

    texts: Mapping[str, float] = {}
    if library:
        try:
            from pingala_knowledge.embedding import text_embedding

            texts = store.similarities(
                "text", text_embedding(query_text(brief_text, signals), True), [r.id for r in library]
            )
        except (AttributeError, KeyError, ValueError):  # a store without text vectors
            texts = {}
    pool = retrieval.comparables(library, signals, brief_text, site, texts=texts)
    named = False
    if library:
        from pingala_intent import places

        view = SignalView(signals)
        found = places.names_in(brief_text, library, view.precedent_places or [])
        named = bool(found) and places.resolve(found, library, signals, brief_text) is not None
    # the typology is chosen in ``Builder.build`` once the data-derived massing is known
    return DataContext(
        precedents=records,
        library=library,
        layers=layers,
        profiles=profiles,
        site=site,
        comparables=pool,
        named_place=named,
    )


def _clamp(value: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, value))


def _organicness(entropy: float) -> float:
    """Street orientation entropy -> organicness (the ranking's own mapping, ``sample_form``)."""
    return _clamp((entropy - 0.35) / 0.6, 0.0, 1.0)


def _spacing(density: float) -> float:
    """Intersections per km² -> mean spacing (m) on an equivalent square grid."""
    if density <= 0:
        raise ValueError("no intersections")
    return 1000.0 / math.sqrt(density)


SQUARE_COMPACTNESS = math.pi / 4  # isoperimetric quotient of a square block


def _irregularity(compactness: float) -> float:
    return _clamp(1.0 - compactness / SQUARE_COMPACTNESS, 0.0, 1.0)


class Builder:
    def __init__(
        self,
        precedents: list[Precedent],
        signals: BriefSignals,
        user_id: str | None,
        *,
        data: DataContext | None = None,
        store: VectorStore | None = None,
        brief_text: str = "",
        site_context: Mapping[str, Any] | None = None,
        seed: int | None = None,
    ) -> None:
        self.precedents = precedents
        self.brief_signals = signals
        self.signals = SignalView(signals)
        self.user_id = user_id or fid("user:brief-author")
        self.data = data or data_context(
            precedents, signals, store=store, brief_text=brief_text, site_context=site_context
        )
        self.seed = seed
        self.brief_text = brief_text
        self.site_context = site_context
        self.est = Estimator(self.data)
        #: how the FSI target was found (RFC-0018), set by ``build``
        self.density: Density | None = None

    # provenance ---------------------------------------------------------------------------
    def user_prov(self, note: str, data: Estimate | None = None) -> dict[str, Any]:
        prov: dict[str, Any] = {
            "source": "user",
            "user_ref": {"user_id": self.user_id},
            "note": note,
        }
        if data is not None:  # the brief's cue, measured by the data (RFC-0014)
            prov["data_ref"] = data.data_ref()
            prov["note"] = f"{note} {data.note}"
        return prov

    def pn(self, value: float, unit: str, prov: dict[str, Any], digits: int = 2) -> dict[str, Any]:
        return {
            "value": round(float(value), digits),
            "unit": unit,
            "provenance": prov,
            "locked": False,
        }

    def pe(self, value: str, prov: dict[str, Any]) -> dict[str, Any]:
        return {"value": value, "provenance": prov, "locked": False}

    @staticmethod
    def cue_quantile(cue: str) -> float:
        """The quantile of the measured distribution a brief cue asks for.

        Which point of the distribution a cue means is a free choice, so a fitted one may replace the
        hand-picked ``CUE_QUANTILE`` entry. Only the *choice* is distilled — the number still comes
        from the measured places, which is why a fitted cue cannot put a value the library never
        measured into a design.
        """
        got = distilled_priors.current().get(f"cue_quantile.{cue}")
        if isinstance(got, int | float) and not isinstance(got, bool) and 0.0 <= float(got) <= 1.0:
            return float(got)
        return CUE_QUANTILE[cue]

    def fallback_enum(self, key: str, default: str,
                      detail: str = "") -> tuple[str, dict[str, Any]]:
        """The label to use when nothing was measured, and where it came from (see
        :meth:`fallback`). Only a value in ``allowed`` for that parameter can come back, because a
        distilled label outside the vocabulary would not validate."""
        priors = distilled_priors.current()
        got = priors.get(key)
        if isinstance(got, str) and got:
            prov = priors.provenance(key)
            prov["note"] = f"{prov['note']} | {priors.why(key)}"
            return got, prov
        return default, no_data(detail)

    def value(
        self,
        key: str,
        est: Estimate | None,
        unit: str,
        lo: float,
        hi: float,
        digits: int = 2,
        *,
        draw: bool = True,
    ) -> tuple[dict[str, Any], float, Estimate | None]:
        """A parameter from an estimate (seeded within its IQR, clamped to the schema range), or —
        when nothing was measured — a distilled prior if one is configured, else its ``NO_DATA``
        placeholder.

        The distilled prior is read **only** on this branch, where ``est is None`` means no
        measurement at any level (RFC-0018). It therefore cannot displace a measured value, a
        precedent or a stated one, and it carries provenance naming the teacher it came from
        (``pingala_intent.distilled.priors``).
        """
        if est is None:
            v, prov = self.fallback(key)
            return self.pn(_clamp(v, lo, hi), unit, prov, digits), _clamp(v, lo, hi), None
        drawn = self.est.draw(est, key) if draw else est
        v = _clamp(drawn.value, lo, hi)
        return self.pn(v, unit, drawn.provenance(), digits), v, drawn

    def fallback(self, key: str) -> tuple[float, dict[str, Any]]:
        """The value to use when nothing was measured, and where it came from.

        A distilled prior wins over the hand-picked ``NO_DATA`` entry, because it was fitted to what
        a frontier model expects rather than chosen by hand; it is still only a prior, and it is
        still marked as one.
        """
        priors = distilled_priors.current()
        if priors.has(key):
            got = priors.get(key)
            if isinstance(got, int | float) and not isinstance(got, bool):
                prov = priors.provenance(key)
                prov["note"] = f"{prov['note']} | {priors.why(key)}"
                return float(got), prov
        fallback = (
            NO_DATA[key] if "/" not in key else NO_DATA[key.split("/")[0]][key.split("/")[1]]
        )
        return float(fallback), no_data()

    # build --------------------------------------------------------------------------------
    def build(
        self,
        *,
        project_id: str,
        brief_id: str,
        site_context_id: str,
        model_id: str,
        filled_by_rules: list[str] | tuple[str, ...] = (),
        confidentiality: Confidentiality = "standard",
        mode: str = "comply",
    ) -> dict[str, Any]:
        """``mode`` (RFC-0018): ``explore`` reports the code as a baseline, ``comply`` makes it
        binding (``conflicts.apply_limits`` reads it from the intent). The product default is
        Explore and is set by the caller (``CreateIntentRequest.mode``, the gateway's project
        mode); this library default stays ``comply`` so internal callers (R&D runs, benchmarks)
        keep today's behaviour unless they opt in."""
        s, E = self.signals, self.est
        self.data.seed = (
            self.seed
            if self.seed is not None
            else int.from_bytes(hashlib.sha256(brief_id.encode()).digest()[:4], "big")
        )
        keywords = set(s.style_keywords)
        # ---- how much is built: the density hierarchy (RFC-0018) -------------------------
        dens = resolve_density(
            E,
            s,
            self.site_context or {},
            mode="comply" if mode == "comply" else "explore",
            restricted=confidentiality == "restricted",
            brief=self.brief_text,
        )
        self.density = dens
        feel = dens.overrides if dens.tier == "tertiary" else {}

        # ---- streets: right-of-way and carriageway per class (layer statistics) ------------
        row: dict[str, dict[str, Any]] = {}
        for lv in LEVELS:
            row[lv], _, _ = self.value(
                f"row/{lv}", E.streets(lv, LEVEL_LABEL[lv], "widths"), "m", 3.0, 60.0, 1
            )
        if s.through_traffic:
            # "supports car traffic": carrying streets at least as wide as the local ones
            for lv in ("arterial", "collector"):
                local = E.streets(lv, LEVEL_LABEL[lv], "widths", skip_precedents=True)
                if local is not None and local.median > row[lv]["value"]:
                    row[lv] = self.pn(
                        _clamp(local.median, 3.0, 60.0),
                        "m",
                        self.user_prov(
                            "The brief asks the district to carry car traffic: as wide as the "
                            "typical local carrying street.",
                            local,
                        ),
                        1,
                    )
        split = {
            lv: self.value(
                f"split/{lv}",
                E.streets(lv, f"{LEVEL_LABEL[lv].split(' right')[0]} carriageway share", "splits"),
                "share",
                0.2,
                1.0,
            )[0]
            for lv in ("arterial", "collector", "local")
        }

        # ---- network form (precedent metrics) ---------------------------------------------
        organicness, org_v, _ = self.value(
            "organicness",
            E.metric(
                "form.network.orientation_entropy",
                "Street pattern (0 grid .. 1 winding, from the measured orientation entropy)",
                transform=_organicness,
            ),
            "share",
            0.0,
            1.0,
        )
        if "orientation_entropy" in feel:
            organicness = self.feel_param(
                feel["orientation_entropy"].mapped(_organicness, feel["orientation_entropy"].note),
                "share",
                0.0,
                1.0,
            )
            org_v = organicness["value"]
        compact_e = E.metric("form.block.shape_compactness", "Block compactness")
        irregularity, _, _ = self.value(
            "shape_irregularity",
            compact_e.mapped(
                _irregularity,
                "Block shape irregularity (1 - measured compactness / a square's): "
                + compact_e.note.split(": ", 1)[1],
            )
            if compact_e
            else None,
            "share",
            0.0,
            1.0,
        )
        if "grid" in keywords:
            grid_org = E.library_quantile(
                "form.network.orientation_entropy",
                "Street pattern",
                self.cue_quantile("grid"),
                transform=_organicness,
            )
            if grid_org is not None and grid_org.value < org_v:
                organicness = self.pn(
                    grid_org.value, "share", self.user_prov("The brief asks for a grid.", grid_org)
                )
            grid_irr = E.library_quantile(
                "form.block.shape_compactness",
                "Block shape irregularity",
                self.cue_quantile("grid"),
                transform=_irregularity,
            )
            if grid_irr is not None and grid_irr.value < irregularity["value"]:
                irregularity = self.pn(
                    grid_irr.value, "share", self.user_prov("The brief asks for a grid.", grid_irr)
                )
        spacing, _, _ = self.value(
            "intersection_spacing",
            E.metric(
                "form.network.intersection_density",
                "Junction spacing (1000 m / sqrt(measured junctions per km²))",
                transform=_spacing,
            ),
            "m",
            20.0,
            400.0,
            0,
        )
        hierarchy, _, _ = self.value(
            "hierarchy_levels",
            E.layer_share(lambda st: st.levels_present(), "Street classes in use"),
            "count",
            1.0,
            5.0,
            0,
        )
        hierarchy["value"] = round(hierarchy["value"])

        # ---- mobility ---------------------------------------------------------------------
        # the share is read off the *fine* network (local streets, lanes and walkways) of each
        # comparable place: that is the part of a measured city a site-sized design builds, and a
        # place that never surveyed its walking network is left out rather than counted as zero
        # (``layer_stats.py``, "measured zero vs not mapped" and "scale").
        ped_e = E.layer_share(
            lambda st: st.share("pedestrian_fine"), "Pedestrian-street share"
        ) or E.layer_share(lambda st: st.share("pedestrian"), "Pedestrian-street share")
        ped, ped_v, _ = self.value("pedestrian_only_share", ped_e, "share", 0.0, 1.0)

        def ped_q(q: float) -> Any:
            """The ``q`` quantile of the comparable measured places, else of the whole library."""
            return E.comparable_stat(
                "Pedestrian-street share", q, getter=lambda st: st.share("pedestrian_fine")
            ) or E.library_quantile(
                None, "Pedestrian-street share", q, getter=lambda st: st.share("pedestrian_fine")
            )
        if s.through_traffic:
            median = ped_q(0.5)
            if median is not None and median.value < ped_v:
                ped = self.pn(
                    median.value,
                    "share",
                    self.user_prov("The brief asks the district to carry car traffic.", median),
                )
        if s.car_access == "none" or s.pedestrian_priority:
            cue = "car-free" if s.car_access == "none" else "pedestrian"
            q = ped_q(self.cue_quantile(cue))
            if q is not None and q.value > ped["value"]:
                ped = self.pn(q.value, "share", self.user_prov("The brief puts people first.", q))
        if s.car_access:
            car = self.pe(s.car_access, self.user_prov("The brief sets how cars use the district."))
        elif ped_e is not None and (typical := ped_q(0.5)) is not None:
            # "limited" means some streets inside are not for cars, "full" means they all are. The
            # split is therefore the *typical* pedestrian share of comparable measured places, not
            # their upper quartile: a district does not have to be in the top quarter of existing
            # fabric before it is true that not every one of its streets carries a car.
            car = self.pe(
                "limited" if ped["value"] >= typical.value else "full",
                ped_e.provenance(
                    "Car access follows the measured pedestrian-street share: "
                    + ped_e.note.split(": ", 1)[1]
                ),
            )
        else:
            car = self.pe(*self.fallback_enum(
                "car_access_level", "full", "How cars use the district is not measured."))
        if "pedestrian_only_share" in feel:
            q = feel["pedestrian_only_share"]
            if q.value > ped["value"] or not (s.car_access == "none" or s.pedestrian_priority):
                ped = self.feel_param(q, "share", 0.0, 1.0)
        one_way, _, _ = self.value(
            "one_way_ratio",
            E.layer_share(lambda st: st.share("oneway"), "One-way street share"),
            "share",
            0.0,
            1.0,
        )
        if s.cycling:
            cycle = self.pe("segregated", self.user_prov("The brief mentions cycling."))
        else:
            cyc = E.layer_share(lambda st: st.share("cycleway"), "Cycle-track share")
            upper = E.library_quantile(
                None, "Cycle-track share", 0.75, getter=lambda st: st.share("cycleway")
            )
            if cyc is not None and upper is not None:
                kind = (
                    "segregated"
                    if cyc.median >= upper.value and cyc.median > 0
                    else "shared"
                    if cyc.median > 0
                    else "none"
                )
                cycle = self.pe(kind, cyc.provenance())
            else:
                cycle = self.pe("shared", no_data("Cycle tracks are not measured here."))
        if s.car_access == "none" and mode == "explore":
            # Explore (RFC-0018): the code's parking minimum is a baseline, not applied
            prov = self.user_prov(
                "The brief keeps cars out: no parking. Explore mode: the code's parking minimum "
                "is reported against the design, not applied."
            )
            parking_ratio = self.pn(0.0, "spaces_per_100m2", prov)
            parking_mix = {
                "on_street": self.pn(0.0, "share", prov),
                "podium": self.pn(0.35, "share", no_data("How parking splits is not measured.")),
                "basement": self.pn(0.65, "share", no_data("How parking splits is not measured.")),
            }
        elif s.car_access == "none":
            # Only the parking the code still requires, underground and in podiums.
            prov = self.user_prov("The brief keeps cars out: only the parking the code requires.")
            # the code's minimum still applies (W2b): no data says how much parking a car-free
            # district needs, so the placeholder stands in for it, off the streets
            parking_ratio = self.pn(
                NO_DATA["parking_ratio"],
                "spaces_per_100m2",
                no_data(
                    "The brief keeps cars out, but the code still asks for parking: this stands "
                    "in for its minimum (e.g. DCPR Table 21 counts spaces per flat, and flat "
                    "sizes are not designed yet); none of it is on the streets."
                ),
            )
            parking_mix = {
                "on_street": self.pn(0.0, "share", prov),
                "podium": self.pn(0.35, "share", no_data("How parking splits is not measured.")),
                "basement": self.pn(0.65, "share", no_data("How parking splits is not measured.")),
            }
        else:
            parking_ratio = self.pn(
                NO_DATA["parking_ratio"],
                "spaces_per_100m2",
                no_data("Parking supply is not measured; the code minimum applies."),
            )
            parking_mix = {
                k: self.pn(v, "share", no_data("How parking splits is not measured."))
                for k, v in NO_DATA["parking_mix"].items()
            }

        # ---- massing ----------------------------------------------------------------------
        # typology heights are mostly modelled (no reliability): heights come from the library
        mean_e = dens.heights.get("mean") or E.metric("form.height.mean", "Mean building height")
        max_e = dens.heights.get("upper") or E.metric(
            UPPER_HEIGHT,
            "Upper height (measured mean + 2 standard deviations, at most the tallest building)",
        )
        std_e = dens.heights.get("std") or E.metric(
            "form.height.std", "Height spread (standard deviation)"
        )
        h_mean, hmean, mean_d = self.value("height_mean", mean_e, "m", 3.0, 300.0, 1)
        h_max, hmax, _ = self.value("height_max", max_e, "m", 3.0, 300.0, 1)
        h_var, var, var_d = self.value("height_variance", std_e, "m", 0.0, 300.0, 1)
        if mean_d is not None and var_d is not None:
            hmin = max(3.0, hmean - var)
            min_e = combined(
                [mean_d, var_d],
                hmin,
                "Lowest typical height: the measured mean minus one standard deviation "
                "(about the 16th percentile of heights).",
            )
            h_min = self.pn(hmin, "m", min_e.provenance(), 1)
        else:
            h_min, hmin, _ = self.value("height_min", None, "m", 3.0, 300.0, 1)
        stated = stated_height_max(s, FLOOR_M)
        if stated is not None:
            # a stated maximum height is the cap (user provenance, RFC-0020): no data lowers it
            cap, phrase = stated
            prov = self.user_prov(f"The brief caps buildings at {phrase}.")
            h_max, hmax = self.pn(cap, "m", prov, 1), cap
            # the cap stands for the upper heights (mean + 1 std); the mean keeps the measured
            # ratio, but never falls below one storey: a 2-storey brief scales the mean to 2.9 m
            # otherwise, which is below the floor UPS allows and leaves the brief undesignable
            ratio = hmean / (hmean + var) if hmean + var > 0 else 1.0
            if hmean > cap * ratio:
                hmean = max(MIN_HEIGHT_M, min(cap, cap * ratio))
                h_mean = self.pn(
                    hmean,
                    "m",
                    self.user_prov(
                        f"The brief caps buildings at {phrase}; the mean keeps the "
                        "measured mean-to-upper-height ratio.",
                        mean_d,
                    ),
                    1,
                )
            if hmin > hmean:
                hmin = hmean
                h_min = self.pn(hmin, "m", prov, 1)
        if hmean > hmax:
            hmean = hmax
            h_mean["value"] = round(hmax, 1)
        if hmin > hmean:
            hmin = hmean
            h_min["value"] = round(hmean, 1)
        h_max["value"] = round(min(300.0, hmax), 1)

        # FSI: the density hierarchy (primary amounts -> named place / character -> feel words
        # -> surroundings and local data -> the code last; RFC-0018, ``density.py``)
        fsi_p, fsi = self._fsi(dens)
        coverage, _, _ = self.value(
            "ground_coverage",
            E.metric("form.building.coverage", "Ground coverage", typology_key="coverage"),
            "share",
            0.0,
            1.0,
        )
        if "ground_coverage" in feel:
            coverage = self.feel_param(feel["ground_coverage"], "share", 0.02, 1.0)
        if self.data.typology is None:  # as the kernel will choose it (kernel typology.py)
            # the measured form the kernel also reads: street pattern and typical block size
            typical = E.metric("form.block.mean_area", "Typical block")
            blocks_form = (
                {
                    k: self.pn(typical.value, "m2", typical.provenance(), 0)
                    for k in ("size_min", "size_max")
                }
                if typical is not None
                else {}
            )
            self.data.typology, self.data.typology_why = choose_typology(
                self.data.profiles,
                {
                    "brief_reading": {"signals": signal_values(self.brief_signals)},
                    "summary": self._summary(),
                    "precedents": [{"name": p.name} for p in self.precedents],
                    "massing": {
                        "fsi_target": fsi_p,
                        "ground_coverage": coverage,
                        "height_mean": h_mean,
                    },
                    "network": {"organicness": organicness},
                    "blocks": blocks_form,
                },
                self.data.site.climate_group if self.data.site else None,
            )
        depth, _, _ = self.value(
            "building_depth",
            E.typology_metric("building_depth_m", "Building depth"),
            "m",
            6.0,
            40.0,
            1,
        )
        field_type = self._height_field(mean_d, var_d)

        # ---- blocks and plots -------------------------------------------------------------
        block_e = feel.get("block_area") or E.metric(
            "form.block.mean_area",
            "Typical block",
            typology_key="block_area_m2",
            typology_block=True,
        )
        size_min, size_max, perimeter = self._blocks(block_e, compact_e)
        frontage, _, _ = self.value(
            "parcel_frontage", E.typology_metric("frontage_m", "Plot frontage"), "m", 4.0, 200.0, 1
        )
        plot_depth, _, _ = self.value(
            "parcel_depth", E.typology_metric("plot_depth_m", "Plot depth"), "m", 4.0, 200.0, 1
        )
        court_e = E.typology_share("Courtyards")
        courtyard, court_v, _ = self.value(
            "courtyard_presence", court_e, "share", 0.0, 1.0, draw=False
        )
        if s.courtyards:
            house = E.typology_share("Courtyards", "courtyard_house")
            courtyard = self.pn(
                max(court_v, house.value if house else court_v),
                "share",
                self.user_prov("The brief asks for courtyards.", house),
            )
        grain = self._grain()

        # ---- street edge ------------------------------------------------------------------
        wall, _, _ = self.value(
            "wall_continuity",
            E.typology_metric("frontage_continuity", "Street-wall continuity", block=True),
            "share",
            0.0,
            1.0,
        )
        setback, _, _ = self.value(
            "setback", E.typology_metric("setback_front_m", "Front setback"), "m", 0.0, 30.0, 1
        )
        hw, hw_v, _ = self.value(
            "hw_ratio",
            E.metric("form.street.hw_ratio", "Street height-to-width ratio"),
            "ratio",
            0.1,
            5.0,
        )
        arcade = (
            self.pe("partial", self.user_prov("The brief asks for arcades."))
            if s.arcades
            else self.pe("none", no_data("Arcades are not mapped in our data."))
        )

        # ---- open space -------------------------------------------------------------------
        os_p, _, _ = self.value(
            "open_space_ratio",
            E.metric("form.open_space.ratio", "Open-space share"),
            "share",
            0.0,
            0.9,
        )
        green_q = lambda q: E.library_quantile(  # noqa: E731
            None, "Green ground share", q, getter=lambda st: st.green_share
        )
        tree_p, _, _ = self.value(
            "tree_cover_target",
            E.layer_share(
                lambda st: st.green_share,
                "Green ground share (parks, gardens, woods; tree crowns are not mapped)",
            ),
            "share",
            0.0,
            1.0,
        )
        central_park = "central-park" in keywords
        for cue, asked, note in (
            ("green", s.green, "The brief asks for green space."),
            ("central-park", central_park, "The brief asks for a big central park."),
        ):
            if not asked:
                continue
            q = E.library_quantile("form.open_space.ratio", "Open-space share",
                                   self.cue_quantile(cue))
            if q is not None and q.value > os_p["value"]:
                os_p = self.pn(min(0.9, q.value), "share", self.user_prov(note, q))
            g = green_q(self.cue_quantile("green"))
            if g is not None and g.value > tree_p["value"]:
                tree_p = self.pn(g.value, "share", self.user_prov(note, g))
        for cue, note in (
            ("tree-lined", "The brief asks for lots of trees."),
            ("shaded", "The brief asks for shade."),
        ):
            if cue in keywords:
                g = green_q(self.cue_quantile(cue))
                if g is not None and g.value > tree_p["value"]:
                    tree_p = self.pn(g.value, "share", self.user_prov(note, g))
                break
        if "open_space_ratio" in feel and feel["open_space_ratio"].value > 0:
            os_p = self.feel_param(feel["open_space_ratio"], "share", 0.0, 0.9)
        if "tree_cover_target" in feel:
            tree_p = self.feel_param(feel["tree_cover_target"], "share", 0.0, 1.0)
        if s.open_space_share is not None:
            os_p = self.pn(
                min(0.9, s.open_space_share),
                "share",
                self.user_prov("The brief states the open-space share."),
            )
        hierarchy_os = ["plaza", "pocket"] + (["green"] if s.green else [])
        if central_park:  # "green" first: the kernel carves a central park (stage 3)
            hierarchy_os = ["green", "plaza", "pocket"]
        catchment = self._catchment()

        # ---- uses per building (use statistics + brief; W2b, RFC-0016) --------------------
        uses, active_p = self._uses()

        # ---- facade, attractors, feel: no data --------------------------------------------
        facade_note = no_data("Facades are not measured in our data yet.")
        wwr = {k: self.pn(v, "share", facade_note) for k, v in NO_DATA["wwr"].items()}
        if s.modern_twist:
            prov = self.user_prov("The brief asks for a modern twist: more glass.")
            for k in ("wwr_ground", "wwr_middle"):
                wwr[k] = self.pn(min(0.8, wwr[k]["value"] + 0.1), "share", prov)
        attractor_types = list(s.attractors) or ["plaza"]
        attractors = []
        for i, kind in enumerate(attractor_types[:4]):
            rule = {"transit": "access", "water": "edge", "view_axis": "axis"}.get(kind, "centroid")
            radius = NO_DATA[
                "attractor_transit_radius" if kind == "transit" else "attractor_radius"
            ]
            attractors.append(
                {
                    "id": fid(f"attractor:{brief_id}:{kind}:{i}"),
                    "type": kind,
                    "location_rule": rule,
                    "influence_radius": self.pn(
                        radius, "m", no_data("How far a centre's pull reaches is not measured.")
                    ),
                    "falloff_curve": {
                        "shape": "gaussian",
                        "params": {"sigma": 75 if kind == "transit" else 60},
                    },
                    "provenance": self.user_prov("Named in the brief.")
                    if s.attractors
                    else no_data("The brief names no centre; a central plaza is assumed."),
                    "locked": False,
                }
            )

        density = "high" if fsi >= 2.5 else "low" if fsi < 1.3 else "medium"
        height = "high" if hmax >= 40 else "low" if hmax <= 12 else "mid"
        lane = row["lane"]["value"]
        street = (
            "intimate" if lane <= 5 and hw_v >= 1.5 else "generous" if lane >= 7 else "balanced"
        )
        feel_note = no_data("Street-level feel has not been perceived from imagery yet.")
        intent: dict[str, Any] = {
            "id": new_id(),
            "project_id": project_id,
            "brief_id": brief_id,
            "site_context_id": site_context_id,
            "status": "awaiting_review",
            "summary": self._summary(),
            "headline": {
                "density": self.pe(density, fsi_p["provenance"]),
                "height": self.pe(height, h_max["provenance"]),
                "street_character": self.pe(street, row["lane"]["provenance"]),
            },
            "precedents": [
                {
                    "sample_id": p.sample_id,
                    "name": p.name,
                    "similarity": round(p.similarity, 3),
                    "weight": p.weight,
                }
                for p in self.precedents
            ],
            "network": {
                "hierarchy_levels": hierarchy,
                "row_width_by_level": row,
                "carriageway_split": split,
                "intersection_spacing": spacing,
                "block_perimeter_max": perimeter,
                "connectivity_index": self.pn(
                    NO_DATA["connectivity_index"], "share", no_data("Not measured yet.")
                ),
                "organicness": organicness,
                "dead_end_ratio": self.pn(
                    NO_DATA["dead_end_ratio"], "share", no_data("Not measured yet.")
                ),
            },
            "mobility": {
                "car_access_level": car,
                "one_way_ratio": one_way,
                "pedestrian_only_share": ped,
                "cycle_network": cycle,
                "transit_stops": self.pn(
                    2, "count", self.user_prov("The brief mentions transit."), 0
                )
                if s.transit
                else self.pn(0, "count", no_data("The brief names no transit."), 0),
                "parking": {"ratio_per_100m2": parking_ratio, "type_mix": parking_mix},
            },
            "blocks": {
                "size_min": size_min,
                "size_max": size_max,
                "shape_irregularity": irregularity,
                "parcel_frontage": frontage,
                "parcel_depth": plot_depth,
                "grain": grain,
                "courtyard_presence": courtyard,
            },
            "massing": {
                "fsi_target": fsi_p,
                "ground_coverage": coverage,
                "height_min": h_min,
                "height_max": h_max,
                "height_mean": h_mean,
                "height_variance": h_var,
                "height_field_type": field_type,
                "stepback_rules": [{"above_m": 24, "depth_m": 3}] if hmax > 30 else [],
                "building_depth": depth,
                # RFC-0007: the kernel decides per plot where the code pack permits more.
                "plot_amalgamation": self.pe("auto", dict(KERNEL_CHOOSES)),
                "podium": self.pe("auto", dict(KERNEL_CHOOSES)),
                "fsi_basis": dens.basis(),
            },
            "attractors": attractors,
            "street_edge": {
                "wall_continuity": wall,
                "build_to_line": self.pn(0, "m", no_data("Not measured yet.")),
                "setback": setback,
                "hw_ratio": hw,
                "arcade": arcade,
                "active_frontage_share": active_p,
            },
            "facade": {
                **wwr,
                "bay_width": self.pn(NO_DATA["bay_width"], "m", facade_note, 1),
                "vertical_rhythm": self.pe("regular", facade_note),
                "base_floors": self.pn(1, "floors", facade_note, 0),
                "top_floors": self.pn(1, "floors", facade_note, 0),
                "roof_form": self.pe("flat", facade_note),
                "material_palette": ["brick", "lime plaster", "stone"]
                if not s.modern_twist
                else ["brick", "glass", "steel", "stone"],
            },
            "open_space": {
                "ratio": os_p,
                "hierarchy": hierarchy_os,
                "tree_cover_target": tree_p,
                "nmt_network": self.pe("continuous", self.user_prov("The brief puts people first."))
                if s.pedestrian_priority
                else self.pe("partial", no_data("Walking networks are not measured yet.")),
                "catchment_m": catchment,
            },
            "uses": uses,
            "feel_targets": {k: self.pn(NO_DATA["feel"], "score", feel_note, 3) for k in FEEL_KEYS},
            "conflicts": [],
            "locks": [],
            "assumptions": list(s.notes) + self._data_notes(),
            "version_stamp": {"schema": UPS_VERSION, "intent_model": model_id},
            "brief_reading": reading(
                brief_id,
                self.brief_signals,
                model_id,
                filled_by_rules=filled_by_rules,
                confidentiality=confidentiality,
            ),
            "mode": "comply" if mode == "comply" else "explore",
        }
        # RFC-0020: the precedents' measured block corners (chamfers) and a superblock ask
        chamfer = E.precedents_chamfer()
        if chamfer is not None:
            intent["blocks"]["corner_chamfer_m"] = self.pn(
                min(40.0, chamfer.value), "m", chamfer.provenance(), 1
            )
        if "superblock" in keywords:
            intent["network"]["superblock"] = self.pn(
                SUPERBLOCK_BLOCKS,
                "count",
                self.user_prov(SUPERBLOCK_NOTE),
                0,
            )
        self._named_place_form(intent)
        return intent

    # ---------------------------------------------------------------- named places carry form
    def _named_place_form(self, intent: dict[str, Any]) -> None:
        """Say what the blocks of the place the brief names actually are (RFC-0021).

        The typology dataset labels every block of every analysed area, so "like the Eixample" can
        be told what the Eixample's blocks are: their leading type and their measured size. It is
        **reported**, not applied. Measured on the held-out split, writing it into the design lowered
        agreement with an informed urbanist rather than raising it, for a reason the data itself
        shows: the dataset's per-block areas are not the same objects the library measures as blocks.
        Across the 97 places both cover, the dataset's median block is 0.76x the library's measured
        mean block (interquartile 0.57-0.96, as low as 0.17 at King's Cross), because the extraction
        splits blocks along service lanes and courtyards. Setting the grain from it shrank the design
        (block area agreement 0.608 -> 0.529 on 51 held-out scenarios) and forcing the type made the
        engine's own measured evidence yield to a geometric label that disagreed with it
        (0.569 -> 0.529). The measurement stands in the design's assumptions, where a reader can see
        it, and the numbers keep coming from the library's own measured form.
        """
        from pingala_kernel import typology as kt

        from pingala_intent import place_form, places

        lead = self._lead_place()
        if lead is None:
            return
        form = place_form.load().for_record(lead)
        label = places.short_name(lead)
        if form is None:
            intent["assumptions"].append(
                f"The blocks of {label} are not labelled in the typology dataset, so nothing is "
                "said about their type or size beyond the library's measured form."
            )
            return
        dominant = form.dominant
        parts = []
        if dominant is not None and dominant[1] >= NAMED_TYPOLOGY_SHARE:
            parts.append(
                f"{round(dominant[1] * 100)}% of its built block area is "
                f"{kt.LABELS.get(dominant[0], dominant[0])}"
            )
        if form.block_area_m2:
            parts.append(f"its blocks measure about {form.block_area_m2:,.0f} m2 each")
        if parts:
            intent["assumptions"].append(
                f"{label}, measured block by block ({form.n_blocks} blocks): "
                + ", ".join(parts)
                + ". The design's own block size and type come from the library's measured form, "
                "which counts a block the way the intent does."
            )

    def _lead_place(self) -> Any:
        """The one library place the brief's named place resolves to (``places.resolve``); None
        when the brief names none, names one we do not hold, or names a whole city."""
        from pingala_intent import places

        library = self.data.library
        if not library:
            return None
        names = places.names_in(self.brief_text, library, self.signals.precedent_places or [])
        if not names:
            return None
        named = places.resolve(names, library, self.brief_signals, self.brief_text)
        return None if named is None else named.lead

    # helpers ------------------------------------------------------------------------------
    def _fsi(self, dens: Density) -> tuple[dict[str, Any], float]:
        """``massing.fsi_target`` from the density hierarchy (RFC-0018)."""
        if dens.value is None:
            fsi_p, fsi, _ = self.value("fsi_target", None, "ratio", 0.1, 10.0)
            fsi_p["provenance"] = no_data(
                "No stated amount, place, feel word, surroundings or library data sets it."
            )
            return fsi_p, fsi
        if dens.source == "user":
            v = _clamp(float(dens.value), 0.1, 10.0)
            prov = self.user_prov(dens.note)
            if dens.estimate is not None:  # the conversion factor's data (RFC-0014)
                prov["data_ref"] = dens.estimate.data_ref()
            return self.pn(v, "ratio", prov), v
        if dens.source == "code":
            prov = {"source": "code", "note": dens.note}
            if dens.code_ref:
                prov["code_ref"] = {
                    k: dens.code_ref[k] for k in ("pack", "clause", "rule_id") if k in dens.code_ref
                }
            else:
                prov = no_data(dens.note)
            v = _clamp(float(dens.value), 0.1, 10.0)
            return self.pn(v, "ratio", prov), v
        fsi_p, fsi, _ = self.value("fsi_target", dens.estimate, "ratio", 0.1, 10.0)
        return fsi_p, fsi

    def feel_param(self, est: Estimate, unit: str, lo: float, hi: float) -> dict[str, Any]:
        """A value the brief's feel words set (tertiary tier): the brief's reading, the number
        from the measured places that match it."""
        v = _clamp(est.value, lo, hi)
        return self.pn(v, unit, self.user_prov("The brief's feel words ask for it.", est))

    def _catchment(self) -> dict[str, Any]:
        """Walking catchment of a park or square (m), from the methods dataset's open-space
        set-cover records (their catchment radii); a people-first brief takes the lower
        quartile (a closer park for every home)."""
        est = methods_catchment()
        if est is None:
            return self.pn(250.0, "m", no_data("No catchment method in the methods dataset."), 0)
        if self.signals.pedestrian_priority:
            return self.pn(
                est.q25,
                "m",
                self.user_prov("The brief puts people first: parks closer to every home.", est),
                0,
            )
        return self.pn(est.value, "m", est.provenance(), 0)

    def _uses(self) -> tuple[dict[str, Any], dict[str, Any]]:
        """``uses`` (RFC-0016) and ``street_edge.active_frontage_share`` from the use statistics
        of comparable places (precedents -> city -> region -> all), steered by the brief."""
        s, E = self.signals, self.est
        asked = set(s.uses or [])
        text = self.brief_text.lower()

        def floor(key: str) -> Callable[[Mapping[str, Any]], tuple[float, float] | None]:
            def get(u: Mapping[str, Any]) -> tuple[float, float] | None:
                fl = u.get("floor_m2") or {}
                total = float(sum(fl.values()))
                return (float(fl.get(key, 0.0)), total) if total > 0 else None

            return get

        def active(level: str | None) -> Callable[[Mapping[str, Any]], tuple[float, float] | None]:
            def get(u: Mapping[str, Any]) -> tuple[float, float] | None:
                act = u.get("active") or {}
                if level is None:
                    pairs = list(act.values())
                elif level == "corner":
                    pairs = [u.get("corner") or [0, 0]]
                else:
                    pairs = [act[level]] if level in act else []
                a, n = sum(p[0] for p in pairs), sum(p[1] for p in pairs)
                return (float(a), float(n)) if n > 0 else None

            return get

        no = no_data("Land use is not measured in comparable places.")
        shares: dict[str, dict[str, Any]] = {}
        used: list[Estimate] = []
        for key, label in (("commercial", "Commercial floor area"), ("civic", "Civic floor area")):
            e = use_estimate(E, label, floor(key), "places")
            if e is None:
                shares[key] = self.pn(0.0, "share", no)
                continue
            used.append(e)
            if key == "commercial" and asked and not asked & {"commercial", "mixed"}:
                shares[key] = self.pn(
                    0.0,
                    "share",
                    self.user_prov(
                        "The brief names homes, not commercial buildings: active ground floors "
                        "only.",
                        e,
                    ),
                )
            elif key in asked:
                shares[key] = self.pn(
                    min(0.9, e.q75),
                    "share",
                    self.user_prov(f"The brief asks for {key} uses: the upper quartile.", e),
                )
            else:
                shares[key] = self.pn(_clamp(e.value, 0.0, 0.9), "share", e.provenance())
        rest = max(0.0, 1.0 - shares["commercial"]["value"] - shares["civic"]["value"])
        shares["residential"] = self.pn(
            rest,
            "share",
            combined(used, rest, "Homes: the floor area the other uses leave.").provenance()
            if used
            else no,
        )

        overall = use_estimate(E, "Active ground floors on streets", active(None), "buildings")
        if overall is None:
            active_p = self.pn(0.0, "share", no_data("Shops and services are not measured."))
        elif asked & {"mixed", "commercial"}:
            active_p = self.pn(
                overall.q75,
                "share",
                self.user_prov(
                    "The brief asks for shops or mixed use: the upper quartile.", overall
                ),
            )
        else:
            active_p = self.pn(overall.value, "share", overall.provenance())

        per_class: dict[str, dict[str, Any]] = {}
        for lv in LEVELS:
            e = use_estimate(E, f"Active ground floors on {lv} streets", active(lv), "buildings")
            if e is not None:
                per_class[lv] = self.pn(e.value, "share", e.provenance())
        out: dict[str, Any] = {"shares": shares}
        if per_class:
            out["active_frontage"] = per_class
        corner_e = use_estimate(E, "Active ground floors at corners", active("corner"), "buildings")
        if re.search(r"\b(on|at) (every|each|all|the) (street )?corners?\b", text):
            out["corner_active"] = self.pn(
                1.0,
                "share",
                self.user_prov("The brief asks for shops on every corner.", corner_e),
            )
        elif corner_e is not None:
            out["corner_active"] = self.pn(corner_e.value, "share", corner_e.provenance())
        return out, active_p

    def _blocks(
        self, block_e: Estimate | None, compact_e: Estimate | None
    ) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
        """Block size range around the measured typical block, its spread from the typology's
        (else the library's) block-area IQR; perimeter from the area and measured compactness."""
        if block_e is None:
            lo = self.pn(NO_DATA["size_min"], "m2", no_data(), 0)
            hi = self.pn(NO_DATA["size_max"], "m2", no_data(), 0)
            per = self.pn(NO_DATA["block_perimeter_max"], "m", no_data(), 0)
            return lo, hi, per
        typical = self.est.draw(block_e, "size")
        spread = self.est.typology_metric("block_area_m2", "Block area spread", block=True) or (
            self.est.library_metric("form.block.mean_area", "Block area spread", "global")
        )
        r25, r75 = (
            (spread.q25 / spread.median, spread.q75 / spread.median)
            if spread and spread.median > 0
            else (1.0, 1.0)
        )
        parts = [typical] + ([spread] if spread else [])
        smin = _clamp(typical.value * r25, 200.0, 40000.0)
        smax = _clamp(max(typical.value * r75, smin + 100.0), 200.0, 40000.0)
        spread_note = (
            f" Range: the {spread.datasets[0].id} block-area interquartile spread."
            if spread
            else ""
        )
        lo_e = combined(parts, smin, f"Smaller blocks: {typical.note}{spread_note}")
        hi_e = combined(parts, smax, f"Larger blocks: {typical.note}{spread_note}")
        lo = self.pn(smin, "m2", lo_e.provenance(), 0)
        hi = self.pn(smax, "m2", hi_e.provenance(), 0)
        if compact_e is None:
            return lo, hi, self.pn(NO_DATA["block_perimeter_max"], "m", no_data(), 0)
        c = max(0.05, compact_e.value)
        perim = _clamp(math.sqrt(4 * math.pi * smax / c), 80.0, 1600.0)
        per_e = combined(
            [*parts, compact_e],
            perim,
            "Longest block perimeter: sqrt(4 pi x larger block area / measured compactness). "
            + compact_e.note,
        )
        return lo, hi, self.pn(perim, "m", per_e.provenance(), 0)

    def _height_field(self, mean_d: Estimate | None, var_d: Estimate | None) -> dict[str, Any]:
        """Varied heights (``attractor``) unless the measured height variation (std / mean) is
        below the library's 25th percentile, where heights are near uniform (``uniform``)."""
        if mean_d is None or var_d is None or mean_d.value <= 0:
            return self.pe("attractor", no_data("How heights vary is not measured here."))

        def cv(r: SampleRecord) -> float | None:
            from pingala_intent.estimate import metric_value

            m, sd = metric_value(r, "form.height.mean"), metric_value(r, "form.height.std")
            return sd[0] / m[0] if m and sd and m[0] > 0 else None

        values = sorted(v for r in self.data.library if (v := cv(r)) is not None)
        cv_here = var_d.value / mean_d.value
        if len(values) < 3:
            kind, note = "attractor", "Heights vary (measured spread / mean)."
        else:
            low = values[len(values) // 4]
            kind = "uniform" if cv_here < low else "attractor"
            note = (
                f"Height variation {cv_here:.2f} (spread / mean) against the library's 25th "
                f"percentile {low:.2f}: heights {'are near uniform' if kind == 'uniform' else 'vary'}."
            )
        return self.pe(kind, combined([mean_d, var_d], cv_here, note).provenance())

    def _grain(self) -> dict[str, Any]:
        """Plot grain from the matched typology's median plot area against the plot-area
        tertiles of every typology (typology dataset)."""
        est = self.est.typology_metric("plot_area_m2", "Plot size")
        alls = [
            (float(p["metrics"]["plot_area_m2"]["median"]), int(p["metrics"]["plot_area_m2"]["n"]))
            for p in self.data.profiles
            if p["group"]["kind"] == "all" and p.get("metrics", {}).get("plot_area_m2")
        ]
        if est is None or len(alls) < 3:
            return self.pe("medium", no_data("Plot sizes are not measured here."))
        from pingala_intent.estimate import weighted_quantiles

        t1, t2 = weighted_quantiles([a for a, _ in alls], [n for _, n in alls], (1 / 3, 2 / 3))
        kind = "fine" if est.median < t1 else "coarse" if est.median > t2 else "medium"
        note = (
            f"Grain: median plot {est.median:,.0f} m² against the plot-size tertiles of all "
            f"typologies ({t1:,.0f} / {t2:,.0f} m²). {est.note}"
        )
        return self.pe(kind, est.provenance(note))

    def _data_notes(self) -> list[str]:
        d = self.data
        notes = []
        if d.typology:
            label = d.typology.replace("_", " ")
            notes.append(f"Plot-scale numbers follow the {label} typology ({d.typology_why}).")
        if d.site is not None:
            where = d.site.city or (d.site.region or "").replace("_", " ")
            notes.append(f"Local data: the site is read as {where} ({d.site.how}).")
        if not d.has_data:
            notes.append("No measured data was available: values marked 'not considered'.")
        return notes

    def _summary(self) -> str:
        """The design intent in the brief's own terms (``summary.compose_summary``); the lead
        precedent is named as a source of cues only when it is a close match."""
        lead = self.precedents[0] if self.precedents else None
        cue = lead.name if lead and lead.similarity >= CLOSE_MATCH else None
        return compose_summary(self.signals, cue)
