"""M5 Intent mock (T031): rule-based stand-in for the Claude-backed intent engine.

Endpoints (contracts/module-interfaces.md, M5):

- ``POST /intents``: ``{brief_id, site_context_id, project_id?, brief_text?, user_limits?,
  site_context?, confidentiality?}`` → ``DesignIntent`` (``awaiting_review``) with conflicts,
  assumptions and the recorded ``brief_reading`` (RFC-0003).
- ``GET /intents/{id}``: the stored intent.
- ``POST /intents/{id}/edits``: ``{text, follow_up?}`` or ``{patch}`` → ``201`` child intent with
  ``parent_intent_id``, ``diff`` (RFC 6902), ``change_summary`` and ``affected_stages``; the parent
  is ``superseded``. A chat edit read by the language model (``edits.py``) may instead answer
  ``200`` without a child: ``{question, options?, allow_custom}`` (ambiguous: ask, don't guess;
  ``options`` are 2-4 pre-validated strategies, each ``{id, label, description, changes,
  disabled?, reason?}``; a picked option comes back as ``text`` + ``choice: {option_id, label,
  description, changes}`` and is applied without a model call; an answer in the designer's own
  words comes back as ``text`` with ``follow_up: {request, question, options}``) or
  ``{understood?, unsupported?, notes?}`` (nothing could change: locked, held by the building
  rules, or not possible yet). Headers ``X-Pingala-Edit-Reader`` / ``-Catalogue`` / ``-Class``
  name the reader, the catalogue digest and the request's ambiguity class (feedback loop).
- ``POST /intents/{id}/confirm``: status ``confirmed``.
- ``GET /intents/{id}/explain?path=``: plain-language explanation + provenance.
- ``POST /intents/{id}/brief-gap``: ``{variant, site_context?}`` → what the brief asked for vs what
  the variant gives, and the rule that holds it back (``gap.brief_gap``).

``POST``/``GET /intents`` carry ``X-Pingala-Reading-Fallback`` (``quota`` | ``unavailable`` |
``not_configured``) when the brief was read by the rule reader alone.

Keyword rules replace the LLM; conflicts against user limits and code constraints are computed
deterministically, as the real engine must do (research R6).
"""

from __future__ import annotations

import copy
import re
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal, NamedTuple, Protocol

from fastapi import FastAPI, Query, Request
from fastapi.responses import JSONResponse
from pingala_common.errors import PingalaError, not_found
from pingala_common.jsonpatch import PatchError, apply_patch, resolve, split_pointer
from pingala_common.service import create_service_app, respond
from pingala_knowledge.store import SampleRecord
from pingala_schema import iter_errors, new_id
from pingala_schema.factories import SEED_SAMPLES, design_intent, fid
from pingala_schema.invariants import InvariantViolation, check_locks_preserved
from pydantic import BaseModel, Field, model_validator

from pingala_intent.conflicts import binding_limits, collect_limits, mode_of
from pingala_intent.edits import (
    DEFAULT_OPTIONS_QUESTION,
    Caps,
    EditChange,
    EditPrompt,
    EditReading,
    FollowUp,
    ambiguity_class,
    balance_uses,
    build_patch,
    caps_from_limits,
    catalogue,
    catalogue_digest,
    catalogue_text,
    effect_text,
    normalise_path,
    plan_edit,
    quote,
    summary_text,
    validate_options,
    value_patch,
)
from pingala_intent.gap import brief_gap
from pingala_intent.signals import is_restricted, read_brief_rules, reading
from pingala_intent.stated_edits import stated_changes

ULID = r"^[0-9A-HJKMNP-TV-Z]{26}$"
#: Reader id of the mock's keyword reading (``version_stamp.intent_model`` of mock intents).
MOCK_READER = "rules:mock-keywords-v1"
#: Reader id of the rule-based chat edit (``text_to_patch``) and of a picked option (no model)
EDIT_RULES_READER = "rules:edit-rules-v1"
CHOICE_READER = "choice:pre-validated"
#: the lowest building height UPS allows (``DesignIntent.massing.height_*``)
MIN_HEIGHT_M = 3.0
#: Response headers of ``POST /intents/{id}/edits`` for the feedback loop (gateway records them):
#: who read the edit, the catalogue digest and the request's ambiguity class. Not in UPS.
EDIT_READER_HEADER = "X-Pingala-Edit-Reader"
EDIT_CATALOGUE_HEADER = "X-Pingala-Edit-Catalogue"
EDIT_CLASS_HEADER = "X-Pingala-Edit-Class"

#: Generator stages (1-8) that must re-run when a parameter group changes.
STAGES_BY_GROUP: dict[str, list[int]] = {
    "network": [1, 2, 3, 4, 5, 6, 7, 8],
    "mobility": [1, 8],
    "attractors": [2, 3, 4, 5, 6, 7, 8],
    "blocks": [3, 4, 5, 6, 7, 8],
    "massing": [4, 5, 6, 8],
    "street_edge": [5, 6],
    "facade": [6],
    "open_space": [3, 4, 5, 6, 7, 8],
    "uses": [4, 5, 6, 7, 8],
    "feel_targets": [4, 5, 6, 7],
    "headline": [4],
    "precedents": [1, 2, 3, 4, 5, 6, 7, 8],
    "locks": [1, 2, 3, 4, 5, 6, 7, 8],
}

