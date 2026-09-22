"""Language-model chat edits (constitution 2.1.1, VIII): what is sent, what comes back, how applied.

The Refine box ("Tell me what to change") is read by the configured language model (same provider
selection as briefs: ``LLM_PROVIDER=claude_code`` locally, Gemini, the paused local model), with the
deterministic ``mock.text_to_patch`` rules as the fallback (and for tests).

**What the model receives** (and nothing else, contract-tested): the fixed edit prompt, the JSON
Schema of :class:`EditReading`, the *editable-parameter catalogue* (:func:`catalogue`) and the edit
text (with the previous question and the original request when the designer answers one). The
catalogue lists design parameters only: JSON path, plain label, current value and unit, allowed
range or options, and flags (``locked``, who set it: brief / precedent / default / you / the
building rules). Values set or capped by a code pack carry only the flag "limited by the building
rules" and the cap as a range bound: never the clause, pack or rule text. No ids, geometry, site
data, brief text, provenance notes or client documents are sent.

**What comes back** (:class:`EditReading`, validated with Pydantic): one plain sentence of what will
change, a list of changes (``set`` | ``scale`` | ``increase`` | ``decrease``), a clarifying question
when the request is ambiguous, and what can't be done yet. When the request has several materially
different valid spatial meanings (e.g. "less dense": fewer taller buildings with more open ground,
or lower and spread out, or simply less built), the model returns 2-4 ``options`` (each a short
label, one plain sentence of its effect and its own change set) with the question instead of
picking one; the designer chooses one or answers in their own words (``allow_custom``).
:func:`validate_options` pre-validates every option exactly as an applied edit (clamped, locks and
limits respected, dependencies kept), merges options that end up identical and disables the ones
that can't change anything (with the reason).

**How it applies** (:func:`plan_edit`, deterministic): only catalogue paths; locked values and
values held by the building rules are never moved beyond their caps (an explanation is added
instead); numbers are clamped to the schema range and caps; direct dependencies are kept
consistent (:data:`DEPENDENCIES`). Default magnitudes for relative words (the prompt asks the model
to use them; the server uses the plain step when an increase has no amount):

========================  =====================  ==========================
word                      numbers (times)        shares and scores (plus)
========================  =====================  ==========================
a bit / slightly          x 1.1                  + 0.05
(plain) more / taller     x 1.2                  + 0.1
much / a lot / far        x 1.5                  + 0.2
double / halve            x 2 / x 0.5            (as numbers)
one floor                 + 3.2 m                "a few floors" = 3 floors
========================  =====================  ==========================
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any, Literal

from pingala_common.errors import PingalaError
from pingala_common.jsonpatch import PatchError, resolve
from pydantic import BaseModel, ConfigDict, Field

#: metres per storey when the model or the designer talks in floors (same as ``conflicts.FLOOR_M``)
FLOOR_M = 3.2
#: marker between the understood sentence and what can't be done yet in ``change_summary``
#: (the web splits on it to show the two quiet lines)
CANT_DO_MARKER = "Can't do yet:"
#: provenance note of a value changed by a chat edit (the request is quoted, shortened)
QUOTE_CHARS = 80

# ---------------------------------------------------------------------------------------------
# Output contract (provider-agnostic)


class EditChange(BaseModel):
    """One change the model proposes. ``value`` is the new value (``set``) or the amount in the
    parameter's unit (``increase``/``decrease``, default step when left out); ``factor`` is the
    multiplier for ``scale``."""

    model_config = ConfigDict(extra="ignore")

    path: str = Field(description="A path from the catalogue, e.g. /massing/height_max")
    op: Literal["set", "scale", "increase", "decrease"]
    value: str | float | None = Field(
        default=None, description="set: the new value; increase/decrease: the amount (unit)"
    )
    factor: float | None = Field(default=None, description="scale: multiplier, e.g. 1.2")
    reason: str = Field(default="", description="Why, in a few plain words")


class EditOption(BaseModel):
    """One valid spatial meaning of an ambiguous request, offered as a choice."""

    model_config = ConfigDict(extra="ignore")

    id: str = Field(default="", description="Short id, e.g. 'a'")
    label: str = Field(description="At most 8 words, e.g. 'Fewer, taller buildings'")
    description: str = Field(
        default="", description="One plain sentence of the concrete effect, with the numbers"
    )
    changes: list[EditChange] = Field(default_factory=list)


class EditReading(BaseModel):
    """The model's reading of a chat edit."""

    model_config = ConfigDict(extra="ignore")

    understood: str = Field(
        default="", description="One plain sentence saying what will change (empty if nothing)"
    )
    changes: list[EditChange] = Field(default_factory=list)
    question: str | None = Field(
        default=None, description="Ask this instead of guessing when the request is ambiguous"
    )
    options: list[EditOption] | None = Field(
        default=None,
        description="2-4 materially different ways to do an ambiguous request (with 'question' "
        "and no 'changes'); leave out when the request is clear",
    )
    allow_custom: bool = Field(
        default=True, description="The designer may answer in their own words instead"
    )
    unsupported: str | None = Field(
        default=None, description="What can't be done yet and why, in one plain sentence"
    )
    notes: str | None = None


def edit_schema_json() -> str:
    return json.dumps(EditReading.model_json_schema(), sort_keys=True, separators=(",", ":"))


