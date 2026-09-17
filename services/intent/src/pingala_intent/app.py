"""M5 Intent service (T069-T073): local brief reading, precedent retrieval, deterministic build.

Pipeline for ``POST /intents``:
1. Read the brief with the local Gemma 4 model when ``LOCAL_LLM_URL`` is configured; otherwise,
   or on any model failure, with the deterministic rule reader. No external AI APIs.
2. Retrieve the top precedents from the knowledge library (in-process seed store for now) and weight
   them by similarity.
3. Build the DesignIntent from archetype presets blended by weight, overridden by brief signals.
4. Apply hard limits (site constraints incl. DCPR code packs, user limits) and report conflicts.

Edits, confirmation and explanations share the contract-tested routes in ``mock.build_app``.
"""

from __future__ import annotations

from functools import cache
from typing import Any

from fastapi import FastAPI
from pingala_common.config import get_settings
from pingala_knowledge.analysed import default_library_dir
from pingala_knowledge.search import search
from pingala_knowledge.seed import load_seed
from pingala_knowledge.store import Filters, InMemoryStore, VectorStore
from pingala_schema.factories import fid

from pingala_intent.builder import Builder, Precedent, normalise_weights
from pingala_intent.conflicts import apply_limits, collect_limits
from pingala_intent.gemini_llm import GeminiIntentModel, IntentModelSettings
from pingala_intent.local_llm import LocalIntentModel, LocalModelConfig
from pingala_intent.mock import CreateIntentRequest, build_app
from pingala_intent.signals import BriefSignals, read_brief_rules

RULES_MODEL_ID = "rules:brief-reader-v1"
TOP_K = 3


@cache
def knowledge_store() -> VectorStore:
    store = InMemoryStore()
    # Seed library plus any analysed tiles from `pingala ingest` (they replace same-key seeds).
    load_seed(store, analysed_dir=default_library_dir())
    return store


def query_text(brief: str, signals: BriefSignals) -> str:
    extra = " ".join([*signals.style_keywords, *signals.precedent_places])
    return f"{brief} {extra}".strip() or "mixed-use walkable neighbourhood"


def retrieve(store: VectorStore, brief: str, signals: BriefSignals) -> list[Precedent]:
    matches = search(store, query_text=query_text(brief, signals), k=TOP_K)
    precedents = []
    for m in matches:
        record = store.get(m["sample_id"])
        tags = tuple(record.style_tags) if record else ()
        precedents.append(Precedent(m["sample_id"], m["name"], float(m["similarity"]), 0.0, tags))
    return normalise_weights(precedents) if precedents else []


async def read_brief(
    text: str, model: LocalIntentModel | GeminiIntentModel | None
) -> tuple[BriefSignals, str]:
    rules = read_brief_rules(text)
    if model is not None and text.strip():
        signals = await model.read_brief(text)
        if signals is not None:
            return merge_signals(signals, rules), f"{model.model_id}+{RULES_MODEL_ID}"
    return rules, RULES_MODEL_ID


def merge_signals(primary: BriefSignals, fallback: BriefSignals) -> BriefSignals:
    """Model reading first; the deterministic reader only fills fields the model left empty."""
    merged = primary.model_copy(deep=True)
    for name in BriefSignals.model_fields:
        value = getattr(merged, name)
        if value is None or value == []:
            setattr(merged, name, getattr(fallback, name))
    merged.notes = list(dict.fromkeys([*primary.notes, *fallback.notes]))
    return merged


def select_model(
    local_url: str | None, local_model: str, local_timeout_s: float
) -> LocalIntentModel | GeminiIntentModel | None:
    """Brief reader per ``LLM_PROVIDER``: gemini (default when a key is set) | local | rules."""
    provider = IntentModelSettings()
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

    async def interpret(body: CreateIntentRequest) -> dict[str, Any]:
        store = knowledge_store()
        text = body.brief_text or ""
        signals, model_id = await read_brief(text, model)
        precedents = retrieve(store, text, signals)
        user_id = body.actor_user_id or fid("user:brief-author")
        intent = Builder(precedents, signals, user_id).build(
            project_id=body.project_id
            or (body.site_context or {}).get("project_id")
            or fid("project:demo"),
            brief_id=body.brief_id,
            site_context_id=body.site_context_id,
            model_id=model_id,
        )
        apply_limits(intent, collect_limits(body.site_context, body.user_limits, user_id))
        return intent

    store = knowledge_store()
    names = {sid: rec.name for sid in store.list_ids(Filters()) if (rec := store.get(sid))}
    return build_app(
        mock=False,
        interpret=interpret,
        names=names,
        description="Brief reading (Gemini API or rules) and deterministic intent building.",
    )