LABELS: dict[str, str] = {
    "height_max": "maximum height",
    "height_min": "minimum height",
    "height_mean": "average height",
    "fsi_target": "target built intensity (FSI)",
    "ground_coverage": "ground coverage",
    "ratio": "open space share",
    "tree_cover_target": "tree cover target",
    "wwr_ground": "ground-floor glazing",
    "car_access_level": "car access",
    "pedestrian_only_share": "share of pedestrian-only streets",
    "hw_ratio": "street height-to-width ratio",
    "plot_amalgamation": "plot merging",
    "podium": "tower-on-podium choice",
}

SAMPLE_NAMES = {fid(f"sample:{s['key']}"): s["name"] for s in SEED_SAMPLES}


class CreateIntentRequest(BaseModel):
    brief_id: str = Field(pattern=ULID)
    site_context_id: str = Field(pattern=ULID)
    project_id: str | None = Field(default=None, pattern=ULID)
    brief_text: str | None = None
    user_limits: dict[str, Any] | None = None
    site_context: dict[str, Any] | None = None
    actor_user_id: str | None = Field(default=None, pattern=ULID)
    #: Brief confidentiality (RFC-0003): restricted readings are stored without free text.
    confidentiality: Literal["standard", "restricted"] = "standard"
    #: Design mode (RFC-0018): explore (the default) reports the code as a baseline; comply
    #: makes it binding. Recorded on the intent.
    mode: Literal["explore", "comply"] = "explore"


class BriefGapRequest(BaseModel):
    """``POST /intents/{id}/brief-gap``: a variant made from the intent, and its site."""

    variant: dict[str, Any]
    site_context: dict[str, Any] | None = None


class OfferedOption(BaseModel):
    """An option shown with the question (context for an answer in the designer's own words)."""

    label: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=400)


class FollowUpIn(BaseModel):
    """The designer answering a clarifying question: their earlier request, the question and the
    options offered with it (none chosen)."""

    request: str = Field(min_length=1, max_length=2_000)
    question: str = Field(min_length=1, max_length=500)
    options: list[OfferedOption] = Field(default_factory=list, max_length=4)


class ChoiceIn(BaseModel):
    """The designer picked a pre-validated option: its final values are applied directly (no
    model call), re-checked against this intent's catalogue."""

    option_id: str = Field(min_length=1, max_length=32)
    label: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=400)
    changes: list[EditChange] = Field(min_length=1, max_length=40)


class EditRequest(BaseModel):
    text: str | None = Field(default=None, min_length=1)
    patch: list[dict[str, Any]] | None = None
    actor_user_id: str | None = Field(default=None, pattern=ULID)
    #: set when ``text`` answers the question a previous edit asked (chat edits only)
    follow_up: FollowUpIn | None = None
    #: set when the designer picked one of the offered options (``text`` = the request)
    choice: ChoiceIn | None = None

    @model_validator(mode="after")
    def _one_of(self) -> EditRequest:
        if (self.text is None) == (self.patch is None):
            raise ValueError("send either 'text' or 'patch'")
        if self.follow_up is not None and self.text is None:
            raise ValueError("'follow_up' goes with 'text'")
        if self.choice is not None and (self.text is None or self.follow_up is not None):
            raise ValueError("'choice' goes with 'text' alone")
        return self


class EditReader(Protocol):
    """A language-model edit reader (``read_edit`` of the configured brief reader)."""

    async def __call__(self, prompt: EditPrompt, *, cache: bool = True) -> EditReading | None: ...


# ---------------------------------------------------------------------------------------------
# Brief interpretation


def _user_prov(user_id: str | None) -> dict[str, Any]:
    return {"source": "user", "user_ref": {"user_id": user_id or fid("user:brief-author")}}


def _set(intent: dict[str, Any], group: str, key: str, value: float | str) -> None:
    intent[group][key]["value"] = value


def interpret_brief(intent: dict[str, Any], text: str) -> list[str]:
    """Adjust headline parameters from brief keywords. Returns assumptions made."""
    t = text.lower()
    assumptions: list[str] = []
    if re.search(r"\b(tall|high[- ]rise|towers?)\b", t):
        intent["headline"]["height"]["value"] = "high"
        for key, value in (("height_min", 15), ("height_max", 60), ("height_mean", 36)):
            _set(intent, "massing", key, value)
        _set(intent, "massing", "fsi_target", 3.2)
    elif re.search(r"\b(low[- ]rise|village|low buildings)\b", t):
        intent["headline"]["height"]["value"] = "low"
        for key, value in (("height_min", 6), ("height_max", 12), ("height_mean", 9)):
            _set(intent, "massing", key, value)
        _set(intent, "massing", "fsi_target", 1.2)
    if re.search(r"\b(dense|compact)\b", t):
        intent["headline"]["density"]["value"] = "high"
    if re.search(r"\b(green|parks?|trees)\b", t):
        _set(intent, "open_space", "ratio", 0.25)
        _set(intent, "open_space", "tree_cover_target", 0.35)
    if re.search(r"\b(car[- ]free|pedestrian|walkable)\b", t):
        intent["mobility"]["car_access_level"]["value"] = "limited"
        _set(intent, "mobility", "pedestrian_only_share", 0.6)
        assumptions.append("Emergency and service vehicles can still reach every block.")
    if not text.strip():
        assumptions.append("The brief was empty, so balanced defaults were used.")
    return assumptions


