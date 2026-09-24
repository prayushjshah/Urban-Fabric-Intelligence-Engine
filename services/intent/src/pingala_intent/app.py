"""M5 Intent service (T069-T073): local brief reading, precedent retrieval, deterministic build.

Pipeline for ``POST /intents``:
1. Read the brief with the configured reader (Gemini API, constitution 2.1.0 VIII: only the brief
   text is sent; on the owner's machine only, the local Claude Code CLI with
   ``LLM_PROVIDER=claude_code``; the **distilled student** in process with no token cost with
   ``LLM_PROVIDER=distilled``, whose chain is cache -> student -> hosted -> rules; the paused local
   Gemma path when ``LOCAL_LLM_URL`` is set). The
   deterministic rule reader fills whatever the model left empty, and is used alone on any model
   failure; the reason (``quota`` | ``unavailable`` | ``not_configured``) is returned in the
   ``X-Pingala-Reading-Fallback`` response header so the designer can be told (UPS has no field for
   it yet: RFC needed for ``BriefReading.fallback_reason``).
2. Rank the knowledge library (the live in-process index the knowledge service also serves)
   against the brief's explicit form (heights, density, grid vs winding, cues; measured metrics
   first, see ``precedents.py``) and weight the top matches by score.
3. Build the DesignIntent from data (``estimate.py``: the ranked precedents' measured metrics,
   typology profiles and the library's layer statistics, local -> region -> global), overridden by
   brief signals, and record the reading on it (``brief_reading``, RFC-0003).
4. Apply hard limits (site constraints incl. DCPR code packs, user limits) and report conflicts.

Edits, confirmation and explanations share the contract-tested routes in ``mock.build_app``. Chat
edits are read by the same configured model (``edits.py``: the editable-parameter catalogue and the
edit text only, constitution 2.1.1), with the rule-based ``text_to_patch`` as the fallback.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from functools import cache
from typing import Any, NamedTuple

from fastapi import FastAPI
from pingala_common.config import get_settings
from pingala_knowledge.analysed import default_library_dir
from pingala_knowledge.live import LiveLibrary
from pingala_knowledge.store import Filters, SampleRecord, VectorStore
from pingala_schema.factories import fid

from pingala_intent import builder as builder_module
from pingala_intent.builder import Builder, Precedent, normalise_weights
from pingala_intent.claude_code_llm import ClaudeCodeIntentModel
from pingala_intent.conflicts import (
    add_brief_conflicts,
    add_code_conflicts,
    apply_limits,
    collect_limits,
)
from pingala_intent.distilled_llm import DistilledIntentModel
from pingala_intent.gemini_llm import FallbackReason, GeminiIntentModel, IntentModelSettings
from pingala_intent.local_llm import LocalIntentModel, LocalModelConfig
from pingala_intent.mock import CreateIntentRequest, Interpreted, build_app
from pingala_intent.precedents import display_name, rank_precedents
from pingala_intent.signals import BriefSignals, Confidentiality, merge_signals, read_brief_rules

log = logging.getLogger(__name__)

RULES_MODEL_ID = "rules:brief-reader-v1"
TOP_K = 3



@cache
def _library() -> LiveLibrary:
    return LiveLibrary(default_library_dir(), get_settings().knowledge_seed_library)


def knowledge_store() -> VectorStore:
    """Seed library plus the analysed samples in ``LIBRARY_DIR`` (they replace same-key seeds),
    the same index the knowledge service serves; follows ``pingala library build`` (``index.json``
    changes) without a restart."""
    return _library().current().store


def library_records() -> list[SampleRecord]:
    """The measured places a chat edit may name (``stated_edits``): the live library."""
    now = knowledge_store()
    return [r for sid in now.list_ids(Filters()) if (r := now.get(sid)) is not None]


def block_corners(sample_id: str) -> dict[str, Any] | None:
    """A place's measured block corners (``layer_stats`` format 0.2)."""
    st = builder_module.default_layer_stats().by_sample_id().get(sample_id)
    return dict(st.block_corners) if st is not None and st.block_corners else None


