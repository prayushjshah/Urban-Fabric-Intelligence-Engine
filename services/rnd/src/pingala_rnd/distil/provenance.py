"""Provenance for a distilled value: it says the teacher produced it, and which teacher.

**The guardrail.** Where we have a real measurement, the measurement wins, not the teacher. A
distilled value is therefore only ever a *prior*: something to use where nothing was measured, no
user said otherwise, no safety floor applies and (in Comply) no code limit binds.
:func:`may_distil` is the one place that decides, and :func:`stamp` is the one place that records.

**Why ``source: default`` and not a new source.** UPS ``Source`` is ``precedent | code | user |
default | data`` (``packages/schema``), and "contract first" means a new member needs an RFC. A
distilled prior is exactly what ``default`` already means — the value the engine reaches for when
nothing better is known — so it goes there, with the teacher named in ``note`` in a fixed,
machine-readable shape:

    distilled:<student>;teacher=<model id>;prompt=<prompt version>

so a reader can always tell a distilled default from an ordinary one, and can tell *which* teacher
and *which* prompt produced it. Promoting this to its own ``Source`` member is
:ref:`the open RFC <rfc>` in ``docs/research/distillation/README.md``; nothing else changes when it
lands, because every producer goes through :func:`stamp`.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any, Literal

#: a distilled value never replaces one of these
BINDING_SOURCES = frozenset({"user", "code", "precedent", "data"})

NOTE = re.compile(r"^distilled:(?P<student>[A-Za-z0-9_./-]+);teacher=(?P<teacher>[^;]+);"
                  r"prompt=(?P<prompt>[^;]+)$")


def note(student: str, teacher_model: str, prompt_version: str) -> str:
    """The fixed note shape: which student, which teacher, which prompt version."""
    for part in (student, teacher_model, prompt_version):
        if ";" in part:
            raise ValueError(f"a provenance note part may not contain ';': {part!r}")
    return f"distilled:{student};teacher={teacher_model};prompt={prompt_version}"


def stamp(student: str, teacher_model: str, prompt_version: str) -> dict[str, Any]:
    """A UPS ``Provenance`` for a distilled value."""
    return {"source": "default", "note": note(student, teacher_model, prompt_version)}


def is_distilled(provenance: Mapping[str, Any] | None) -> bool:
    return bool(provenance) and NOTE.match(str((provenance or {}).get("note") or "")) is not None


def describe(provenance: Mapping[str, Any] | None) -> dict[str, str] | None:
    """The student, teacher and prompt behind a distilled value, or ``None``."""
    match = NOTE.match(str((provenance or {}).get("note") or ""))
    return dict(match.groupdict()) if match else None


Mode = Literal["explore", "comply"]


def may_distil(
    current: Mapping[str, Any] | None, *, mode: Mode = "explore", safety_floor: bool = False
) -> bool:
    """Whether a distilled prior may be written over ``current`` (a UPS parameter node).

    It may not when the value the engine already holds came from the user, from a code pack, from a
    precedent or from measured data; when the parameter is locked; when a safety floor set it; or
    when the code binds it in Comply mode. In other words a distilled value fills a gap, and only a
    gap. An existing distilled value may be replaced by a newer one.
    """
    if safety_floor:
        return False
    if current is None:
        return True
    if current.get("locked"):
        return False
    provenance = current.get("provenance") or {}
    source = str(provenance.get("source") or "")
    if source in BINDING_SOURCES:
        return False
    # in Comply the code binds, so a value carrying a code reference is not a gap
    return not (mode == "comply" and provenance.get("code_ref"))


__all__ = [
    "BINDING_SOURCES",
    "describe",
    "is_distilled",
    "may_distil",
    "note",
    "stamp",
]