def apply_limits(
    intent: dict[str, Any],
    user_limits: dict[str, Any] | None,
    site_context: dict[str, Any] | None,
    user_id: str | None,
) -> None:
    """Deterministic conflict detection: hard limits win (code limits only in Comply mode,
    RFC-0018) and are reported."""
    massing = intent["massing"]
    explore = intent.get("mode") == "explore"
    limits: list[tuple[str, float, dict[str, Any], str | None]] = []
    if user_limits and "height_max_m" in user_limits:
        limits.append(
            ("brief_vs_user_limit", float(user_limits["height_max_m"]), _user_prov(user_id), None)
        )
    for constraint in (site_context or {}).get("hard_constraints", []):
        if explore and constraint["provenance"].get("source") == "code":
            if constraint["kind"] == "height_max" and massing["height_max"]["value"] > float(
                constraint["value"]
            ):
                intent["conflicts"].append(
                    {
                        "id": fid(f"conflict:{intent['id']}:baseline:{constraint['id']}"),
                        "kind": "brief_vs_code",
                        "message": (
                            f"Buildings up to {massing['height_max']['value']:g} m: the local "
                            f"code allows at most {float(constraint['value']):g} m. Explore mode: "
                            "the code is not applied here; the design is reported against it."
                        ),
                        "affected_params": ["/massing/height_max"],
                        "resolution": "reported_as_baseline",
                        "constraint_ref": constraint["id"],
                    }
                )
            continue
        if constraint["kind"] == "height_max":
            kind = (
                "brief_vs_user_limit"
                if constraint["provenance"]["source"] == "user"
                else "brief_vs_code"
            )
            limits.append(
                (kind, float(constraint["value"]), constraint["provenance"], constraint["id"])
            )
    for kind, limit, provenance, constraint_id in sorted(limits, key=lambda item: item[1]):
        current = massing["height_max"]["value"]
        if current <= limit:
            continue
        source = "your height limit" if kind == "brief_vs_user_limit" else "the local code"
        conflict: dict[str, Any] = {
            "id": fid(f"conflict:{intent['id']}:{kind}:{limit}"),
            "kind": kind,
            "message": (
                f"The brief suggests buildings up to {current:g} m, but {source} allows "
                f"at most {limit:g} m. Heights will stop at {limit:g} m."
            ),
            "affected_params": ["/massing/height_max", "/massing/height_mean"],
            "resolution": "auto_resolved_by_constraint",
        }
        if constraint_id:
            conflict["constraint_ref"] = constraint_id
        intent["conflicts"].append(conflict)
        massing["height_max"].update(value=limit, provenance=copy.deepcopy(provenance))
        # never below the floor UPS allows, or a very low limit leaves no valid intent
        massing["height_mean"]["value"] = max(
            MIN_HEIGHT_M, min(massing["height_mean"]["value"], round(limit * 0.7, 1))
        )
        massing["height_min"]["value"] = min(
            massing["height_min"]["value"], massing["height_mean"]["value"]
        )


# ---------------------------------------------------------------------------------------------
# Chat edits


@dataclass(frozen=True)
class EditRule:
    pattern: str
    path: str
    change: Callable[[float | str], float | str]
    verb: str
    #: Skip the rule when this also matches (e.g. "don't merge plots" is not "merge plots").
    unless: str | None = None
    #: Value of an optional parameter the intent may not carry yet (absent = this value).
    absent: str | None = None
    #: Plain-language summary used instead of "<verb> the <label> from x to y".
    summary: str | None = None


def _scale(factor: float, lo: float, hi: float) -> Callable[[float | str], float | str]:
    return lambda v: round(min(hi, max(lo, float(v) * factor)), 2)


def _shift(delta: float) -> Callable[[float | str], float | str]:
    return lambda v: round(min(1.0, max(0.0, float(v) + delta)), 3)


