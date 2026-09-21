"""Real smoke test of the Claude Code CLI brief reader (NOT run in CI; spends plan usage).

Run it on the owner's machine after the owner has signed in to Claude Code themselves
(`claude` in a terminal, then `/login`; Pingala never handles the credentials):

    uv run python services/intent/scripts/claude_code_smoke.py
    uv run python services/intent/scripts/claude_code_smoke.py --model sonnet "A car-free core"

It reads one brief through the real CLI (only the brief text, the fixed prompt and the
``BriefSignals`` schema are sent), bypassing the reading cache, and prints the executable used, the
recorded reader id, the fallback reason (if any) and the signals. Exit code 0 = the model read it.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import tempfile
import time
from typing import Any

from pingala_intent.app import read_brief
from pingala_intent.claude_code_llm import ClaudeCodeIntentModel
from pingala_intent.gemini_llm import IntentModelSettings
from pingala_intent.signals import signal_values

DEFAULT_BRIEF = (
    "A dense, walkable bazaar district of four to six storeys with shaded lanes, courtyards and a "
    "small central square, car-free in the core."
)


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("brief", nargs="?", default=DEFAULT_BRIEF)
    parser.add_argument("--model", default=None, help="CLI --model (default: the CLI's choice)")
    parser.add_argument("--path", default=None, help="claude executable (default: discovery)")
    parser.add_argument("--timeout", type=float, default=120.0)
    args = parser.parse_args()

    with tempfile.TemporaryDirectory(prefix="pingala-smoke-cache-") as cache:
        overrides: dict[str, Any] = {
            "llm_provider": "claude_code",
            "claude_code_timeout_s": args.timeout,
            "claude_code_cache_dir": cache,  # fresh cache: always a real call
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
        print(f"executable: {model.executable}")
        started = time.perf_counter()
        read = await read_brief(args.brief, model, "restricted")  # restricted: never cached
        elapsed = time.perf_counter() - started
    print(f"reader:     {read.reader}")
    print(f"fallback:   {read.fallback_reason or '-'}")
    print(f"filled by rules: {', '.join(read.filled_by_rules) or '-'}")
    print(f"seconds:    {elapsed:.1f}")
    print(json.dumps(signal_values(read.signals), indent=2, ensure_ascii=False))
    if read.fallback_reason == "not_configured":
        print("\nThe CLI is missing or not signed in. Sign in with `claude` then `/login`.")
    ok = read.fallback_reason is None and read.reader.startswith("claude-code:")
    print("\nOK: Claude Code read the brief." if ok else "\nFAIL: the rule reader was used.")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