def retrieve(store: VectorStore, brief: str, signals: BriefSignals) -> list[Precedent]:
    """Top precedents for the brief, ranked on its explicit form (``precedents.rank_precedents``)
    and weighted by score."""
    precedents = [
        Precedent(r.record.id, r.record.name, r.score, 0.0, tuple(r.record.style_tags), r.record)
        for r in rank_precedents(store, brief, signals, k=TOP_K)
    ]
    return normalise_weights(precedents) if precedents else []


class BriefRead(NamedTuple):
    """Result of reading a brief: signals, reader chain, the fields the rule reader filled and,
    when the language model could not be used, why (``quota`` | ``unavailable`` |
    ``not_configured``; ``None`` when the model read it or the brief was empty)."""

    signals: BriefSignals
    reader: str
    filled_by_rules: list[str]
    fallback_reason: FallbackReason | None = None


#: readers whose cache must be skipped for a restricted brief (their own text cache)
CACHING_READERS = (ClaudeCodeIntentModel, DistilledIntentModel)


class ChainedReader:
    """Readers tried in order; the first that answers wins, and it is recorded.

    This is how the distilled student ships (``LLM_PROVIDER=distilled``): the order is the student's
    own cache, then the student, then a hosted reader when one is configured as
    ``distilled_fallback``, and finally the rule reader, which
    :func:`read_brief` applies to whatever is still empty. A reader that does not answer is passed
    over, and the reading says which one did — so a fallback is never silent.
    """

    def __init__(self, readers: Sequence[IntentModel]) -> None:
        if not readers:
            raise ValueError("a chained reader needs at least one reader")
        self.readers = list(readers)
        self.answered_by: IntentModel | None = None
        self.last_fallback_reason: FallbackReason | None = None

    @property
    def model_id(self) -> str:
        """The reader that answered, or the whole chain before anything has been read."""
        if self.answered_by is not None:
            return str(self.answered_by.model_id)
        return "|".join(str(r.model_id) for r in self.readers)

    async def read_brief(self, text: str, *, cache: bool = True) -> BriefSignals | None:
        self.answered_by = None
        self.last_fallback_reason = None
        reasons: list[str] = []
        for reader in self.readers:
            kwargs = {"cache": cache} if isinstance(reader, CACHING_READERS) else {}
            signals = await reader.read_brief(text, **kwargs)  # type: ignore[arg-type]
            if signals is not None:
                self.answered_by = reader
                return signals
            why = getattr(reader, "last_fallback_reason", None) or "unavailable"
            reasons.append(f"{reader.model_id}:{why}")
        # the last reader's reason is the one the designer is told; the chain is logged
        log.info("every configured brief reader passed: %s", ", ".join(reasons))
        self.last_fallback_reason = (
            getattr(self.readers[-1], "last_fallback_reason", None) or "unavailable")
        return None

    async def read_edit(self, *args: Any, **kwargs: Any) -> Any:
        """The first reader that can read the edit; ``None`` when none can."""
        for reader in self.readers:
            got = await reader.read_edit(*args, **kwargs)
            if got is not None:
                self.answered_by = reader
                return got
        return None


#: a configured brief reader (``None`` = rule reader only)
IntentModel = (
    LocalIntentModel | GeminiIntentModel | ClaudeCodeIntentModel | DistilledIntentModel
    | ChainedReader
)


async def read_brief(
    text: str, model: IntentModel | None, confidentiality: Confidentiality = "standard"
) -> BriefRead:
    rules = read_brief_rules(text)
    if not text.strip():
        return BriefRead(rules, RULES_MODEL_ID, [])
    if model is None:
        return BriefRead(rules, RULES_MODEL_ID, [], "not_configured")
    if isinstance(model, (*CACHING_READERS, ChainedReader)):
        # restricted briefs are never written to (or read from) any reading cache
        signals = await model.read_brief(text, cache=confidentiality != "restricted")
    else:
        signals = await model.read_brief(text)
    if signals is not None:
        merged, filled = merge_signals(signals, rules)
        return BriefRead(merged, f"{model.model_id}+{RULES_MODEL_ID}", filled)
    reason: FallbackReason = getattr(model, "last_fallback_reason", None) or "unavailable"
    return BriefRead(rules, RULES_MODEL_ID, [], reason)