#: RFC-0007 massing switches (``auto`` = the kernel chooses where the code pack permits; ``off``).
KEEP_PLOTS = (
    r"\b(keep (the )?plots? (small|separate|as (they are|drawn))|small plots|"
    r"(don'?t|do not|never) (merge|amalgamate|combine) (the )?plots?|"
    r"no (plot )?(merging|amalgamation)|without (plot )?(merging|amalgamation))\b"
)
MERGE_PLOTS = (
    r"\b((merge|amalgamate|combine) (the )?(small )?plots?|allow (plot )?(merging|amalgamation)|"
    r"(larger|bigger) plots)\b"
)
NO_PODIUMS = (
    r"\b(no podiums?|without (a |any )?podiums?|(don'?t|do not|never) (use|add|build) (a |any )?"
    r"podiums?|(drop|remove) (the )?podiums?)\b"
)
#: "more green", "make it greener", "add some trees"
MORE_GREEN = (
    r"\b(more green(ery)?|greener|more open space|more parks?|more trees|more planting|"
    r"more landscap\w+|add (some |a few )?(green(ery)?|parks?|trees|planting))\b"
)
#: "remove cars", "no cars inside", "pedestrian only"
NO_CARS = (
    r"\b(fewer cars|car[- ]free|no cars|remove (the )?cars|without cars|no (motor )?vehicles|"
    r"pedestrian[- ]only|traffic[- ]free|ban (the )?cars|get rid of (the )?cars|"
    r"take (the )?cars out|keep (the )?cars out)\b"
)
#: "make blocks smaller", "smaller blocks, more junctions", "finer grain"
SMALLER_BLOCKS = (
    r"\b(smaller|finer|tighter|shorter|narrower) blocks?\b|\bblocks? (a bit |a little )?smaller\b"
    r"|\bfiner[- ]grain(ed)?\b|\bbreak (up )?the blocks( up)?\b|\bmore junctions\b"
    r"|\bmore streets? through\b"
)
#: the mirror: "bigger blocks", "fewer junctions"
BIGGER_BLOCKS = (
    r"\b(bigger|larger|coarser|longer) blocks?\b|\bblocks? (a bit |a little )?bigger\b"
    r"|\bfewer junctions\b|\bcoarser[- ]grain(ed)?\b"
)
#: how much one "smaller blocks" / "bigger blocks" step moves the block size
BLOCK_STEP = 0.7
ALLOW_PODIUMS = (
    r"\b((allow|use|add|build) (a |the )?podiums?|towers? on (a )?podiums?|"
    r"podiums? (are|is) (fine|ok|okay|allowed))\b"
)

EDIT_RULES: list[EditRule] = [
    EditRule(r"\b(taller|higher)\b", "/massing/height_max", _scale(1.25, 3, 300), "Raised"),
    EditRule(r"\b(taller|higher)\b", "/massing/height_mean", _scale(1.25, 3, 300), "Raised"),
    EditRule(r"\b(lower|shorter)\b", "/massing/height_max", _scale(0.8, 3, 300), "Lowered"),
    EditRule(r"\b(lower|shorter)\b", "/massing/height_mean", _scale(0.8, 3, 300), "Lowered"),
    EditRule(
        r"\b(denser|more dense|more density)\b",
        "/massing/fsi_target",
        _scale(1.2, 0.1, 10),
        "Increased",
    ),
    EditRule(
        r"\b(less dense|lower density|sparser)\b",
        "/massing/fsi_target",
        _scale(0.8, 0.1, 10),
        "Reduced",
    ),
    EditRule(MORE_GREEN, "/open_space/ratio", _shift(0.05), "Increased"),
    EditRule(MORE_GREEN, "/open_space/tree_cover_target", _shift(0.1), "Increased"),
    EditRule(
        r"\b(less green|fewer parks?|fewer trees|less open space)\b",
        "/open_space/ratio",
        _shift(-0.05),
        "Reduced",
    ),
    EditRule(NO_CARS, "/mobility/car_access_level", lambda v: "none", "Changed"),
    # block grain: "make blocks smaller" / "bigger blocks" moves both ends of the block size
    # together, so the smallest never passes the largest (``edits.DEPENDENCIES``)
    EditRule(
        SMALLER_BLOCKS, "/blocks/size_min", _scale(BLOCK_STEP, 200, 40000), "Reduced",
        unless=BIGGER_BLOCKS,
    ),
    EditRule(
        SMALLER_BLOCKS, "/blocks/size_max", _scale(BLOCK_STEP, 200, 40000), "Reduced",
        unless=BIGGER_BLOCKS,
    ),
    EditRule(
        BIGGER_BLOCKS, "/blocks/size_min", _scale(1 / BLOCK_STEP, 200, 40000), "Increased",
        unless=SMALLER_BLOCKS,
    ),
    EditRule(
        BIGGER_BLOCKS, "/blocks/size_max", _scale(1 / BLOCK_STEP, 200, 40000), "Increased",
        unless=SMALLER_BLOCKS,
    ),
    EditRule(
        r"\b(more glass|more transparent|more glazing)\b",
        "/facade/wwr_ground",
        _shift(0.1),
        "Increased",
    ),
    EditRule(
        KEEP_PLOTS,
        "/massing/plot_amalgamation",
        lambda v: "off",
        "Changed",
        absent="auto",
        summary="Plots stay small: none are merged.",
    ),
    EditRule(
        MERGE_PLOTS,
        "/massing/plot_amalgamation",
        lambda v: "auto",
        "Changed",
        unless=KEEP_PLOTS,
        absent="auto",
        summary="Plots may be merged where the local code then permits more floor area.",
    ),
    EditRule(
        NO_PODIUMS,
        "/massing/podium",
        lambda v: "off",
        "Changed",
        absent="auto",
        summary="No podiums: every building stands on the ground.",
    ),
    EditRule(
        ALLOW_PODIUMS,
        "/massing/podium",
        lambda v: "auto",
        "Changed",
        unless=NO_PODIUMS,
        absent="auto",
        summary="Towers may stand on a parking podium where the local code permits it.",
    ),
]


def _label(path: str) -> str:
    key = split_pointer(path)[-1]
    return LABELS.get(key, key.replace("_", " "))


def _fmt(value: float | str, unit: str | None) -> str:
    if isinstance(value, str):
        return f"'{value}'"
    suffix = {"m": " m", "share": "", "ratio": ""}.get(unit or "", "")
    return f"{value:g}{suffix}"


