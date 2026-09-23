"""M5 Intent service (T069-T073): local brief reading, precedent retrieval, deterministic build.

Pipeline for ``POST /intents``:
1. Read the brief with the configured reader (Gemini API, constitution 2.1.0 VIII: only the brief
   text is sent; on the owner's machine only, the local Claude Code CLI with
   ``LLM_PROVIDER=claude_code``; the paused local Gemma path when ``LOCAL_LLM_URL`` is set). The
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
from pingala_intent.gemini_llm import FallbackReason, GeminiIntentModel, IntentModelSettings
from pingala_intent.local_llm import LocalIntentModel, LocalModelConfig
from pingala_intent.mock import CreateIntentRequest, Interpreted, build_app
from pingala_intent.precedents import display_name, rank_precedents
from pingala_intent.signals import BriefSignals, Confidentiality, merge_signals, read_brief_rules

RULES_MODEL_ID = "rules:brief-reader-v1"
TOP_K = 3

#: a configured brief reader (``None`` = rule reader only)
IntentModel = LocalIntentModel | GeminiIntentModel | ClaudeCodeIntentModel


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


async def read_brief(
    text: str, model: IntentModel | None, confidentiality: Confidentiality = "standard"
) -> BriefRead:
    rules = read_brief_rules(text)
    if not text.strip():
        return BriefRead(rules, RULES_MODEL_ID, [])
    if model is None:
        return BriefRead(rules, RULES_MODEL_ID, [], "not_configured")
    if isinstance(model, ClaudeCodeIntentModel):
        # restricted briefs are never written to (or read from) the reading cache
        signals = await model.read_brief(text, cache=confidentiality != "restricted")
    else:
        signals = await model.read_brief(text)
    if signals is not None:
        merged, filled = merge_signals(signals, rules)
        return BriefRead(merged, f"{model.model_id}+{RULES_MODEL_ID}", filled)
    reason: FallbackReason = getattr(model, "last_fallback_reason", None) or "unavailable"
    return BriefRead(rules, RULES_MODEL_ID, [], reason)


def select_model(
    local_url: str | None, local_model: str, local_timeout_s: float
) -> IntentModel | None:
    """Brief reader per ``LLM_PROVIDER``: gemini (default when a key is set) | claude_code (local
    machine only: the Claude Code CLI) | local | rules."""
    provider = IntentModelSettings()
    if provider.llm_provider == "claude_code":
        try:
            return ClaudeCodeIntentModel(provider)
        except ValueError:
            return None  # CLI not found: rule reader, "not_configured"
    if provider.llm_provider == "gemini" or (
        provider.llm_provider == "rules" and provider.gemini_api_key is not None and not local_url
    ):
        try:
            return GeminiIntentModel(provider)
        except ValueError:
            return None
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