def _hosted(
    name: str, provider: IntentModelSettings, local_url: str | None, local_model: str,
    local_timeout_s: float,
) -> IntentModel | None:
    """One named hosted reader, or ``None`` when it is not set up on this machine."""
    try:
        if name == "claude_code":
            return ClaudeCodeIntentModel(provider)
        if name == "gemini":
            return GeminiIntentModel(provider)
    except ValueError:
        return None
    if name == "local" and local_url:
        return LocalIntentModel(LocalModelConfig(local_url, local_model, local_timeout_s))
    return None


def select_model(
    local_url: str | None, local_model: str, local_timeout_s: float
) -> IntentModel | None:
    """Brief reader per ``LLM_PROVIDER``: gemini (default when a key is set) | claude_code (local
    machine only: the Claude Code CLI) | distilled (the trained student, in process, no token cost)
    | local | rules.

    ``distilled`` returns a chain — the student, then ``distilled_fallback`` when one is set up — so
    the order is cache -> student -> hosted -> rules, and the reading records which one answered.
    """
    provider = IntentModelSettings()
    if provider.llm_provider == "distilled":
        try:
            student: IntentModel = DistilledIntentModel(provider)
        except ValueError as exc:
            log.warning("the distilled reader is not available: %s", exc)
            student = None  # type: ignore[assignment]
        after = (_hosted(provider.distilled_fallback, provider, local_url, local_model,
                         local_timeout_s) if provider.distilled_fallback else None)
        chain = [r for r in (student, after) if r is not None]
        if not chain:
            return None  # rule reader, "not_configured"
        return chain[0] if len(chain) == 1 else ChainedReader(chain)
    if provider.llm_provider == "claude_code":
        return _hosted("claude_code", provider, local_url, local_model, local_timeout_s)
    if provider.llm_provider == "gemini" or (
        provider.llm_provider == "rules" and provider.gemini_api_key is not None and not local_url
    ):
        return _hosted("gemini", provider, local_url, local_model, local_timeout_s)
    if local_url and provider.llm_provider in ("local", "rules"):
        return LocalIntentModel(LocalModelConfig(local_url, local_model, local_timeout_s))
    return None


def create_app() -> FastAPI:
    settings = get_settings()
    model = select_model(
        settings.local_llm_url, settings.local_llm_model, settings.local_llm_timeout_s
    )

    async def interpret(body: CreateIntentRequest) -> Interpreted:
        store = knowledge_store()
        text = body.brief_text or ""
        read = await read_brief(text, model, body.confidentiality)
        precedents = retrieve(store, text, read.signals)
        user_id = body.actor_user_id or fid("user:brief-author")
        intent = Builder(
            precedents,
            read.signals,
            user_id,
            store=store,
            brief_text=text,
            site_context=body.site_context,
        ).build(
            project_id=body.project_id
            or (body.site_context or {}).get("project_id")
            or fid("project:demo"),
            brief_id=body.brief_id,
            site_context_id=body.site_context_id,
            model_id=read.reader,
            filled_by_rules=read.filled_by_rules,
            confidentiality=body.confidentiality,
            mode=body.mode,
        )
        apply_limits(intent, collect_limits(body.site_context, body.user_limits, user_id))
        add_brief_conflicts(intent, text)
        add_code_conflicts(intent, body.site_context)
        return Interpreted(intent, read.fallback_reason)

    store = knowledge_store()
    names = {
        sid: display_name(rec.name) for sid in store.list_ids(Filters()) if (rec := store.get(sid))
    }

    return build_app(
        mock=False,
        interpret=interpret,
        names=names,
        # chat edits: the same reader (constitution 2.1.1 VIII); rules when none is configured
        edit_reader=model.read_edit if model is not None else None,
        edit_reader_id=model.model_id if model is not None else None,
        library=library_records,
        corners=block_corners,
        description=(
            "Brief reading (Gemini API, local Claude Code CLI or rules) and deterministic "
            "intent building."
        ),
    )
