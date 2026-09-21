"""Intent tests never read the developer's analysed library in ``data/cache/library``.

That folder is gitignored and grows as data is collected, so tests that read it would pass or fail
depending on the machine. Every test session points ``LIBRARY_DIR`` at an empty folder: the
committed seed library is used unless a test supplies its own fixture library.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from pingala_common.config import reset_settings


@pytest.fixture(autouse=True, scope="session")
def _isolated_library(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Path]:
    empty = tmp_path_factory.mktemp("empty-library")
    patch = pytest.MonkeyPatch()
    patch.setenv("LIBRARY_DIR", str(empty))
    reset_settings()
    from pingala_intent import app

    app._library.cache_clear()
    yield empty
    patch.undo()
    reset_settings()
    app._library.cache_clear()