def text_to_patch(
    intent: dict[str, Any], text: str, user_id: str | None, note: str | None = None
) -> tuple[list[dict[str, Any]], list[str]]:
    """Rule-based chat edit (the fallback when no language model reads edits). ``note`` goes on the
    provenance of changed values (the quoted request)."""
    lowered = text.lower()
    prov = _user_prov(user_id)
    if note:
        prov["note"] = note
    patch: list[dict[str, Any]] = []
    summary: list[str] = []
    #: rules that matched the words but could not move the value (already at its end of the range)
    stuck: list[str] = []
    for rule in EDIT_RULES:
        if not re.search(rule.pattern, lowered):
            continue
        if rule.unless and re.search(rule.unless, lowered):
            continue
        op = "replace"
        try:
            param = resolve(intent, rule.path)
        except PatchError:
            if rule.absent is None:
                raise
            op, param = "add", {"value": rule.absent, "locked": False}
        if param.get("locked"):
            raise PingalaError(
                "CONFLICT",
                f"The {_label(rule.path)} is locked, so this edit can't change it. Unlock it first "
                "if you want to change it.",
                detail=f"locked parameter {rule.path}",
            )
        new_value = rule.change(param["value"])
        if new_value == param["value"]:
            stuck.append(
                f"The {_label(rule.path)} is already at "
                f"{_fmt(param['value'], param.get('unit'))}, as far as it goes, so this edit "
                "changes nothing."
            )
            continue
        updated = {**param, "value": new_value, "provenance": copy.deepcopy(prov)}
        patch.append({"op": op, "path": rule.path, "value": updated})
        unit = param.get("unit")
        summary.append(
            rule.summary
            or f"{rule.verb} the {_label(rule.path)} from {_fmt(param['value'], unit)} "
            f"to {_fmt(new_value, unit)}."
        )
    if not patch:
        # an edit that was understood but cannot be honoured says so, instead of "not understood"
        raise PingalaError(
            "VALIDATION_FAILED",
            " ".join(dict.fromkeys(stuck))
            if stuck
            else (
                "We couldn't turn that into a design change. Try something like 'make the "
                "buildings taller', 'more green space' or 'fewer cars'."
            ),
        )
    return patch, summary


def affected_stages(patch: list[dict[str, Any]]) -> list[int]:
    stages: set[int] = set()
    for op in patch:
        for pointer in (op["path"], op.get("from")):
            if pointer:
                parts = split_pointer(pointer)
                stages.update(STAGES_BY_GROUP.get(parts[0] if parts else "", range(1, 9)))
    return sorted(stages)


# ---------------------------------------------------------------------------------------------
# Explanations


_LEVEL_TEXT = {
    "local": "Data from the site's own city.",
    "region": "Data from the site's region or climate.",
    "global": "Data from all our places.",
}


def _data_scope(provenance: Mapping[str, Any]) -> str:
    ref = provenance.get("data_ref") or {}
    level = _LEVEL_TEXT.get(str(ref.get("level")), "")
    q25, q75 = ref.get("q25"), ref.get("q75")
    spread = (
        f" Typical range {q25:g} to {q75:g}."
        if isinstance(q25, int | float) and isinstance(q75, int | float) and q75 > q25
        else ""
    )
    return f"{level}{spread}".strip()


def explain(
    intent: dict[str, Any], path: str, names: Mapping[str, str] | None = None
) -> dict[str, Any]:
    pointer = path[: -len("/value")] if path.endswith("/value") else path
    try:
        node = resolve(intent, pointer)
    except PatchError:
        raise not_found("parameter") from None
    if not isinstance(node, dict) or "provenance" not in node:
        raise PingalaError(
            "VALIDATION_FAILED",
            "Pick a single parameter to explain, for example the maximum height.",
            detail=f"{path} has no provenance",
        )
    provenance = node["provenance"]
    value = node.get("value")
    statement = (
        f"The {_label(pointer)} is {_fmt(value, node.get('unit'))}."
        if value is not None
        else f"This {_label(pointer)} is part of the design."
    )
    source = provenance["source"]
    if source == "precedent":
        parts = [
            f"{(names or SAMPLE_NAMES).get(ref['sample_id'], 'a library precedent')} "
            f"({round(ref['weight'] * 100)}%)"
            for ref in provenance["precedent_refs"]
        ]
        rationale = "Blended from the precedents you matched: " + ", ".join(parts) + "."
    elif source == "data":  # RFC-0014: measured data, with where it came from
        rationale = (
            f"{provenance.get('note') or 'Measured from our data.'} {_data_scope(provenance)}"
        )
    elif source == "code" and intent.get("mode") == "explore":
        ref = provenance["code_ref"]
        rationale = (
            f"Taken from {ref['pack'].upper()} {ref['clause']} because no data answered. Explore "
            "mode: the code is a baseline here, not a limit."
        )
    elif source == "code":
        ref = provenance["code_ref"]
        rationale = (
            f"Required by {ref['pack'].upper()} {ref['clause']}. Local code limits always win."
        )
        if provenance.get("data_ref") and provenance.get("note"):
            rationale += f" {provenance['note']}"
    elif source == "user":
        note = str(provenance.get("note") or "")
        rationale = (
            note
            if note.lower().startswith("the brief")
            else "You set this value, so the generator keeps it."
        )
    elif provenance.get("note"):
        rationale = str(provenance["note"])
    else:
        rationale = "A standard starting value. Change it if it doesn't fit your brief."
    out: dict[str, Any] = {
        "path": pointer,
        "statement": statement,
        "rationale": rationale,
        "provenance": provenance,
    }
    basis = (intent.get("massing") or {}).get("fsi_basis")
    if pointer == "/massing/fsi_target" and isinstance(basis, dict):
        # RFC-0018: every tier considered, in order, with the factors that had no data
        out["reasoning"] = [
            {k: step[k] for k in ("tier", "status", "note", "ask") if k in step}
            for step in basis.get("chain", [])
        ]
    return out