EDIT_SYSTEM_PROMPT = """You are Pingala, an urban design assistant. A designer is refining a \
generated district and tells you in their own words (any language) what to change. Read what they \
mean, not their exact words, and map it onto the editable parameters listed in the catalogue.

Rules:
- Only use paths from the catalogue. Change only what the designer refers to; related parameters \
only when needed to do what they asked (e.g. "taller towers" may raise the tallest and the \
typical height).
- Never change a parameter marked "locked"; never go beyond a range bound marked "limited by the \
building rules" or "limited by your limit". Say so in "understood" instead.
- Relative words: "a bit"/"slightly" = x1.1 (or +0.05 for shares 0-1); plain "more"/"taller" \
= x1.2 (+0.1); "much"/"a lot" = x1.5 (+0.2); "double" = x2; "halve" = x0.5. One floor = 3.2 m; \
"a few floors" = 3 floors. Use op "scale" with factor, "increase"/"decrease" with value as the \
amount, or "set" with the new value (options: one of the listed values).
- "understood": one short plain sentence in English of what changes, with the new values, in the \
past tense (e.g. "Lowered FSI to 2.1 and ground coverage to 51%.").
- If the request is vague about WHAT to change (e.g. "make it better") ask ONE short question in \
"question" and return no changes. Don't guess.
- If the goal is clear but it has materially different valid spatial strategies, don't pick one: \
return a short "question", no "changes", and 2-4 "options" (ids "a", "b", ...), each with a \
"label" (at most 8 words), a "description" (one plain sentence of the concrete effect with the \
numbers, present tense) and its own "changes". Typical ambiguity:
  - "less dense": (a) fewer, taller buildings with more open ground at the same FSI (lower ground \
coverage, taller, more open space); (b) lower and spread out (lower heights, larger footprints and \
ground coverage, less load per building); (c) simply less built (lower FSI, same form).
  - "more open" / "open it up": more parks and open space; wider streets and setbacks; lower \
street walls.
  - "more urban": denser and taller; continuous street walls and shopfronts; finer grain and more \
junctions.
  - "greener": more parks and open space; more tree cover along streets; fewer cars, more paths.
  - "more walkable": smaller blocks and more junctions; pedestrian-only streets; shopfronts.
  - "bigger": taller; deeper buildings; more built overall (FSI).
  - "more housing": taller; more ground coverage; higher FSI (within the limits).
  - "less cars": limited car access; fewer parking spaces; more pedestrian-only streets.
- Do NOT ask or give options when the request names numbers or a single parameter ("tallest 30 \
m", "tree cover 40%", "wider lanes"), or when only one strategy is possible under the locks and \
limits: just apply it.
- When the designer answers your question in their own words, apply what they say; ask again \
only if it is still unclear.
- If something can't be done with these parameters (e.g. moving one specific park, street or \
building, or a place to a compass direction), say what and why in "unsupported" (one sentence) \
and still make any other change asked for. Limits and locks are not "unsupported": explain them \
in "understood".
Return ONLY one JSON object, no prose, no code fences."""

EDIT_INSTRUCTIONS = (
    "Return ONLY one JSON object (no prose, no code fences) that validates against this JSON "
    "Schema."
)

# ---------------------------------------------------------------------------------------------
# Editable-parameter catalogue


@dataclass(frozen=True)
class ParamSpec:
    path: str
    label: str
    lo: float | None = None
    hi: float | None = None
    options: tuple[str, ...] = ()
    #: rarely edited: listed only when the edit text mentions one of these words
    keywords: str | None = None
    #: value when the optional parameter is absent (RFC-0007 switches)
    absent: str | None = None
    #: unit written when an absent numeric parameter is added (RFC-0020)
    unit: str | None = None


HEADLINE = r"density|dense|height|tall|street character"
PARKING = r"parking|garage|car|basement|podium"
FACADE = r"fa[cç]ade|window|glass|glaz|roof|bay|rhythm|floors? (at|of) the (base|top)"
BLOCKS = r"block|plot|parcel|courtyard|grain|lot"
#: block typology words (the kernel's typology vocabulary, ``pingala_kernel.typology.WORDS``)
TYPOLOGY_WORDS = (
    BLOCKS + r"|typolog|perimeter|tower|slab|terrace|row ?house|villa|detached|pavilion|"
    r"podium|organic|informal|haussmann|eixample|mansion|superblock|superill|chamfer|corner"
)
#: the kernel's block typology preferences (``pingala_kernel.typology.PREFERENCES``)
TYPOLOGY_OPTIONS = (
    "auto",
    "mixed",
    "closed_perimeter_block",
    "open_perimeter_block",
    "terrace_row",
    "semi_detached",
    "detached_pavilion",
    "courtyard_house",
    "tower_in_park",
    "slab",
    "point_block_on_podium",
    "informal_organic",
)
USES = r"\buses?\b|commercial|office|retail|shop|work|job|civic|school|mixed[- ]use|homes?\b"
STREETS = r"street|road|lane|junction|intersection|network|grid|winding|organic|dead|one[- ]way"

_LEVELS = ("arterial", "collector", "local", "lane", "pedestrian")
_LEVEL_LABEL = {
    "arterial": "main road width",
    "collector": "collector street width",
    "local": "local street width",
    "lane": "lane width",
    "pedestrian": "pedestrian path width",
}

#: Intent parameters no stage of the kernel reads yet (audit B9): hidden from the catalogue, so no
#: chat edit appears to change a design while doing nothing (W2b). They stay in the intent with
#: their provenance. ``/street_edge/active_frontage_share`` is wired (the uses allocation, W2b).
NOT_WIRED: tuple[str, ...] = (
    "/network/connectivity_index",
    "/network/dead_end_ratio",
    "/mobility/cycle_network",
    "/mobility/transit_stops",
    "/blocks/grain",
    # kernel 0.8.0: heights come from the data-backed height policy; the field type is read only
    # by the legacy massing (blocks.typology: off)
    "/massing/height_field_type",
    "/street_edge/build_to_line",
    "/open_space/nmt_network",
    "/facade/vertical_rhythm",
    "/facade/material_palette",
    "/feel_targets",
)

