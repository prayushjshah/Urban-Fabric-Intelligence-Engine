from __future__ import annotations

import os
from pathlib import Path

import pytest

WEIGHTS = Path(os.environ.get("OPENGEN_WEIGHTS_DIR",
                              "D:/pingala-data/external/urban-opengen/weights/converted"))


def _has_cuda() -> bool:
    try:
        import torch

        return bool(torch.cuda.is_available())
    except ImportError:
        return False


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    need_weights = not (WEIGHTS / "inpainter_ema.safetensors").exists()
    for item in items:
        if "gpu" in item.keywords and not _has_cuda():
            item.add_marker(pytest.mark.skip(reason="needs CUDA"))
        if "weights" in item.keywords and need_weights:
            item.add_marker(pytest.mark.skip(reason=f"needs converted weights in {WEIGHTS}"))
