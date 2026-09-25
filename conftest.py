"""Repository-wide test safety: no test ever calls a real language model or reads real data.

The developer's ``.env`` may select a real reader (e.g. ``LLM_PROVIDER=claude_code``, which runs
the signed-in Claude Code CLI and spends the owner's plan usage). Every test session starts on the
deterministic rule reader with model credentials and paths removed; tests that exercise a provider
set the variables they need themselves (with fakes).

The intent builder reads data (``pingala_intent.estimate``): typology profiles and the library's
layer statistics. Tests never read the developer's typology dataset (``D:/pingala-data``): the
typology folder points at a path that does not exist, and the layer statistics are never built
from a library folder during a test. The option ranking (W3) never loads the analysed library
(``PINGALA_RANKING_REFERENCE=0``): tests that rank against real distributions pass fixture places,
and it never reads fitted ranking weights from the developer's environment
(``RANKING_WEIGHTS_PATH`` removed; the tests that exercise them set them through
``pingala_generator.scoring.weights.use``). Tests that need data supply fixtures.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

os.environ["LLM_PROVIDER"] = "rules"
for _key in ("GEMINI_API_KEY", "LOCAL_LLM_URL", "CLAUDE_CODE_PATH", "GLM_API_KEY",
             "RANKING_WEIGHTS_PATH", "DISTILLED_PRIORS_PATH", "DISTILLED_READER_PATH"):
    os.environ.pop(_key, None)
os.environ["PINGALA_TYPOLOGY_DIR"] = str(Path(tempfile.gettempdir()) / "pingala-tests-no-typology")
os.environ["PINGALA_LAYER_STATS_AUTOBUILD"] = "0"
os.environ["PINGALA_RANKING_REFERENCE"] = "0"