SPECS: tuple[ParamSpec, ...] = (
    ParamSpec("/headline/density", "overall density", options=("low", "medium", "high")),
    ParamSpec("/headline/height", "overall height", options=("low", "mid", "high")),
    ParamSpec(
        "/headline/street_character",
        "street character",
        options=("intimate", "balanced", "generous"),
    ),
    ParamSpec("/massing/fsi_target", "built intensity (FSI)", 0.1, 10),
    ParamSpec("/massing/ground_coverage", "ground coverage", 0, 1),
    ParamSpec("/massing/height_max", "tallest buildings", 3, 300),
    ParamSpec("/massing/height_mean", "typical height", 3, 300),
    ParamSpec("/massing/height_min", "lowest buildings", 3, 300),
    ParamSpec("/massing/height_variance", "height variety", 0, 300, keywords=r"vari|mix|uniform"),
    ParamSpec("/massing/building_depth", "building depth", 6, 40, keywords=r"deep|depth|slim"),
    ParamSpec("/massing/plot_amalgamation", "merge plots", options=("auto", "off"), absent="auto"),
    ParamSpec("/massing/podium", "towers on podiums", options=("auto", "off"), absent="auto"),
    *(ParamSpec(f"/network/row_width_by_level/{lv}", _LEVEL_LABEL[lv], 3, 60) for lv in _LEVELS),
    ParamSpec("/network/intersection_spacing", "distance between junctions", 20, 400),
    ParamSpec("/network/organicness", "winding streets (0 grid, 1 organic)", 0, 1),
    ParamSpec("/network/block_perimeter_max", "largest block perimeter", 80, 1600, keywords=BLOCKS),
    ParamSpec("/network/hierarchy_levels", "street hierarchy levels", 1, 5, keywords=r"hierarch"),
    ParamSpec("/mobility/car_access_level", "car access", options=("none", "limited", "full")),
    ParamSpec("/mobility/pedestrian_only_share", "pedestrian-only street share", 0, 1),
    ParamSpec("/mobility/one_way_ratio", "one-way street share", 0, 1, keywords=r"one[- ]way"),
    ParamSpec(
        "/mobility/parking/ratio_per_100m2", "parking spaces per 100 m2", 0, 10, keywords=PARKING
    ),
    ParamSpec(
        "/mobility/parking/type_mix/on_street", "on-street parking share", 0, 1, keywords=PARKING
    ),
    ParamSpec("/blocks/size_min", "smallest block", 200, 40000, keywords=BLOCKS),
    ParamSpec("/blocks/size_max", "largest block", 200, 40000, keywords=BLOCKS),
    # RFC-0013 / RFC-0020: a block typology can be forced ("perimeter blocks with courtyards")
    ParamSpec(
        "/blocks/typology",
        "block typology",
        options=TYPOLOGY_OPTIONS,
        keywords=TYPOLOGY_WORDS,
        absent="auto",
    ),
    ParamSpec(
        "/blocks/corner_chamfer_m",
        "chamfered block corners (cut length, 0 = square)",
        0,
        40,
        keywords=TYPOLOGY_WORDS,
        absent="0",
        unit="m",
    ),
    ParamSpec(
        "/network/superblock",
        "superblocks (blocks per side, 0 = none, 3 = Barcelona's superilla)",
        0,
        5,
        keywords=r"superblock|superill|super block|calm|through traffic|" + BLOCKS,
        absent="0",
        unit="count",
    ),
    ParamSpec("/blocks/courtyard_presence", "courtyard share", 0, 1),
    ParamSpec("/blocks/parcel_frontage", "plot frontage", 4, 200, keywords=BLOCKS),
    ParamSpec("/blocks/parcel_depth", "plot depth", 4, 200, keywords=BLOCKS),
    ParamSpec("/blocks/shape_irregularity", "block irregularity", 0, 1, keywords=BLOCKS),
    ParamSpec("/street_edge/setback", "front setback", 0, 30),
    ParamSpec("/street_edge/arcade", "arcades", options=("none", "partial", "continuous")),
    ParamSpec("/street_edge/active_frontage_share", "shopfront (active) share", 0, 1),
    ParamSpec("/street_edge/wall_continuity", "continuous street wall", 0, 1, keywords=STREETS),
    ParamSpec("/facade/wwr_ground", "ground-floor glazing", 0, 1),
    ParamSpec("/facade/wwr_middle", "upper-floor glazing", 0, 1, keywords=FACADE),
    ParamSpec("/facade/wwr_top", "top-floor glazing", 0, 1, keywords=FACADE),
    ParamSpec("/facade/bay_width", "facade bay width", 2, 15, keywords=FACADE),
    ParamSpec("/facade/roof_form", "roof form", options=("flat", "pitched", "terrace", "mixed")),
    ParamSpec("/facade/base_floors", "base floors", 0, 10, keywords=FACADE),
    ParamSpec("/open_space/ratio", "open space share", 0, 1),
    ParamSpec("/open_space/tree_cover_target", "tree cover", 0, 1),
    # RFC-0016 uses (residential takes the rest: :func:`_keep_uses`)
    ParamSpec("/uses/shares/commercial", "commercial floor-area share", 0, 1, keywords=USES),
    ParamSpec("/uses/shares/civic", "civic floor-area share", 0, 1, keywords=USES),
)

