"""Fitted **default** weight units for the option ranking, used only where the brief is silent.

The ranking gives every objective one unit of weight by default and one more per ask of the brief
(``ranking.brief_weights``). The default unit is a free choice: with the brief silent, nothing in
the data says light should weigh as much as yield. ``pingala rnd rank fit`` fits those defaults to
the teacher's preference over the eight options the engine generated (Bradley-Terry on preference
pairs, training split only) and writes them here.

**What a fitted default can and cannot do.**

* It changes **which option is shown first** out of eight legitimate options, nothing else. It does
  not touch a measured value, a stated value, a safety floor or a code limit: those are the hard
  checks and the compliance gate, and the gate sits *before* the weighted score in ``rank_key``.
* The **brief stays in charge.** The fitted defaults are normalised to mean 1, the same total
  default mass as one-unit-each, so every ask of the brief still adds exactly the weight it adds
  today. Where the brief asked, the weight's ``source`` stays ``brief`` (or ``data`` for the
  density hierarchy's own target); only a silent objective reads a fitted default, and then says
  ``source: "fitted"``.
* Each unit stays inside a band (:data:`UNIT_MIN` - :data:`UNIT_MAX`), so no objective is ever
  switched off: a ranking that ignores an objective cannot explain itself and collapses the option
  set onto one shape.

Loading: ``RANKING_WEIGHTS_PATH`` in the environment. Unset, the ranking behaves exactly as before
(one default unit each), and a missing or malformed file leaves it alone and says so in the log.
"""

from __future__ import annotations

import json
import logging
import math
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

WEIGHTS_VERSION = "rank-weights/1.0.0"
#: a fitted default unit is refused outside this band (the fit clamps to it as well)
UNIT_MIN, UNIT_MAX = 0.25, 3.0


@dataclass(frozen=True)
class Weights:
    """Fitted default units with the fit behind them (empty = the engine's one unit each)."""

    units: dict[str, float] = field(default_factory=dict)
    source: str = "default"
    pairs: int = 0
    scenarios: int = 0
    fit_date: str = ""
    teacher_model: str = ""
    teacher_prompt: str = ""
    rule: str = ""

    def unit(self, objective: str, default: float = 1.0) -> float:
        got = self.units.get(objective)
        return float(got) if isinstance(got, int | float) else default

    def has(self, objective: str) -> bool:
        return objective in self.units

    @property
    def fitted(self) -> bool:
        return bool(self.units)

    def provenance(self) -> dict[str, Any]:
        """What "Why?" shows for a fitted default unit."""
        if not self.fitted:
            return {"source": "default",
                    "note": "one default unit per objective (the brief is silent)"}
        return {
            "source": "fitted",
            "pairs": self.pairs,
            "scenarios": self.scenarios,
            "fit_date": self.fit_date,
            "teacher_model": self.teacher_model,
            "teacher_prompt": self.teacher_prompt,
            "rule": self.rule or "Bradley-Terry on the teacher's preference pairs",
            "note": (f"fitted:rank-weights;teacher={self.teacher_model or 'unknown'};"
                     f"prompt={self.teacher_prompt or 'unknown'};pairs={self.pairs}"),
        }

    def why(self, objective: str) -> str:
        """The plain sentence a designer sees for a fitted default weight."""
        return (
            f"The brief says nothing about this, so the weight is the fitted default "
            f"({self.unit(objective):.2f} units against 1.00 before): what a frontier model "
            f"preferred out of the options we generated, over {self.pairs} compared pairs from "
            f"{self.scenarios} briefs. It changes which option is shown first, never a measured "
            "or a stated value."
        )

    @classmethod
    def from_json(cls, doc: Any) -> Weights:
        if not isinstance(doc, dict):
            raise ValueError("a ranking weights file must be a JSON object")
        raw = doc.get("units")
        if not isinstance(raw, dict) or not raw:
            raise ValueError("'units' must be a non-empty object")
        units: dict[str, float] = {}
        for key, value in raw.items():
            if not isinstance(value, int | float) or isinstance(value, bool):
                raise ValueError(f"unit {key!r} is not a number")
            got = float(value)
            if not math.isfinite(got) or not UNIT_MIN <= got <= UNIT_MAX:
                raise ValueError(f"unit {key!r} = {got} is outside [{UNIT_MIN}, {UNIT_MAX}]")
            units[str(key)] = got
        p = doc.get("provenance") or {}
        return cls(
            units=units,
            source=str(p.get("source") or "fitted"),
            pairs=int(p.get("pairs") or 0),
            scenarios=int(p.get("scenarios") or 0),
            fit_date=str(p.get("fit_date") or ""),
            teacher_model=str(p.get("teacher_model") or ""),
            teacher_prompt=str(p.get("teacher_prompt") or ""),
            rule=str(p.get("rule") or ""),
        )


EMPTY = Weights()


def load(path: str | Path | None) -> Weights:
    """The weights at ``path``, or :data:`EMPTY` when there is no usable file."""
    if not path:
        return EMPTY
    file = Path(path)
    if not file.is_file():
        log.warning("no fitted ranking weights at %s: one default unit per objective", file)
        return EMPTY
    try:
        return Weights.from_json(json.loads(file.read_text(encoding="utf-8")))
    except (OSError, ValueError) as exc:
        log.warning("the fitted ranking weights at %s could not be read (%s): one default unit "
                    "per objective", file, exc)
        return EMPTY


@cache
def configured() -> Weights:
    """What ``RANKING_WEIGHTS_PATH`` points at. Read once per process."""
    import os

    return load(os.environ.get("RANKING_WEIGHTS_PATH"))


#: an explicit override, for tests and for measuring one fit against another
_OVERRIDE: list[Weights] = []


def current() -> Weights:
    """The weights in force: an override if one is set, else what the environment configured."""
    return _OVERRIDE[-1] if _OVERRIDE else configured()


def use(weights: Weights | None) -> None:
    """Run with these weights (``None`` goes back to the environment's). Not thread-scoped."""
    _OVERRIDE.clear()
    if weights is not None:
        _OVERRIDE.append(weights)


__all__ = ["EMPTY", "UNIT_MAX", "UNIT_MIN", "WEIGHTS_VERSION", "Weights", "configured", "current",
           "load", "use"]