# ---------------------------------------------------------------------------------------------
# App


def _require_valid(intent: dict[str, Any]) -> None:
    errors = [
        f"{'/'.join(map(str, e.absolute_path))}: {e.message}"
        for e in iter_errors("DesignIntent", intent)
    ]
    if errors:
        raise PingalaError(
            "VALIDATION_FAILED",
            "That change would make the design intent invalid (a value is out of range or the "
            "wrong type). Adjust the value and try again.",
            detail="; ".join(errors[:5]),
        )


#: Response header naming why the brief was read by the rule reader alone (``quota`` |
#: ``unavailable`` | ``not_configured``); absent when the language model read it. Not in UPS yet
#: (RFC needed: ``BriefReading.fallback_reason``), so it travels beside the intent.
READING_FALLBACK_HEADER = "X-Pingala-Reading-Fallback"


class Interpreted(NamedTuple):
    """An interpreter's result: the intent and, when the model was not used, why."""

    intent: dict[str, Any]
    reading_fallback: str | None = None


Interpreter = Callable[[CreateIntentRequest], Awaitable[dict[str, Any] | Interpreted]]


async def mock_interpret(body: CreateIntentRequest) -> dict[str, Any]:
    intent = design_intent("mock", status="awaiting_review")
    intent.update(
        id=new_id(),
        project_id=body.project_id
        or (body.site_context or {}).get("project_id")
        or fid("project:demo"),
        brief_id=body.brief_id,
        site_context_id=body.site_context_id,
    )
    for conflict in intent["conflicts"]:
        conflict["id"] = fid(f"conflict:{intent['id']}:{conflict['id']}")
    intent["assumptions"] += interpret_brief(intent, body.brief_text or "")
    intent["version_stamp"]["intent_model"] = MOCK_READER
    intent["brief_reading"] = reading(
        body.brief_id,
        read_brief_rules(body.brief_text or ""),
        MOCK_READER,
        confidentiality=body.confidentiality,
    )
    intent["mode"] = body.mode
    apply_limits(intent, body.user_limits, body.site_context, body.actor_user_id)
    return intent


def create_app() -> FastAPI:
    return build_app(mock=True, interpret=mock_interpret)