#: headline enums are listed only when the text talks in those terms (the numbers carry the design)
_HEADLINE_KEYWORDS = {
    "/headline/density": HEADLINE,
    "/headline/height": HEADLINE,
    "/headline/street_character": r"street|character|intimate|generous",
}

#: code-pack bound direction of a parameter whose value a code pack set (provenance ``code``)
CODE_BOUND: dict[str, Literal["max", "min"]] = {
    "/massing/height_max": "max",
    "/massing/fsi_target": "max",
    "/massing/ground_coverage": "max",
    "/open_space/ratio": "min",
    "/street_edge/setback": "min",
    "/mobility/parking/ratio_per_100m2": "min",
    **{f"/network/row_width_by_level/{lv}": "min" for lv in _LEVELS},
}

#: hard-limit kinds (``conflicts.Limit.kind``) → the parameters they bound
LIMIT_PATHS: dict[str, tuple[tuple[str, Literal["max", "min"]], ...]] = {
    "height_max": (
        ("/massing/height_max", "max"),
        ("/massing/height_mean", "max"),
        ("/massing/height_min", "max"),
    ),
    "fsi_max": (("/massing/fsi_target", "max"),),
    "coverage_max": (("/massing/ground_coverage", "max"),),
    "road_width_min": tuple((f"/network/row_width_by_level/{lv}", "min") for lv in _LEVELS),
    "open_space_min": (("/open_space/ratio", "min"),),
    "setback_front": (("/street_edge/setback", "min"),),
    "parking_min": (("/mobility/parking/ratio_per_100m2", "min"),),
}

#: who set a value, as sent to the model
SET_BY = {
    "brief": "from brief",
    "precedent": "from precedent",
    "data": "from data",
    "default": "default",
    "user": "set by you",
}

#: who holds a cap, as sent to the model (never the clause text)
CAP_SOURCE = {"code": "the building rules", "user": "your limit", "default": "the site"}

#: Direct dependencies kept consistent after an edit (documented, deterministic):
#: ``(lower, upper)``: lower <= upper. When an edit breaks one, the parameter the designer did not
#: name moves (height_mean follows height_max down to 0.75 x the new maximum, as the code-limit
#: resolution does; height_max follows height_mean up; blocks likewise); when that one is locked
#: or capped, the named change stops at it instead.
DEPENDENCIES: tuple[tuple[str, str], ...] = (
    ("/massing/height_mean", "/massing/height_max"),
    ("/massing/height_min", "/massing/height_mean"),
    ("/blocks/size_min", "/blocks/size_max"),
)


@dataclass(frozen=True)
class Cap:
    bound: Literal["max", "min"]
    value: float
    source: str  # "code" | "user" | "default"


Caps = dict[str, list[Cap]]


def caps_from_limits(limits: Iterable[Any]) -> Caps:
    """Caps per parameter path from the hard limits applied at intent creation
    (``conflicts.collect_limits``)."""
    caps: Caps = {}
    for lim in limits:
        source = str(lim.provenance.get("source", "code"))
        for path, bound in LIMIT_PATHS.get(lim.kind, ()):
            caps.setdefault(path, []).append(Cap(bound, float(lim.value), source))
    return caps


@dataclass
class Entry:
    """One catalogue line (also what :func:`plan_edit` checks changes against)."""

    spec: ParamSpec
    node: dict[str, Any] | None  # None = optional parameter not on the intent yet
    value: Any
    unit: str | None
    set_by: str
    locked: bool
    lo: float | None
    hi: float | None
    #: who limits each end of the range (``None`` = schema range)
    lo_by: str | None = None
    hi_by: str | None = None
    frozen_by: str | None = None  # set by the code pack with unknown direction: fixed

    @property
    def path(self) -> str:
        return self.spec.path


def _set_by(prov: dict[str, Any]) -> str:
    source = prov.get("source", "default")
    if source == "user":
        note = str(prov.get("note", ""))
        return "brief" if note.lower().startswith("the brief") else "user"
    return str(source)


def _node(intent: dict[str, Any], path: str) -> dict[str, Any] | None:
    try:
        node = resolve(intent, path)
    except PatchError:
        return None
    return node if isinstance(node, dict) and "value" in node else None


def _wanted(spec: ParamSpec, text: str) -> bool:
    pattern = _HEADLINE_KEYWORDS.get(spec.path, spec.keywords)
    return pattern is None or re.search(pattern, text, re.I) is not None


def catalogue(
    intent: dict[str, Any], caps: Caps | None = None, text: str = "", *, every: bool = False
) -> list[Entry]:
    """Editable parameters of ``intent`` for the edit ``text`` (rarely edited ones only when the
    text mentions them; ``every``: all of them, for values edited on Review). Attractor
    positions, single streets or buildings are not editable here."""
    entries: list[Entry] = []
    for spec in SPECS:
        node = _node(intent, spec.path)
        if node is None and spec.absent is None:
            continue  # e.g. a street level this design has no streets of
        if not every and not _wanted(spec, text):
            continue
        value = node["value"] if node else spec.absent
        prov = (node or {}).get("provenance", {"source": "default"})
        entry = Entry(
            spec,
            node,
            value,
            (node or {}).get("unit") or spec.unit,
            _set_by(prov),
            bool((node or {}).get("locked")),
            spec.lo,
            spec.hi,
        )
        if prov.get("source") == "code" and isinstance(value, int | float):
            bound = CODE_BOUND.get(spec.path)
            if bound is None:
                entry.frozen_by = "code"
                entry.lo = entry.hi = float(value)
            else:
                _tighten(entry, Cap(bound, float(value), "code"))
        for cap in (caps or {}).get(spec.path, []):
            _tighten(entry, cap)
        entries.append(entry)
    return entries


