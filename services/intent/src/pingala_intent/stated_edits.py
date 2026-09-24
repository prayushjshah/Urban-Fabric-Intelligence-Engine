"""Values a chat edit states outright, read like a brief (owner's rule: what the user states binds).

"Make it FSI 7", "max height 200 m", "make these perimeter blocks with courtyards" and "give me
Barcelona superblocks" name values, not directions. They are read deterministically here, with no
model, and applied as ``set`` changes through the edit catalogue (``edits.plan_edit``: locks, caps
and dependencies respected, ``user`` provenance), whichever reader read the rest of the edit:

- **FSI**, **maximum height** (metres, feet or storeys) and a stated **open-space share**
  ("30% open space", "make 35% of it parks"): the brief reader's own patterns
  (``signals.read_brief_rules``, ``signals.stated_height_max``, ``signals.read_open_space_share``);
- **a block typology** named in the kernel's typology vocabulary (``pingala_kernel.typology.WORDS``;
  the longest phrase wins: "perimeter blocks with courtyards" -> closed perimeter blocks);
- **superblocks** ("superblocks", "superilla"): ``network.superblock`` = 3 (RFC-0020);
- **a named place** of the measured library ("Barcelona", "Haussmann", "Manhattan";
  ``places.resolve``): its lead place's measured block form - block size, street-grid
  regularity, chamfered corners - and the typology the kernel reads for that place's name.

The language model never sees the library: the place's numbers are added here, server-side, to
what the model read (constitution 2.1.1: only the edit text and the catalogue are sent).
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from pingala_knowledge.store import SampleRecord

from pingala_intent.edits import EditChange
from pingala_intent.signals import read_brief_rules, signal_values, stated_height_max

FLOOR_M = 3.2
SUPERBLOCK_BLOCKS = 3
#: an edit asks for a building type only with a verb that sets one ("make these perimeter
#: blocks"); a type named in passing ("bump the towers up") refers to what is there
ASKS_FOR = r"\b(make|turn|change|switch|convert|use|give|want|build|replace|instead)\b"


@dataclass
class Stated:
    """What an edit states: the changes and a plain sentence for each group of them."""

    changes: list[EditChange] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def paths(self) -> set[str]:
        return {c.path for c in self.changes}

    def add(self, path: str, value: Any, reason: str) -> None:
        if path not in self.paths():
            self.changes.append(EditChange(path=path, op="set", value=value, reason=reason))


def _typology_named(text: str) -> tuple[str, str] | None:
    """``(typology, phrase)`` for the longest typology phrase in ``text`` (kernel vocabulary)."""
    from pingala_kernel import typology as kt

    best: tuple[int, str, str] | None = None
    for t, words in kt.WORDS.items():
        for w in words:
            if kt._phrase(text, w) and (best is None or len(w) > best[0]):
                best = (len(w), t, w)
    return (best[1], best[2]) if best else None


def _place_typology(record: SampleRecord) -> str | None:
    """The building type of this place's own **measured** blocks (RFC-0021,
    ``place_form.py``: the typology dataset's per-block labels), when one type leads clearly.

    The kernel's name list (``pingala_kernel.typology.PLACES``) is the fallback for a place whose
    blocks are not labelled; it is a vocabulary, not a measurement, so the data comes first."""
    from pingala_intent import place_form
    from pingala_intent.builder import NAMED_TYPOLOGY_SHARE

    form = place_form.load().for_record(record)
    dominant = form.dominant if form is not None else None
    if dominant is not None and dominant[1] >= NAMED_TYPOLOGY_SHARE:
        return dominant[0]
    from pingala_kernel import typology as kt

    where = f"{record.name} {record.city}".lower()
    for place, t in sorted(kt.PLACES.items(), key=lambda x: -len(x[0])):
        if place in where:
            return str(t)
    return None


def _metric(record: SampleRecord, analysis_id: str) -> float | None:
    from pingala_intent.estimate import metric_value

    got = metric_value(record, analysis_id)
    return None if got is None else got[0]


def _place_form(
    stated: Stated,
    text: str,
    library: Sequence[SampleRecord],
    corners: Callable[[str], dict[str, Any] | None] | None,
) -> None:
    from pingala_intent import places
    from pingala_intent.estimate import chamfer_of

    names = places.names_in(text, library, any_case=True)
    if not names:
        return
    named = places.resolve(names, library, read_brief_rules(text), text)
    if named is None:
        stated.notes.append(
            f"{', '.join(names)}: not in our data (no measured place of that name), so its "
            "form could not be applied."
        )
        return
    lead = named.lead
    if lead is None:
        stated.notes.append(
            f"{named.label}: {len(named.records)} measured places and none leads; name a "
            "neighbourhood to take its block form."
        )
        return
    where = named.lead_label
    parts: list[str] = []
    area = _metric(lead, "form.block.mean_area")
    if area is not None and area > 0:
        a = round(min(40000.0, max(200.0, area)))
        stated.add("/blocks/size_min", a, f"{where}: measured typical block")
        stated.add("/blocks/size_max", a, f"{where}: measured typical block")
        parts.append(f"blocks about {a:,} m2 (side about {math.sqrt(a):.0f} m)")
    entropy = _metric(lead, "form.network.orientation_entropy")
    if entropy is not None:
        org = round(max(0.0, min(1.0, (entropy - 0.35) / 0.6)), 2)
        stated.add("/network/organicness", org, f"{where}: measured street orientation")
        parts.append("a regular grid" if org <= 0.2 else "winding streets" if org >= 0.6 else "")
    c = corners(lead.id) if corners is not None else None
    if c:
        cut = chamfer_of(c)
        stated.add("/blocks/corner_chamfer_m", round(cut, 1), f"{where}: measured corners")
        if cut > 0:
            parts.append(f"{cut:.0f} m chamfered corners")
    typ = _place_typology(lead)
    if typ is not None:
        stated.add("/blocks/typology", typ, f"{where}: the place's block typology")
        parts.append(typ.replace("_", " ") + "s")
    said = ", ".join(p for p in parts if p)
    stated.notes.append(f"Took {where}'s measured form ({named.why}): {said}.")


def stated_changes(
    text: str,
    library: Sequence[SampleRecord] = (),
    corners: Callable[[str], dict[str, Any] | None] | None = None,
) -> Stated:
    """The values the edit ``text`` states (module doc); ``corners(sample_id)`` gives a place's
    measured block corners (``layer_stats``)."""
    out = Stated()
    s = signal_values(read_brief_rules(text))
    if s.get("fsi_target"):
        out.add("/massing/fsi_target", float(s["fsi_target"]), "stated FSI")
    height = stated_height_max(s, FLOOR_M)
    if height is not None:
        out.add("/massing/height_max", round(height[0], 1), f"stated maximum height {height[1]}")
    share = s.get("open_space_share")
    if isinstance(share, int | float) and 0 < float(share) <= 0.95:
        # "30% open space", "make 35% of it parks": a share the edit states outright
        out.add("/open_space/ratio", round(float(share), 3), f"stated open space {share:.0%}")
    named = _typology_named(text)
    if named is not None and re.search(ASKS_FOR, text.lower()):
        # "make these perimeter blocks", not "bump the towers up a few floors"
        out.add("/blocks/typology", named[0], f"named: {named[1]}")
    if "superblock" in (s.get("style_keywords") or []):
        out.add("/network/superblock", SUPERBLOCK_BLOCKS, "superblocks of 3 x 3 blocks")
        out.notes.append(
            "Superblocks: 3 x 3 blocks whose interior streets are calmed and whose perimeter "
            "streets carry the traffic (Barcelona's superilla)."
        )
    if library:
        _place_form(out, text, library, corners)
    return out


__all__ = ["SUPERBLOCK_BLOCKS", "Stated", "stated_changes"]
