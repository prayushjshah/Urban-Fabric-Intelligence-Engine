"""Student 1 at run time: a brief to a UPS ``BriefSignals``, learned from the teacher.

**Schema-constrained by construction, not by hope.** The student never emits JSON. Each field is
assembled separately as a type-correct Python value and the whole thing goes through the generated
UPS ``BriefSignals`` (:func:`assemble`), so an output either validates or the offending field is
dropped and the rest still stands. There is no parse step that can fail and no invalid reading to
handle downstream.

**Numbers are chosen, not generated.** The numeric fields are filled by picking one of the numbers
the brief actually contains (:mod:`.text`: every number with the words around it becomes a
candidate) — so the student's numbers are exactly what the brief said, or absent. It cannot answer
4.7 to a brief that says 4.6. That is what makes exact match a reachable target rather than a hope.

**Every other field is a small classifier** over word features of the brief: a three-way ``true /
false / not said`` for the flags, a multiclass with an explicit *absent* class for the levels and
car access, one binary per named place, and an up / down / absent per feel dimension. All of them
are the same deterministic boosted trees as student 2, so the whole reader is one JSON file and a
numpy runtime, with no per-request token cost.

**Determinism.** A reading is cached on disk by ``sha256(brief text + model digest)``, so the
product path answers the same thing for the same brief for as long as the model is the same, and a
new model is a new cache.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np

from pingala_intent.distilled import DISTILLED_RUNTIME
from pingala_intent.distilled.text import (
    PLACE_ALIASES,
    Candidate,
    Vocabulary,
    as_field,
    candidates,
    place_slug,
)
from pingala_intent.distilled.trees import Binner, Classifier

if TYPE_CHECKING:  # the generated UPS model, imported lazily so this module stays cheap
    from pingala_schema.models import BriefSignals

#: the measurable dimensions a feel word may move (UPS ``FeelDimension.dimension``)
DIMENSIONS = ("height", "grain", "spacing", "open_space", "green", "pedestrian_share",
              "street_width", "intensity", "street_pattern")

STUDENT = "reader/1.0.0"
ABSENT = "-"

#: numeric fields the student fills by choosing one of the brief's own numbers
NUMERIC_FIELDS = ("fsi_target", "height_max_m", "storeys_max", "open_space_share")
#: fields with a small closed vocabulary, plus an explicit "not said"
ENUM_FIELDS: dict[str, tuple[str, ...]] = {
    "car_access": ("none", "limited", "full"),
    "density": ("low", "medium", "high"),
    "height": ("low", "medium", "high"),
}
#: three-state flags: said yes, said no, not said
FLAG_FIELDS = ("green", "courtyards", "arcades", "pedestrian_priority", "through_traffic",
               "cycling", "transit", "modern_twist")
#: fields that must be whole numbers when written
INTEGER_FIELDS = frozenset({"storeys_max"})

#: the reader's own measurable attributes: what "exact match" is scored on
MEASURABLE = (*NUMERIC_FIELDS, *ENUM_FIELDS, "places", "feel")


# ------------------------------------------------------------------------------ what a reading says


def density_tier(signals: Mapping[str, Any]) -> str:
    """A coarse density band, for the self-consistency measurement.

    Ten paraphrases of one brief must land in the same band. It reads the stated FSI first, then an
    amount that fixes how much is built, then the density level in words, then the intensity a feel
    word implies; with nothing at all it is ``unsaid``.
    """
    fsi = signals.get("fsi_target")
    if isinstance(fsi, int | float) and not isinstance(fsi, bool):
        for edge, name in ((0.75, "very_low"), (1.5, "low"), (3.0, "medium"), (5.0, "high")):
            if float(fsi) < edge:
                return name
        return "very_high"
    for q in signals.get("quantities") or []:
        if isinstance(q, Mapping) and q.get("kind"):
            return f"amount:{q['kind']}"
    level = signals.get("density")
    if level:
        return f"level:{level}"
    for f in signals.get("feel") or []:
        if isinstance(f, Mapping) and str(f.get("dimension")) == "intensity":
            return f"feel:{f.get('direction')}"
    return "unsaid"


def style_class(signals: Mapping[str, Any]) -> str:
    """The style a reading carries: the named places if any, else the feel dimensions, else none."""
    places = sorted({place_slug(str(p)) for p in (signals.get("precedent_places") or [])})
    if places:
        return "place:" + ",".join(places)
    feel = sorted({str(f.get("dimension")) for f in (signals.get("feel") or [])
                   if isinstance(f, Mapping) and f.get("dimension")})
    if feel:
        return "feel:" + ",".join(feel)
    return "none"


def measurable(signals: Mapping[str, Any]) -> dict[str, Any]:
    """The attributes exact match is scored on, in a comparable shape."""
    out: dict[str, Any] = {}
    for name in NUMERIC_FIELDS:
        value = signals.get(name)
        out[name] = (round(float(value), 4)
                     if isinstance(value, int | float) and not isinstance(value, bool) else None)
    for name in ENUM_FIELDS:
        out[name] = str(signals[name]) if signals.get(name) else None
    out["places"] = sorted({place_slug(str(p)) for p in (signals.get("precedent_places") or [])})
    out["feel"] = sorted({f"{f.get('dimension')}:{f.get('direction')}"
                          for f in (signals.get("feel") or []) if isinstance(f, Mapping)})
    return out


def exact_match(got: Mapping[str, Any], want: Mapping[str, Any]) -> dict[str, bool]:
    """Per measurable attribute, whether two readings agree exactly (absent counts as a value)."""
    a, b = measurable(got), measurable(want)
    return {name: a[name] == b[name] for name in MEASURABLE}


# ------------------------------------------------------------------------------ assembling


def assemble(parts: Mapping[str, Any]) -> tuple[BriefSignals, list[str]]:
    """A ``BriefSignals`` from field values, dropping whatever the schema refuses.

    This is the schema constraint: the student's output is *built* as the contract, not parsed into
    it. A field the schema rejects (a height below the UPS floor, say) is left out and said so, and
    the reading that comes back is always valid.
    """
    from pingala_schema.models import BriefSignals
    from pydantic import ValidationError

    body = {k: v for k, v in parts.items() if v not in (None, [], {})}
    dropped: list[str] = []
    for _ in range(len(body) + 1):
        try:
            return BriefSignals.model_validate(body), dropped
        except ValidationError as exc:
            names = [str(e["loc"][0]) for e in exc.errors() if e.get("loc")]
            if not names:
                return BriefSignals(), sorted({*dropped, *body})
            for name in names:
                body.pop(name, None)
                dropped.append(name)
    return BriefSignals(), sorted(set(dropped))


# ------------------------------------------------------------------------------ the model


@dataclass
class Head:
    """One classifier with its own binner (the features differ between heads)."""

    binner: Binner = field(default_factory=Binner)
    classifier: Classifier = field(default_factory=Classifier)

    def predict(self, x: np.ndarray) -> list[str]:
        if not self.classifier.classes or x.shape[0] == 0:
            return [ABSENT] * x.shape[0]
        return self.classifier.predict(self.binner.apply(x))

    def scores(self, x: np.ndarray) -> np.ndarray:
        return self.classifier.scores(self.binner.apply(x))

    def to_json(self) -> dict[str, Any]:
        return {"binner": self.binner.edges, "classifier": self.classifier.to_json()}

    @classmethod
    def from_json(cls, doc: Mapping[str, Any]) -> Head:
        return cls(Binner(list(doc.get("binner") or [])),
                   Classifier.from_json(doc.get("classifier") or {}))


@dataclass
class ReaderModel:
    """The trained brief reader: one vocabulary for the text, one for the number candidates, and a
    head per field."""

    words: Vocabulary = field(default_factory=Vocabulary)
    numbers: Vocabulary = field(default_factory=Vocabulary)
    numeric: dict[str, Head] = field(default_factory=dict)
    enums: dict[str, Head] = field(default_factory=dict)
    flags: dict[str, Head] = field(default_factory=dict)
    places: dict[str, Head] = field(default_factory=dict)
    feel: dict[str, Head] = field(default_factory=dict)
    teacher_model: str = ""
    teacher_prompt: str = ""
    trained_on: int = 0

    # -------------------------------------------------------------- reading

    def read(self, text: str) -> tuple[BriefSignals, dict[str, Any]]:
        """``(BriefSignals, how)``: the reading and a note of what the student chose."""
        parts: dict[str, Any] = {}
        how: dict[str, Any] = {}
        cands = candidates(text)
        for name, head in self.numeric.items():
            chosen = self._choose(head, name, cands)
            if chosen is not None:
                value = as_field(name, chosen.value)
                parts[name] = round(value) if name in INTEGER_FIELDS else float(value)
                how[name] = {"from_number": chosen.value, "unit": chosen.unit}
        row = self.words.text_row(text)[None, :]
        for name, head in self.enums.items():
            got = head.predict(row)[0]
            if got != ABSENT:
                parts[name] = got
        for name, head in self.flags.items():
            got = head.predict(row)[0]
            if got in ("true", "false"):
                parts[name] = got == "true"
        claimed = [slug for slug, head in self.places.items() if head.predict(row)[0] == "yes"]
        found = [slug for slug in claimed if named_in(text, slug)]
        if found:
            parts["precedent_places"] = [_place_name(slug) for slug in sorted(found)]
        if len(found) < len(claimed):
            how["places_not_in_the_brief"] = sorted(set(claimed) - set(found))
        feel = []
        for dim, head in self.feel.items():
            got = head.predict(row)[0]
            if got in ("up", "down"):
                feel.append({"dimension": dim, "direction": got})
        if feel:
            parts["feel"] = sorted(feel, key=lambda f: str(f["dimension"]))
        signals, dropped = assemble(parts)
        if dropped:
            how["dropped_by_schema"] = dropped
        return signals, how

    def _choose(self, head: Head, name: str, cands: Sequence[Candidate]) -> Candidate | None:
        """The brief's own number for this field, or ``None`` for "the brief did not say"."""
        if not cands or not head.classifier.classes:
            return None
        x = np.vstack([self.numbers.row(c.features()) for c in cands])
        scores = head.scores(x)
        classes = head.classifier.classes
        if "yes" not in classes:
            return None
        yes = classes.index("yes")
        margin = scores[:, yes] - (scores[:, classes.index("no")] if "no" in classes else 0.0)
        best = int(np.argmax(margin))
        return cands[best] if margin[best] > 0 else None

    # -------------------------------------------------------------- saving

    def digest(self) -> str:
        body = json.dumps(self.to_json(), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(body.encode()).hexdigest()[:12]

    def to_json(self) -> dict[str, Any]:
        return {
            "runtime": DISTILLED_RUNTIME, "student": STUDENT, "trained_on": self.trained_on,
            "teacher_model": self.teacher_model, "teacher_prompt": self.teacher_prompt,
            "words": self.words.terms, "numbers": self.numbers.terms,
            "numeric": {k: v.to_json() for k, v in self.numeric.items()},
            "enums": {k: v.to_json() for k, v in self.enums.items()},
            "flags": {k: v.to_json() for k, v in self.flags.items()},
            "places": {k: v.to_json() for k, v in self.places.items()},
            "feel": {k: v.to_json() for k, v in self.feel.items()},
        }

    @classmethod
    def from_json(cls, doc: Mapping[str, Any]) -> ReaderModel:
        def heads(key: str) -> dict[str, Head]:
            """One group of heads, refusing a malformed file rather than loading half a reader."""
            got = doc.get(key) or {}
            if not isinstance(got, Mapping):
                raise ValueError(f"'{key}' must be an object of heads, got {type(got).__name__}")
            for name, head in got.items():
                if not isinstance(head, Mapping):
                    raise ValueError(f"head '{key}.{name}' must be an object")
            return {k: Head.from_json(v) for k, v in got.items()}

        return cls(
            words=Vocabulary(list(doc.get("words") or [])),
            numbers=Vocabulary(list(doc.get("numbers") or [])),
            numeric=heads("numeric"), enums=heads("enums"), flags=heads("flags"),
            places=heads("places"), feel=heads("feel"),
            teacher_model=str(doc.get("teacher_model") or ""),
            teacher_prompt=str(doc.get("teacher_prompt") or ""),
            trained_on=int(doc.get("trained_on") or 0),
        )

    def provenance(self) -> dict[str, Any]:
        """A UPS ``Provenance`` naming the teacher this student learned from."""
        return {
            "source": "default",
            "note": (f"distilled:{STUDENT};teacher={self.teacher_model or 'unknown'};"
                     f"prompt={self.teacher_prompt or 'unknown'}"),
        }


#: the display name of a place slug the reader may name (the corpus vocabulary)
PLACE_NAMES: dict[str, str] = {
    "ahmedabad_pol": "Ahmedabad pol",
    "amsterdam_canal_ring": "Amsterdam canal ring",
    "barcelona_eixample": "Barcelona Eixample",
    "barcelona_superblocks": "Barcelona superblocks",
    "brooklyn": "Brooklyn brownstones",
    "copenhagen": "Copenhagen",
    "hong_kong": "Hong Kong",
    "jaipur": "Jaipur walled city",
    "london_georgian": "London Georgian squares",
    "manhattan": "Manhattan",
    "mumbai_fort": "Mumbai Fort",
    "paris_haussmann": "Paris Haussmann",
    "siena": "Siena",
    "singapore": "Singapore",
    "tokyo": "Tokyo",
    "venice": "Venice",
}


def _place_name(slug: str) -> str:
    return PLACE_NAMES.get(slug, slug.replace("_", " "))


def named_in(text: str, slug: str) -> bool:
    """Whether the brief's own words refer to this place.

    A named place is not a judgement: either the designer wrote the place down or they did not.
    Without this check a classifier can answer "Singapore" to "something cosy and green, low-rise,
    with courtyards" — and a place name drives the whole design toward that place's measured
    character, so an invented one is not a small error.

    It is deliberately generous: any of the place's aliases counts, which is wider than matching the
    display name, so the student keeps the places it finds through an unusual phrasing ("a Cerda
    grid", "the Grachtengordel", "brownstones") and loses only the ones the brief never mentioned.
    """
    low = " ".join(str(text).lower().replace("-", " ").replace("_", " ").split())
    if slug.replace("_", " ") in low:
        return True
    return any(needle in low for needle, known in PLACE_ALIASES.items() if known == slug)




# ------------------------------------------------------------------------------ saving


def save(model: ReaderModel, path: Path) -> str:
    from pingala_intent.distilled.trees import save_model

    return save_model(model.to_json(), path)


def load(path: Path) -> ReaderModel:
    return ReaderModel.from_json(json.loads(path.read_text(encoding="utf-8")))


PLACE_SLUGS = tuple(sorted(PLACE_NAMES))

__all__ = [
    "ABSENT",
    "DIMENSIONS",
    "ENUM_FIELDS",
    "FLAG_FIELDS",
    "MEASURABLE",
    "NUMERIC_FIELDS",
    "PLACE_NAMES",
    "PLACE_SLUGS",
    "STUDENT",
    "Head",
    "ReaderModel",
    "assemble",
    "density_tier",
    "exact_match",
    "load",
    "measurable",
    "named_in",
    "save",
    "style_class",
]