def _tighten(entry: Entry, cap: Cap) -> None:
    if cap.bound == "max" and (entry.hi is None or cap.value <= entry.hi):
        entry.hi, entry.hi_by = cap.value, cap.source
    elif cap.bound == "min" and (entry.lo is None or cap.value >= entry.lo):
        entry.lo, entry.lo_by = cap.value, cap.source


def _num(value: float) -> str:
    return f"{value:g}"


def catalogue_line(entry: Entry) -> str:
    spec = entry.spec
    unit = "" if entry.unit in (None, "share", "score", "ratio", "spaces_per_100m2") else entry.unit
    if spec.options:
        allowed = "/".join(spec.options)
        value = str(entry.value)
    else:
        lo = _num(entry.lo) if entry.lo is not None else ""
        hi = _num(entry.hi) if entry.hi is not None else ""
        allowed = f"{lo}..{hi}"
        value = f"{_num(float(entry.value))} {unit}".strip()
    flags: list[str] = []
    if entry.set_by != "code":  # code-set values say only "limited by the building rules"
        flags.append(SET_BY.get(entry.set_by, "default"))
    if entry.locked:
        flags.append("locked")
    if entry.frozen_by:
        flags.append("limited by the building rules")
    for end, who in (("min", entry.lo_by), ("max", entry.hi_by)):
        if who:
            flags.append(f"{end} limited by {CAP_SOURCE.get(who, 'the building rules')}")
    if entry.set_by == "code" and not (entry.frozen_by or entry.lo_by or entry.hi_by):
        flags.append("limited by the building rules")
    return f"{spec.path}|{spec.label}|{value}|{allowed}|{'; '.join(flags)}"


def catalogue_text(entries: list[Entry]) -> str:
    head = "path|label|current|allowed (min..max or options)|flags"
    return "\n".join([head, *(catalogue_line(e) for e in entries)])


def catalogue_digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def estimate_tokens(text: str) -> int:
    """Rough token count (about 4 characters a token for this compact English/JSON mix)."""
    return math.ceil(len(text) / 4)


# ---------------------------------------------------------------------------------------------
# Prompt


@dataclass(frozen=True)
class FollowUp:
    """The designer answering a clarifying question: the original request, the question and the
    options offered with it (``(label, description)`` pairs; empty when none)."""

    request: str
    question: str
    options: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class EditPrompt:
    """Everything an edit reader may send (constitution VIII, 2.1.1)."""

    text: str
    catalogue: str
    follow_up: FollowUp | None = None

    def request_text(self) -> str:
        if self.follow_up is None:
            return f"Designer's request:\n{self.text}"
        offered = ""
        if self.follow_up.options:
            lines = "\n".join(
                f"- {label}: {description}" if description else f"- {label}"
                for label, description in self.follow_up.options
            )
            offered = f"Options you offered (the designer chose none of them):\n{lines}\n\n"
        return (
            f"Designer's earlier request:\n{self.follow_up.request}\n\n"
            f"Your question:\n{self.follow_up.question}\n\n"
            f"{offered}"
            f"Designer's answer:\n{self.text}"
        )

    def user_text(self) -> str:
        """The user turn: the catalogue and the request (schema and instructions are added by the
        providers that need them in the prompt)."""
        return f"Editable parameters:\n{self.catalogue}\n\n{self.request_text()}"

    def cache_text(self) -> str:
        return f"{self.request_text()}\0{catalogue_digest(self.catalogue)}"


def edit_schema_version() -> str:
    digest = hashlib.sha256(
        f"{edit_schema_json()}\n{EDIT_SYSTEM_PROMPT}\n{EDIT_INSTRUCTIONS}".encode()
    )
    return f"edit:{digest.hexdigest()[:12]}"


# ---------------------------------------------------------------------------------------------
# Applying a reading


@dataclass
class EditPlan:
    """The JSON patch for a reading, the change summary and what was held back."""

    patch: list[dict[str, Any]] = field(default_factory=list)
    changed: dict[str, Any] = field(default_factory=dict)
    explanations: list[str] = field(default_factory=list)
    dependencies: list[str] = field(default_factory=list)


_UNSET = object()


def _round(value: float, entry: Entry) -> float:
    unit = entry.unit
    if unit in ("count", "floors"):
        return float(round(value))
    if unit in ("share", "score"):
        return round(value, 3)
    if unit == "m2":
        return float(round(value))
    return round(value, 2 if unit == "ratio" else 1)


def _default_step(entry: Entry, current: float) -> float:
    if entry.unit in ("share", "score"):
        return 0.1
    if entry.unit in ("count", "floors"):
        return 1.0
    return abs(current) * 0.2 or 1.0


def _as_number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int | float):
        return float(value)
    if isinstance(value, str):
        match = re.fullmatch(r"\s*([-+]?\d+(?:\.\d+)?)\s*(%|m|m2|floors?|storeys?)?\s*", value)
        if match:
            number = float(match.group(1))
            suffix = match.group(2) or ""
            if suffix == "%":
                number /= 100
            elif suffix.startswith(("floor", "storey")):
                number *= FLOOR_M
            return number
    return None


def normalise_path(path: str) -> str:
    p = path.strip()
    if not p.startswith("/"):
        p = "/" + p.replace(".", "/")
    return p[: -len("/value")] if p.endswith("/value") else p


def _limit_text(who: str | None) -> str:
    return CAP_SOURCE.get(who or "code", "the building rules")


