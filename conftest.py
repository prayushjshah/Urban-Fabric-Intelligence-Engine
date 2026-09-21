"""Repository-wide test safety: no test ever calls a real language model.

The developer's ``.env`` may select a real reader (e.g. ``LLM_PROVIDER=claude_code``, which runs
the signed-in Claude Code CLI and spends the owner's plan usage). Every test session starts on the
deterministic rule reader with model credentials and paths removed; tests that exercise a provider
set the variables they need themselves (with fakes).
"""

from __future__ import annotations

import os

os.environ["LLM_PROVIDER"] = "rules"
for _key in ("GEMINI_API_KEY", "LOCAL_LLM_URL", "CLAUDE_CODE_PATH", "GLM_API_KEY"):
    os.environ.pop(_key, None)