def build_app(
    *,
    mock: bool,
    interpret: Interpreter,
    names: Mapping[str, str] | None = None,
    description: str = "",
    edit_reader: EditReader | None = None,
    edit_reader_id: str | None = None,
    library: Callable[[], Sequence[SampleRecord]] | None = None,
    corners: Callable[[str], dict[str, Any] | None] | None = None,
) -> FastAPI:
    """M5 routes shared by the mock and the real service; only brief interpretation and the chat
    edit reader differ (``edit_reader`` = ``None``: the rule-based ``text_to_patch`` alone).
    ``library`` / ``corners``: the measured places and their block corners a chat edit that names
    a place takes its form from (``stated_edits``)."""
    app = create_service_app("intent", mock=mock, description=description)
    intents: dict[str, dict[str, Any]] = {}
    fallbacks: dict[str, str] = {}
    #: status of a version before an edit replaced it (restored by ``reopen``: Undo)
    prior_status: dict[str, str] = {}
    #: hard limits per intent (from its site and brief limits), so chat edits respect the caps
    caps_by_intent: dict[str, Caps] = {}

    def get(intent_id: str) -> dict[str, Any]:
        intent = intents.get(intent_id)
        if intent is None:
            raise not_found("design intent")
        return intent

    def with_reading(response: JSONResponse, intent_id: str) -> JSONResponse:
        reason = fallbacks.get(intent_id)
        if reason:
            response.headers[READING_FALLBACK_HEADER] = reason
        return response

    async def read_edit(
        parent: dict[str, Any], body: EditRequest, caps: Caps, meta: dict[str, str]
    ) -> tuple[list[dict[str, Any]], str] | dict[str, Any]:
        """A chat edit as ``(patch, change_summary)``, or a reply without a child intent
        (``{"question", "options"?, "allow_custom"?}`` or ``{"understood"?, "unsupported"?,
        "notes"?}``). ``meta`` receives the reader id, the catalogue digest and the class."""
        text = body.text or ""
        follow = body.follow_up
        restricted = is_restricted(parent)
        # restricted projects: no free text (the request) on the stored values
        note = "Changed by a chat edit." if restricted else f'From the edit "{quote(text)}".'
        user_id = body.actor_user_id or fid("user:brief-author")
        request_words = f"{follow.request} {text}" if follow else text
        meta["class"] = ambiguity_class(request_words)
        entries = catalogue(parent, caps, request_words)
        meta["catalogue"] = catalogue_digest(catalogue_text(entries))
        # values the edit states outright (FSI, height, typology, superblocks, a named place's
        # measured form) bind whichever reader reads the rest (``stated_edits``)
        said = stated_changes(text, library() if library is not None else (), corners)
        every = catalogue(parent, caps, request_words, every=True)

        def with_stated(reading: EditReading) -> EditReading:
            have = {normalise_path(c.path) for c in reading.changes}
            extra = [c for c in said.changes if c.path not in have]
            if not extra:
                return reading
            return reading.model_copy(update={"changes": [*reading.changes, *extra]})

        if body.choice is not None:
            # a picked option: its pre-validated values, re-checked here (no model call)
            meta["reader"] = CHOICE_READER
            choice = body.choice
            reading = EditReading(
                understood=choice.description or choice.label,
                changes=list(choice.changes),
            )
            plan = plan_edit(entries, reading)
            if not plan.changed:
                raise PingalaError(
                    "CONFLICT",
                    "That choice no longer changes anything in this version. Describe the change "
                    "again.",
                )
            summary = f"{choice.label}: {summary_text(reading, plan)}"
            return build_patch(entries, plan, user_id, note), summary
        if edit_reader is not None:
            meta["reader"] = edit_reader_id or "model"
            prompt = EditPrompt(
                text,
                catalogue_text(entries),
                FollowUp(
                    follow.request,
                    follow.question,
                    tuple((o.label, o.description) for o in follow.options),
                )
                if follow
                else None,
            )
            # restricted projects: edit readings are never cached
            edit_reading = await edit_reader(prompt, cache=not restricted)
            if edit_reading is not None and edit_reading.options:
                offered = validate_options(entries, edit_reading.options)
                enabled = [o for o in offered if not o.disabled]
                if len(offered) == 1 and enabled:
                    # one meaning left once clamped and merged: apply it (nothing to choose)
                    only = enabled[0]
                    edit_reading = EditReading(
                        understood=only.description,
                        changes=[EditChange.model_validate(c) for c in only.changes],
                    )
                elif enabled:
                    return {
                        "question": (edit_reading.question or "").strip()
                        or DEFAULT_OPTIONS_QUESTION,
                        "options": [o.as_json() for o in offered],
                        "allow_custom": True,
                    }
                else:
                    # every option is impossible under the locks and limits: explain
                    reasons = list(dict.fromkeys(o.reason or "" for o in offered if o.reason))
                    return {"notes": reasons or ["Nothing can change with the current limits."]}
            if edit_reading is not None:
                edit_reading = with_stated(edit_reading)
                plan = plan_edit(every, edit_reading)
                if plan.changed:
                    patch = build_patch(every, plan, user_id, note)
                    return patch, " ".join([summary_text(edit_reading, plan), *said.notes])
                if edit_reading.question and edit_reading.question.strip():
                    return {"question": edit_reading.question.strip(), "allow_custom": True}
                # nothing changes: say why (locked, a limit, not possible yet, or the model's own
                # explanation, e.g. "already at your height limit")
                reply: dict[str, Any] = {}
                if plan.explanations:
                    reply["notes"] = plan.explanations
                elif edit_reading.understood.strip():
                    reply["understood"] = edit_reading.understood.strip()
                if (edit_reading.unsupported or "").strip():
                    reply["unsupported"] = (edit_reading.unsupported or "").strip()
                if reply:
                    return reply
                # an empty reading: the rules may still recognise the words
        meta["reader"] = EDIT_RULES_READER
        stated_patch: list[dict[str, Any]] = []
        stated_summary: list[str] = []
        if said.changes:
            plan = plan_edit(every, EditReading(changes=said.changes))
            if plan.changed:
                stated_patch = build_patch(every, plan, user_id, note)
                stated_summary = [
                    f"Set {effect_text(every, plan)}.",
                    *said.notes,
                    *plan.explanations,
                    *plan.dependencies,
                ]
            elif plan.explanations:
                return {"notes": plan.explanations}
        try:
            patch, summary = text_to_patch(parent, request_words, body.actor_user_id, note)
        except PingalaError:
            if not stated_patch:
                if said.notes:
                    return {"notes": said.notes}
                raise
            patch, summary = [], []
        taken = {op["path"] for op in stated_patch}
        patch = [*stated_patch, *(op for op in patch if op["path"] not in taken)]
        return patch, " ".join([*stated_summary, *summary])

    def with_edit_meta(response: JSONResponse, meta: dict[str, str]) -> JSONResponse:
        for key, header in (
            ("reader", EDIT_READER_HEADER),
            ("catalogue", EDIT_CATALOGUE_HEADER),
            ("class", EDIT_CLASS_HEADER),
        ):
            if meta.get(key):
                response.headers[header] = meta[key]
        return response

    @app.post("/intents", status_code=201)
    async def create_intent(body: CreateIntentRequest, request: Request) -> JSONResponse:
        result = await interpret(body)
        intent, reason = (
            (result.intent, result.reading_fallback)
            if isinstance(result, Interpreted)
            else (result, None)
        )
        _require_valid(intent)
        intents[intent["id"]] = intent
        # chat edits respect only the limits that bind in the intent's mode (RFC-0018)
        caps_by_intent[intent["id"]] = caps_from_limits(
            binding_limits(
                collect_limits(
                    body.site_context,
                    body.user_limits,
                    body.actor_user_id or fid("user:brief-author"),
                ),
                mode_of(intent),
            )
        )
        if reason:
            fallbacks[intent["id"]] = reason
        return with_reading(respond(request, "DesignIntent", intent, status_code=201), intent["id"])

    @app.get("/intents/{intent_id}")
    async def get_intent(intent_id: str, request: Request) -> JSONResponse:
        return with_reading(respond(request, "DesignIntent", get(intent_id)), intent_id)

    @app.post("/intents/{intent_id}/brief-gap")
    async def brief_gap_route(intent_id: str, body: BriefGapRequest) -> dict[str, Any]:
        """Asked vs delivered for a generated variant of this intent (plain language)."""
        intent = get(intent_id)
        if body.variant.get("intent_id") != intent_id:
            raise PingalaError(
                "VALIDATION_FAILED", "That design was not made from this intent. Pick its intent."
            )
        return brief_gap(intent, body.variant, body.site_context)

    @app.post("/intents/{intent_id}/edits", status_code=201)
    async def edit_intent(intent_id: str, body: EditRequest, request: Request) -> JSONResponse:
        parent = get(intent_id)
        if parent["status"] == "superseded":
            raise PingalaError(
                "CONFLICT",
                "This version of the intent has already been replaced by a newer edit. "
                "Edit the latest version instead.",
            )
        meta: dict[str, str] = {}
        if body.text is not None:
            read = await read_edit(parent, body, caps_by_intent.get(intent_id, {}), meta)
            if isinstance(read, dict):
                # a clarifying question (with options), or nothing could change: no child intent
                return with_edit_meta(JSONResponse(read, status_code=200), meta)
            patch, change_summary = read
        else:
            patch = body.patch or []
            if not patch:
                raise PingalaError("VALIDATION_FAILED", "The edit is empty. Describe a change.")
            # values edited in place (Review): catalogue values become user changes, clamped and
            # with user provenance, like a chat edit (RFC-0020 / ui-disclosure Review)
            edited = value_patch(
                parent,
                patch,
                caps_by_intent.get(intent_id, {}),
                body.actor_user_id or fid("user:brief-author"),
            )
            if edited.notes:
                return JSONResponse({"notes": edited.notes}, status_code=200)
            patch = edited.patch
            change_summary = edited.summary or (
                "Changed " + ", ".join(sorted({_label(op["path"]) for op in patch})) + "."
            )
        child = apply_patch(parent, patch)
        if any(str(op.get("path", "")).startswith("/uses/shares/") for op in patch):
            who = body.actor_user_id or fid("user:brief-author")
            balance_uses(child, "Changed by an edit.", who)
        try:
            check_locks_preserved(parent, child)
        except InvariantViolation as exc:
            raise PingalaError(
                "CONFLICT",
                "This edit would change a locked value. Unlock it first if you want to change it.",
                detail=str(exc),
            ) from exc
        child.update(
            id=new_id(),
            parent_intent_id=parent["id"],
            diff=patch,
            change_summary=change_summary,
            affected_stages=affected_stages(patch),
            status="awaiting_review",
        )
        _require_valid(child)
        prior_status[parent["id"]] = parent["status"]
        parent["status"] = "superseded"
        intents[child["id"]] = child
        caps_by_intent[child["id"]] = caps_by_intent.get(intent_id, {})
        return with_edit_meta(respond(request, "DesignIntent", child, status_code=201), meta)

    @app.post("/intents/{intent_id}/reopen")
    async def reopen_intent(intent_id: str, request: Request) -> JSONResponse:
        """Undo: the replaced version becomes the working one again (its status before it was
        replaced) and the versions made from it are replaced instead. Idempotent."""
        intent = get(intent_id)
        if intent["status"] == "superseded":
            intent["status"] = prior_status.pop(intent_id, "confirmed")
            for other in intents.values():
                if other.get("parent_intent_id") == intent_id and other["status"] != "superseded":
                    prior_status[other["id"]] = other["status"]
                    other["status"] = "superseded"
        return respond(request, "DesignIntent", intent)

    @app.post("/intents/{intent_id}/confirm")
    async def confirm_intent(intent_id: str, request: Request) -> JSONResponse:
        intent = get(intent_id)
        if intent["status"] == "superseded":
            raise PingalaError(
                "CONFLICT",
                "This version was replaced by a newer edit. Review and confirm the latest version.",
            )
        intent["status"] = "confirmed"
        return respond(request, "DesignIntent", intent)

    @app.get("/intents/{intent_id}/explain")
    async def explain_intent(
        intent_id: str, path: str = Query(min_length=1, pattern="^/")
    ) -> dict[str, Any]:
        return explain(get(intent_id), path, names)

    return app


__all__ = [
    "READING_FALLBACK_HEADER",
    "BriefGapRequest",
    "CreateIntentRequest",
    "Interpreted",
    "build_app",
    "create_app",
]