def _target(entry: Entry, change: EditChange) -> tuple[Any, str | None]:
    """The requested value (unclamped) or ``(_UNSET, why)`` when the change can't be read."""
    spec = entry.spec
    if spec.options:
        value = str(change.value).strip().lower() if change.value is not None else ""
        if change.op != "set" or value not in spec.options:
            return _UNSET, None
        return value, None
    current = float(entry.value)
    if change.op == "set":
        number = _as_number(change.value)
        return (_UNSET, None) if number is None else (number, None)
    if change.op == "scale":
        if change.factor is None or change.factor <= 0:
            return _UNSET, None
        return current * change.factor, None
    amount = _as_number(change.value)
    step = abs(amount) if amount is not None else _default_step(entry, current)
    return current + (step if change.op == "increase" else -step), None


def plan_edit(entries: list[Entry], reading: EditReading) -> EditPlan:
    """Deterministic application of a model reading to the catalogue (no patch built yet)."""
    by_path = {e.path: e for e in entries}
    plan = EditPlan()
    named: set[str] = set()
    for change in reading.changes:
        path = normalise_path(change.path)
        entry = by_path.get(path)
        if entry is None:
            continue  # not an editable parameter: never touched
        named.add(path)
        if entry.locked:
            plan.explanations.append(
                f"The {entry.spec.label} is locked, so it stays at {_show(entry, entry.value)}."
            )
            continue
        target, _ = _target(entry, change)
        if target is _UNSET:
            continue
        if not entry.spec.options:
            target = _clamp(entry, float(target), plan)
        if target == entry.value or (
            not entry.spec.options and math.isclose(float(target), float(entry.value))
        ):
            continue
        plan.changed[path] = target
    _keep_dependencies(by_path, plan, named)
    return plan


def _show(entry: Entry, value: Any) -> str:
    if isinstance(value, str):
        return f"'{value}'"
    unit = entry.unit
    if unit in ("share", "score") and 0 <= float(value) <= 1:
        return f"{round(float(value) * 100)}%"
    suffix = {"m": " m", "m2": " m²", "floors": " floors", "count": ""}.get(unit or "", "")
    return f"{float(value):g}{suffix}"


def _clamp(entry: Entry, target: float, plan: EditPlan) -> float:
    value = _round(target, entry)
    label = entry.spec.label
    if entry.frozen_by:
        plan.explanations.append(
            f"The {label} is set by the building rules, so it stays at {_show(entry, entry.value)}."
        )
        return float(entry.value)
    if entry.hi is not None and value > entry.hi:
        if entry.hi_by:
            plan.explanations.append(
                f"The {label} stops at {_show(entry, entry.hi)}: that is the most "
                f"{_limit_text(entry.hi_by)} allow{'s' if entry.hi_by == 'user' else ''}."
            )
        value = entry.hi
    if entry.lo is not None and value < entry.lo:
        if entry.lo_by:
            plan.explanations.append(
                f"The {label} stays at least {_show(entry, entry.lo)}: "
                f"{_limit_text(entry.lo_by)} require{'s' if entry.lo_by == 'user' else ''} it."
            )
        value = entry.lo
    return value


def _keep_dependencies(by_path: dict[str, Entry], plan: EditPlan, named: set[str]) -> None:
    for low_path, high_path in DEPENDENCIES:
        low, high = by_path.get(low_path), by_path.get(high_path)
        if low is None or high is None:
            continue
        lo_v = float(plan.changed.get(low_path, low.value))
        hi_v = float(plan.changed.get(high_path, high.value))
        if lo_v <= hi_v:
            continue
        # move the parameter the designer did not name, when it may move
        if high_path in named and low_path not in named and _movable(low):
            new = (
                _round(hi_v * 0.75, low)
                if high_path == "/massing/height_max"
                else _round(hi_v, low)
            )
            new = max(new, low.lo) if low.lo is not None else new
            if new <= hi_v:
                plan.changed[low_path] = new
                named.add(low_path)
                plan.dependencies.append(
                    f"The {low.spec.label} follows to {_show(low, new)} so it stays below the "
                    f"{high.spec.label}."
                )
                continue
        if low_path in named and high_path not in named and _movable(high):
            new = lo_v if high.hi is None else min(lo_v, high.hi)
            if new >= lo_v:
                plan.changed[high_path] = new
                named.add(high_path)
                plan.dependencies.append(
                    f"The {high.spec.label} follows to {_show(high, new)} so it stays above the "
                    f"{low.spec.label}."
                )
                continue
        # otherwise the named change stops at the other value
        if low_path in plan.changed and low_path in named:
            plan.changed[low_path] = hi_v
            plan.explanations.append(
                f"The {low.spec.label} stops at {_show(low, hi_v)}, the {high.spec.label}."
            )
        elif high_path in plan.changed:
            plan.changed[high_path] = lo_v
            plan.explanations.append(
                f"The {high.spec.label} stops at {_show(high, lo_v)}, the {low.spec.label}."
            )
        for path, entry in ((low_path, low), (high_path, high)):
            if path in plan.changed and plan.changed[path] == entry.value:
                del plan.changed[path]


def _movable(entry: Entry) -> bool:
    return not entry.locked and not entry.frozen_by


def quote(text: str) -> str:
    flat = " ".join(text.split())
    return flat if len(flat) <= QUOTE_CHARS else flat[: QUOTE_CHARS - 1].rstrip() + "…"


