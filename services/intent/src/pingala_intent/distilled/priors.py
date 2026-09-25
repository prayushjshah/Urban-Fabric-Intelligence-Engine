"""Distilled priors: fitted values for the engine's own free parameters, used **only in a gap**.

The builder has a table of last-resort values (``builder.NO_DATA``) it reaches for when nothing was
measured: how much open space a district gets when no library sample says, how much of the street
length is pedestrian-only, how cars reach the plots. Those numbers were picked by hand. Distillation
fits them to what the teacher expects (``pingala_rnd.distil.fit``) and writes them here.

**Where a prior may be used, and nowhere else.** A prior is read at exactly the point the engine
would otherwise use its hand-picked fallback — that is, when there is no estimate, which means no
measurement. It never touches:

* a value the brief stated (those come from the reading, before this);
* a value a precedent or the measured library produced (there is an estimate, so no fallback);
* a user limit or a code limit (``conflicts.apply_limits`` runs after, and wins);
* a safety floor (the kernel's, applied later and never relaxed).

**Every prior says where it came from.** :meth:`Priors.provenance` returns a UPS ``Provenance``
whose note is ``distilled:<student>;teacher=<model id>;prompt=<version>``, so a designer asking
"Why?" is told the number is the teacher's guess and not a measurement. ``source`` stays
``default``, which is what the engine's own fallback already used, because a new ``Source`` member
needs an RFC.

Loading: ``DISTILLED_PRIORS_PATH`` in the environment or ``.env``. Unset means the engine keeps its
hand-picked table exactly as before — distillation is off by default, and turning it off is one
setting.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

PRIORS_VERSION = "distilled-priors/1.0.0"


@dataclass(frozen=True)
class Priors:
    """Fitted free parameters, with the teacher and the training rows behind each one."""

    values: dict[str, Any] = field(default_factory=dict)
    rows: dict[str, int] = field(default_factory=dict)
    notes: dict[str, str] = field(default_factory=dict)
    student: str = ""
    teacher_model: str = ""
    teacher_prompt: str = ""

    def has(self, key: str) -> bool:
        return key in self.values

    def get(self, key: str) -> Any | None:
        return self.values.get(key)

    def provenance(self, key: str) -> dict[str, Any]:
        """A UPS ``Provenance`` for the prior at ``key``: it names the teacher and the prompt."""
        note = (f"distilled:{self.student or 'unknown'};"
                f"teacher={self.teacher_model or 'unknown'};"
                f"prompt={self.teacher_prompt or 'unknown'}")
        return {"source": "default", "note": note}

    def why(self, key: str) -> str:
        """The plain sentence a designer sees for a distilled value."""
        rows = self.rows.get(key)
        rule = self.notes.get(key, "")
        counted = f" ({rows} labelled cases)" if rows else ""
        base = (f"Not measured here: the value a frontier model expects{counted}. "
                "It is a starting point, not a measurement.")
        return f"{base} {rule}".strip()

    @classmethod
    def from_json(cls, doc: Any) -> Priors:
        if not isinstance(doc, dict):
            raise ValueError("a priors file must be a JSON object")
        values = doc.get("values") or {}
        if not isinstance(values, dict):
            raise ValueError("'values' must be an object")
        return cls(
            values=dict(values),
            rows={k: int(v) for k, v in (doc.get("rows") or {}).items()},
            notes={k: str(v) for k, v in (doc.get("notes") or {}).items()},
            student=str(doc.get("student") or ""),
            teacher_model=str(doc.get("teacher_model") or ""),
            teacher_prompt=str(doc.get("teacher_prompt") or ""),
        )

    def to_json(self) -> dict[str, Any]:
        return {"version": PRIORS_VERSION, "student": self.student,
                "teacher_model": self.teacher_model, "teacher_prompt": self.teacher_prompt,
                "values": dict(sorted(self.values.items())),
                "rows": dict(sorted(self.rows.items())),
                "notes": dict(sorted(self.notes.items()))}


EMPTY = Priors()


def load(path: str | Path | None) -> Priors:
    """The priors at ``path``, or :data:`EMPTY` when there is no file (distillation off)."""
    if not path:
        return EMPTY
    file = Path(path)
    if not file.is_file():
        log.warning("no distilled priors at %s: the engine keeps its own fallbacks", file)
        return EMPTY
    try:
        return Priors.from_json(json.loads(file.read_text(encoding="utf-8")))
    except (OSError, ValueError) as exc:
        log.warning("the distilled priors at %s could not be read (%s): the engine keeps its own "
                    "fallbacks", file, exc)
        return EMPTY


@cache
def configured() -> Priors:
    """What ``DISTILLED_PRIORS_PATH`` points at. Read once per process."""
    import os

    return load(os.environ.get("DISTILLED_PRIORS_PATH"))


#: an explicit override, for tests and for the R&D loop measuring one fit against another
_OVERRIDE: list[Priors] = []


def current() -> Priors:
    """The priors in force: an override if one is set, else what the environment configured."""
    return _OVERRIDE[-1] if _OVERRIDE else configured()


def use(priors: Priors | None) -> None:
    """Run with these priors (``None`` goes back to the environment's). Not thread-scoped."""
    _OVERRIDE.clear()
    if priors is not None:
        _OVERRIDE.append(priors)


__all__ = ["EMPTY", "PRIORS_VERSION", "Priors", "configured", "current", "load", "use"]
