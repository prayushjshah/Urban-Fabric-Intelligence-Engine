"""Real smoke test of Claude-interpreted chat edits (NOT run in CI; spends plan usage).

Run it on the owner's machine after the owner has signed in to Claude Code themselves
(`claude` in a terminal, then `/login`; Pingala never handles the credentials):

    uv run python services/intent/scripts/claude_code_edit_smoke.py
    uv run python services/intent/scripts/claude_code_edit_smoke.py --model sonnet "less dense"

It builds a real intent with the rule brief reader (no CLI call) on the golden-site fixture (FSI
and front setback set by the building rules, a 45 m height limit), then reads each edit through the
real CLI (one call per edit, 5 by default; only the edit prompt, the ``EditReading`` schema, the
editable-parameter catalogue and the edit text are sent; the cache is bypassed) and prints what the
model understood, its question or what it can't do, and the JSON patch Pingala would apply after
clamping to locks and limits. Exit code 0 = every edit was read by the model.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from typing import Any

import httpx
from pingala_intent import app as app_module
from pingala_intent.claude_code_llm import ClaudeCodeIntentModel
from pingala_intent.conflicts import collect_limits
from pingala_intent.edits import (
    EditPrompt,
    build_patch,
    caps_from_limits,
    catalogue,
    catalogue_text,
    estimate_tokens,
    plan_edit,
    summary_text,
    validate_options,
)
from pingala_intent.gemini_llm import IntentModelSettings
from pingala_schema.factories import fid, site_context

EDITS = (
    "make it feel less dense",
    "bump the towers up a few floors",
    "no cars please, and can we have more trees along the main road",
    "इमारतें थोड़ी ऊँची करो",
    "make it better",
)
BRIEF = "A dense, walkable mixed-use district with towers around a big central park"
LIMITS = {"height_max_m": 45}


async def build_intent(site: dict[str, Any]) -> dict[str, Any]:
    """A real intent read by the rule brief reader (no language-model call)."""
    app_module.select_model = lambda *args: None  # type: ignore[assignment]
    transport = httpx.ASGITransport(app=app_module.create_app())
    async with httpx.AsyncClient(transport=transport, base_url="http://intent.smoke") as client:
        response = await client.post(
            "/intents",
            json={
                "brief_id": fid("brief:smoke"),
                "site_context_id": fid("site:smoke"),
                "brief_text": BRIEF,
                "user_limits": LIMITS,
                "site_context": site,
            },
        )
    response.raise_for_status()
    intent: dict[str, Any] = response.json()
    return intent


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("edits", nargs="*", default=list(EDITS))
    parser.add_argument("--model", default=None, help="CLI --model (default: the CLI's choice)")
    parser.add_argument("--path", default=None, help="claude executable (default: discovery)")
    parser.add_argument("--timeout", type=float, default=120.0)
    args = parser.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # Hindi edits on a Windows console

    overrides: dict[str, Any] = {
        "llm_provider": "claude_code",
        "claude_code_timeout_s": args.timeout,
    }
    if args.model:
        overrides["claude_code_model"] = args.model
    if args.path:
        overrides["claude_code_path"] = args.path
    try:
        model = ClaudeCodeIntentModel(IntentModelSettings(**overrides))
    except ValueError as exc:
        print(f"FAIL: {exc}")
        return 2
    print(f"executable: {model.executable}  model id: {model.model_id}")

    site = site_context("GS-01")
    intent = await build_intent(site)
    caps = caps_from_limits(collect_limits(site, LIMITS, fid("user:smoke")))
    ok = True
    for text in args.edits:
        entries = catalogue(intent, caps, text)
        cat = catalogue_text(entries)
        started = time.perf_counter()
        reading = await model.read_edit(EditPrompt(text, cat), cache=False)
        elapsed = time.perf_counter() - started
        print(f"\n=== {text!r}  (catalogue ~{estimate_tokens(cat)} tokens, {elapsed:.1f} s)")
        if reading is None:
            ok = False
            print(f"fallback: {model.last_fallback_reason} (the rule reader would be used)")
            continue
        if reading.options:
            # follow-up options: pre-validated exactly as the service shows them
            print(f"question:   {reading.question or '(none)'}")
            for option in validate_options(entries, reading.options):
                state = f"  DISABLED: {option.reason}" if option.disabled else ""
                print(f"  [{option.id}] {option.label}: {option.description}{state}")
                for change in option.changes:
                    print(f"        set {change['path']} = {json.dumps(change['value'])}")
            continue
        plan = plan_edit(entries, reading)
        if reading.question and not plan.changed:
            print(f"question:   {reading.question}")
            continue
        print(f"understood: {reading.understood}")
        if reading.unsupported:
            print(f"can't do:   {reading.unsupported}")
        print(f"summary:    {summary_text(reading, plan)}")
        patch = build_patch(entries, plan, fid("user:smoke"), f'From the edit "{text}".')
        for op in patch:
            print(f"  {op['op']} {op['path']} = {json.dumps(op['value']['value'])}")
        if not patch:
            print("  (no change)")
    if not ok:
        print("\nFAIL: some edits fell back to the rule reader.")
        return 1
    print("\nOK: Claude Code read every edit.")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