def build_patch(
    entries: list[Entry],
    plan: EditPlan,
    user_id: str,
    note: str,
) -> list[dict[str, Any]]:
    """RFC 6902 ``replace``/``add`` ops for the planned values; provenance ``user`` + ``note``."""
    by_path = {e.path: e for e in entries}
    patch: list[dict[str, Any]] = []
    for path, value in plan.changed.items():
        entry = by_path[path]
        prov = {"source": "user", "user_ref": {"user_id": user_id}, "note": note}
        if entry.node is None:
            node: dict[str, Any] = {"value": value, "provenance": prov}
            if entry.spec.unit and not entry.spec.options:  # a ParamNumber (RFC-0020)
                number = float(value)
                node = {
                    "value": int(number) if number.is_integer() else number,
                    "unit": entry.spec.unit,
                    "provenance": prov,
                    "locked": False,
                }
            patch.append({"op": "add", "path": path, "value": node})
            continue
        new_value: Any = value
        if not entry.spec.options and entry.unit in ("count", "floors", "m2"):
            new_value = int(value) if float(value).is_integer() else value
        patch.append(
            {
                "op": "replace",
                "path": path,
                "value": {**entry.node, "value": new_value, "provenance": prov},
            }
        )
    return patch


#: provenance note of a value edited on the Review screen
REVIEW_NOTE = "Changed on Review."


@dataclass
class ValuePatch:
    """A raw JSON patch from the web with the catalogue values turned into user changes."""

    patch: list[dict[str, Any]]
    summary: str
    #: nothing could change (locked, capped): why, in plain words
    notes: list[str] = field(default_factory=list)


def value_patch(
    intent: dict[str, Any], patch: list[dict[str, Any]], caps: Caps | None, user_id: str
) -> ValuePatch:
    """A patch the web sends for values edited in place (Review; ``replace <param>/value``):
    every op on a catalogue parameter becomes a ``set`` change applied like a chat edit (clamped
    to the schema range and the caps, locks and dependencies respected, ``user`` provenance
    "Changed on Review."); other ops pass through unchanged."""
    every = catalogue(intent, caps, every=True)
    by_path = {e.path: e for e in every}
    changes: list[EditChange] = []
    raw: list[dict[str, Any]] = []
    for op in patch:
        path = str(op.get("path") or "")
        param = normalise_path(path)
        if op.get("op") in ("replace", "add") and path.endswith("/value") and param in by_path:
            entry = by_path[param]
            value = op.get("value")
            if entry.locked:
                raise PingalaError(
                    "CONFLICT",
                    f"The {entry.spec.label} is locked, so it can't change here. Unlock it "
                    "first if you want to change it.",
                    detail=f"locked parameter {param}",
                )
            number = _as_number(value)
            if entry.spec.options:
                if str(value) not in entry.spec.options:
                    raise PingalaError(
                        "VALIDATION_FAILED",
                        f"The {entry.spec.label} can be one of: {', '.join(entry.spec.options)}.",
                    )
            elif number is None or (
                (entry.spec.lo is not None and number < entry.spec.lo)
                or (entry.spec.hi is not None and number > entry.spec.hi)
            ):
                raise PingalaError(
                    "VALIDATION_FAILED",
                    f"The {entry.spec.label} must be between {_num(entry.spec.lo or 0)} and "
                    f"{_num(entry.spec.hi or 0)}.",
                )
            changes.append(
                EditChange(path=param, op="set", value=value if value is not None else "")
            )
        else:
            raw.append(op)
    if not changes:
        return ValuePatch(raw, "")
    plan = plan_edit(every, EditReading(changes=changes))
    if not plan.changed and not raw:
        return ValuePatch([], "", plan.explanations or ["Nothing would change."])
    built = build_patch(every, plan, user_id, REVIEW_NOTE)
    parts = [f"Set {effect_text(every, plan)}."] if plan.changed else []
    parts += plan.explanations + plan.dependencies
    return ValuePatch([*built, *raw], " ".join(parts))


def balance_uses(intent: dict[str, Any], note: str, user_id: str) -> None:
    """Residential takes what the other uses leave (RFC-0016) after an edit changed them."""
    shares = (intent.get("uses") or {}).get("shares") or {}
    home = shares.get("residential")
    if not isinstance(home, dict):
        return
    others = sum(
        float(v.get("value") or 0.0) for k, v in shares.items() if k != "residential" and v
    )
    rest = round(max(0.0, 1.0 - others), 3)
    if not math.isclose(float(home.get("value") or 0.0), rest, abs_tol=1e-6):
        home["value"] = rest
        home["provenance"] = {
            "source": "user",
            "user_ref": {"user_id": user_id},
            "note": f"{note} Homes take the floor area the other uses leave.",
        }


def summary_text(reading: EditReading, plan: EditPlan) -> str:
    """``change_summary``: the understood sentence, what was held back, and what can't be done yet
    (after :data:`CANT_DO_MARKER`)."""
    parts = [reading.understood.strip()] if reading.understood.strip() else []
    parts += plan.explanations + plan.dependencies
    text = " ".join(p if p.endswith((".", "!", "?")) else f"{p}." for p in parts)
    if reading.unsupported and reading.unsupported.strip():
        text = f"{text} {CANT_DO_MARKER} {reading.unsupported.strip()}".strip()
    return text


# ---------------------------------------------------------------------------------------------
# Options for ambiguous requests (follow-up loop)

#: at most this many options are shown (the model is asked for 2-4)
MAX_OPTIONS = 4
#: label length shown (the model is asked for at most 8 words)
LABEL_WORDS = 8
#: the question shown with options when the model gave none
DEFAULT_OPTIONS_QUESTION = "Which of these did you mean?"

