"""The distilled brief reader as a provider: ``LLM_PROVIDER=distilled``.

The point of distillation is that the product answers with **no per-request token cost**. This
provider loads the trained student (one JSON file, :mod:`pingala_intent.distilled.reader`) and reads
a brief in process: no network call, no API key, no GPU, nothing to meter.

**The fallback order is cache -> student -> hosted -> rules**, and which one answered is recorded,
so a reading is never silently worse than it looks:

1. the on-disk reading cache (a brief already read by this student);
2. the student itself;
3. the configured hosted reader (Gemini, or the local Claude Code CLI), when one is set up as
   ``distilled_fallback`` — for a brief the student refuses;
4. the deterministic rule reader, which :func:`pingala_intent.app.read_brief` applies to whatever is
   still empty, exactly as it does for every other provider.

The student never *refuses* a well-formed brief — it always produces a valid ``BriefSignals``, even
an empty one — so step 3 is reached only when the model file is missing or unreadable. That is the
honest shape: a missing model is a configuration failure that should fall through to a reader that
works, not a silent empty reading.

**Determinism.** A reading is cached by ``sha256(brief text + the model's own digest)``, so the same
brief gives the same answer for as long as the model is the same, and a new model is a new cache
rather than a stale hit. Restricted briefs are never cached, exactly as for the hosted readers.

**The measurement wins over the teacher, here too.** A number the brief *states* is not a matter of
judgement: the deterministic rule reader extracts it, and on the held-out split it does so exactly
(100% of stated FSI, height, storeys and open space), while the teacher mis-read one FSI and one
height and once invented a storey cap the brief never gave. So with ``distilled_numbers_from_rules``
(on by default) the four stated-number fields come from the rule reader wherever it found one, and
the student supplies the judgement — the named places, the feel, the levels, how cars reach the
plots. The student's learned numbers stay for the fields the rule reader left empty.

The student is a *reader*, not an editor: :meth:`read_edit` returns ``None`` so chat edits fall back
to the configured reader or the rule-based patcher. Distilling the edit reader is separate work.
"""

from __future__ import annotations

import hashlib
import json
import logging
from pathlib import Path
from typing import Any

from pingala_intent.distilled.reader import ReaderModel
from pingala_intent.gemini_llm import FallbackReason, IntentModelSettings
from pingala_intent.signals import BriefSignals, normalise_signals

log = logging.getLogger(__name__)

#: how the reader names itself in ``BriefReading.reader`` (RFC-0003 pattern: provider:model)
PROVIDER = "local"

#: fields a brief *states* rather than implies: the rule reader's extraction is the measurement, so
#: it wins over the teacher's reading of the same words (see the module docstring)
STATED_NUMBERS = ("fsi_target", "height_max_m", "storeys_max", "open_space_share")


class DistilledIntentModel:
    """The trained brief reader, in process, with a disk cache and a recorded answer source."""

    def __init__(self, settings: IntentModelSettings) -> None:
        path = Path(settings.distilled_reader_path or "")
        if not path.is_file():
            raise ValueError(
                f"no distilled reader at {path or '<unset>'}: set DISTILLED_READER_PATH to the "
                "model trained by `pingala rnd distil train-reader`")
        try:
            self.model = ReaderModel.from_json(json.loads(path.read_text(encoding="utf-8")))
        except (ValueError, KeyError, TypeError) as exc:
            raise ValueError(f"the distilled reader at {path} could not be loaded: {exc}") from exc
        self.path = path
        self.digest = self.model.digest()
        self.cache_dir = Path(settings.distilled_cache_dir)
        self.numbers_from_rules = bool(settings.distilled_numbers_from_rules)
        self.last_fallback_reason: FallbackReason | None = None
        #: which step answered the most recent read: ``cache`` | ``student`` | ``None``
        self.last_answered_by: str | None = None

    @property
    def model_id(self) -> str:
        """e.g. ``local:distilled-reader-3f2a19bc4d80`` — the student and the weights it carries."""
        suffix = "" if self.numbers_from_rules else "-alone"
        return f"{PROVIDER}:distilled-reader-{self.digest}{suffix}"

    @property
    def teacher(self) -> dict[str, str]:
        """Who taught this student: the teacher's model id and the prompt version."""
        return {"model": self.model.teacher_model, "prompt": self.model.teacher_prompt}

    def provenance(self) -> dict[str, Any]:
        """A UPS ``Provenance`` for a value this student produced (it names the teacher)."""
        return self.model.provenance()

    # -------------------------------------------------------------- the cache

    def _cache_path(self, text: str) -> Path:
        key = hashlib.sha256(f"{self.digest}\n{text}".encode()).hexdigest()
        return self.cache_dir / key[:2] / f"{key}.json"

    def _cached(self, text: str) -> BriefSignals | None:
        path = self._cache_path(text)
        if not path.is_file():
            return None
        try:
            return BriefSignals.model_validate(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            return None

    def _store(self, text: str, signals: BriefSignals) -> None:
        path = self._cache_path(text)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(signals.model_dump_json(exclude_none=True), encoding="utf-8")
        except OSError as exc:  # a cache that cannot be written must not fail a reading
            log.debug("distilled reading cache not written: %s", exc)

    # -------------------------------------------------------------- reading

    async def read_brief(self, text: str, *, cache: bool = True) -> BriefSignals | None:
        """The student's reading, or ``None`` when it could not read (so the caller falls back).

        The brief text never leaves the machine and is never logged.
        """
        self.last_fallback_reason = None
        self.last_answered_by = None
        if not text.strip():
            return None
        if cache:
            got = self._cached(text)
            if got is not None:
                self.last_answered_by = "cache"
                return got
        try:
            signals, _how = self.model.read(text)
        except Exception as exc:  # a broken model must not take the request down
            log.warning("the distilled reader failed: %s", type(exc).__name__)
            self.last_fallback_reason = "unavailable"
            return None
        if self.numbers_from_rules:
            signals = self._numbers_from_rules(text, signals)
        out = normalise_signals(signals)
        self.last_answered_by = "student"
        if cache:
            self._store(text, out)
        return out

    def _numbers_from_rules(self, text: str, signals: BriefSignals) -> BriefSignals:
        """Replace the stated numbers with the rule reader's, where it found one.

        The guardrail, applied to the reader: a stated number is a measurement of the brief's own
        words, so the deterministic extraction wins over what the teacher taught the student to say.
        """
        from pingala_intent.signals import read_brief_rules

        rules = read_brief_rules(text)
        changed = {}
        for name in STATED_NUMBERS:
            got = getattr(rules, name, None)
            if got is not None and got != getattr(signals, name, None):
                changed[name] = got
        return signals.model_copy(update=changed) if changed else signals

    def read(self, text: str) -> tuple[BriefSignals, dict[str, Any]]:
        """The reading and a note of what the student chose (which number went where). Uncached."""
        signals, how = self.model.read(text)
        if self.numbers_from_rules:
            signals = self._numbers_from_rules(text, signals)
        return normalise_signals(signals), how

    async def read_edit(self, *args: Any, **kwargs: Any) -> None:
        """Chat edits are not distilled yet: the caller falls back to its configured edit reader."""
        self.last_fallback_reason = "not_configured"
        return None


__all__ = ["PROVIDER", "STATED_NUMBERS", "DistilledIntentModel"]