#: Ambiguity classes of a request (training data: option pick rates per class). First match wins;
#: deterministic, English keywords (other languages fall into "other").
AMBIGUITY_CLASSES: tuple[tuple[str, str], ...] = (
    ("density", r"\b(dens|crowd|cramp|packed|intens|sparse|compact)"),
    ("openness", r"\b(open|airy|spacious|breath|light(er)?\b|sky)"),
    ("urbanity", r"\b(urban|city|citylike|metropolit|lively|vibrant|buzz)"),
    ("greenery", r"\b(green|tree|park|garden|nature|leaf|shade)"),
    ("walkability", r"\b(walk|pedestrian|foot|stroll|cycl|bike)"),
    ("cars", r"\b(cars?|traffic|parking|vehicle|drive|driving)\b"),
    ("housing", r"\b(hous\w*|homes?|dwellings?|flats?|apartments?|units?)\b"),
    ("size", r"\b(bigger|larger|smaller|grand|massive|bulk|scale)"),
    ("height", r"\b(tall|high|low|short|floor|stor(e)?y|tower)"),
    ("streets", r"\b(street|road|lane|junction|block|grid)"),
)


def ambiguity_class(text: str) -> str:
    """The broad class of an edit request (``density``, ``openness`` ... or ``other``)."""
    lowered = text.lower()
    for name, pattern in AMBIGUITY_CLASSES:
        if re.search(pattern, lowered):
            return name
    return "other"


@dataclass
class ValidatedOption:
    """An option after pre-validation: its final values (``set`` changes of the plan, with the
    dependencies it pulls along) or, when nothing can change, ``disabled`` with the reason."""

    id: str
    label: str
    description: str
    changes: list[dict[str, Any]]
    disabled: bool = False
    reason: str | None = None
    notes: list[str] = field(default_factory=list)

    def as_json(self) -> dict[str, Any]:
        body: dict[str, Any] = {
            "id": self.id,
            "label": self.label,
            "description": self.description,
            "changes": self.changes,
        }
        if self.disabled:
            body["disabled"] = True
            body["reason"] = self.reason or "Nothing would change."
        if self.notes:
            body["notes"] = self.notes
        return body


def _short_label(label: str) -> str:
    words = label.split()
    text = " ".join(words[:LABEL_WORDS])
    return text.rstrip(".,;:") or "Option"


def _option_id(raw: str, index: int, used: set[str]) -> str:
    candidate = re.sub(r"[^a-z0-9_-]", "", raw.lower())[:16] or chr(ord("a") + index)
    while candidate in used:
        candidate = f"{candidate}{index}"
    used.add(candidate)
    return candidate


def effect_text(entries: list[Entry], plan: EditPlan) -> str:
    """The option's final values in plain words, e.g. "FSI 2.5 → 2; ground coverage 45% → 36%"."""
    by_path = {e.path: e for e in entries}
    parts = []
    for path, new in plan.changed.items():
        entry = by_path[path]
        parts.append(f"{entry.spec.label} {_show(entry, entry.value)} → {_show(entry, new)}")
    return "; ".join(parts)


def validate_options(entries: list[Entry], options: list[EditOption]) -> list[ValidatedOption]:
    """Pre-validate the model's options exactly as an applied edit would be: only catalogue
    paths, clamped to ranges and caps, locks respected, dependencies kept. Options whose final
    values are identical are merged (the first label wins); an option that can't change anything
    is kept disabled with the reason. At most :data:`MAX_OPTIONS`."""
    result: list[ValidatedOption] = []
    seen: dict[tuple[tuple[str, str], ...], ValidatedOption] = {}
    used: set[str] = set()
    for index, option in enumerate(options[:MAX_OPTIONS]):
        plan = plan_edit(entries, EditReading(changes=option.changes))
        notes = plan.explanations + plan.dependencies
        label = _short_label(option.label)
        description = " ".join(option.description.split())
        if plan.explanations:
            # clamped: the model's numbers may no longer hold; say what really changes
            effect = effect_text(entries, plan)
            description = f"{effect}. {plan.explanations[0]}" if effect else plan.explanations[0]
        elif not description:
            description = effect_text(entries, plan)
        oid = _option_id(option.id, index, used)
        if not plan.changed:
            result.append(
                ValidatedOption(
                    oid,
                    label,
                    description,
                    [],
                    disabled=True,
                    reason=" ".join(plan.explanations) or "Nothing would change with this design.",
                )
            )
            continue
        key = tuple(sorted((p, json.dumps(v)) for p, v in plan.changed.items()))
        if key in seen:
            continue  # identical after clamping: merged into the first
        validated = ValidatedOption(
            oid,
            label,
            description,
            [{"path": p, "op": "set", "value": v} for p, v in plan.changed.items()],
            notes=notes,
        )
        seen[key] = validated
        result.append(validated)
    return result


__all__ = [
    "AMBIGUITY_CLASSES",
    "CANT_DO_MARKER",
    "DEFAULT_OPTIONS_QUESTION",
    "DEPENDENCIES",
    "EDIT_INSTRUCTIONS",
    "EDIT_SYSTEM_PROMPT",
    "MAX_OPTIONS",
    "REVIEW_NOTE",
    "Cap",
    "Caps",
    "EditChange",
    "EditOption",
    "EditPlan",
    "EditPrompt",
    "EditReading",
    "Entry",
    "FollowUp",
    "ValidatedOption",
    "ValuePatch",
    "ambiguity_class",
    "balance_uses",
    "build_patch",
    "caps_from_limits",
    "catalogue",
    "catalogue_digest",
    "catalogue_text",
    "edit_schema_json",
    "edit_schema_version",
    "effect_text",
    "estimate_tokens",
    "normalise_path",
    "plan_edit",
    "quote",
    "summary_text",
    "validate_options",
    "value_patch",
]
