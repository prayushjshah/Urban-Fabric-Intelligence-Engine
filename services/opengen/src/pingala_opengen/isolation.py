"""Process isolation helpers: no secrets in the environment, determinism flags, localhost only."""

from __future__ import annotations

import os
import re

#: Environment variables the runtime may keep. Everything else (API keys, tokens, DB URLs, the
#: repo's .env values) is removed from ``os.environ`` before any checkpoint is read.
KEEP = re.compile(
    r"^(SYSTEMROOT|SYSTEMDRIVE|WINDIR|COMSPEC|PATH|PATHEXT|TEMP|TMP|TMPDIR|NUMBER_OF_PROCESSORS|"
    r"PROCESSOR_\w+|OS|CUDA_\w+|CUBLAS_WORKSPACE_CONFIG|NVIDIA_\w+|OPENGEN_\w+|PYTHONHASHSEED|"
    r"PYTHONUTF8|PYTHONIOENCODING|VIRTUAL_ENV|LOCALAPPDATA|APPDATA|USERPROFILE|HOMEDRIVE|HOMEPATH|"
    r"KMP_\w+|OMP_NUM_THREADS|MKL_\w+|USERNAME|USER|LOGNAME|TORCHINDUCTOR_CACHE_DIR)$",
    re.IGNORECASE,
)
SECRETISH = re.compile(r"(KEY|TOKEN|SECRET|PASSWORD|PASSWD|CREDENTIAL|DATABASE_URL|DSN)", re.IGNORECASE)


def scrub_environment() -> list[str]:
    """Drop every variable not on the allow-list; return the names removed (never the values)."""
    removed = [k for k in list(os.environ) if not KEEP.match(k)]
    for k in removed:
        os.environ.pop(k, None)
    leftovers = [k for k in os.environ if SECRETISH.search(k)]
    for k in leftovers:
        os.environ.pop(k, None)
    return sorted(removed + leftovers)


def assert_clean_environment() -> None:
    bad = [k for k in os.environ if SECRETISH.search(k)]
    if bad:
        raise RuntimeError(f"secret-like variables present: {bad}; call scrub_environment() first")


def set_deterministic(seed: int = 0, *, strict: bool | None = None) -> None:
    """Reproducible torch settings (call before building models).

    Always: fixed seed, no cuDNN autotuning (``benchmark=False`` so the algorithm choice is a
    fixed heuristic, not a timing race), no TF32. ``strict`` additionally forces cuDNN's
    deterministic algorithms and ``torch.use_deterministic_algorithms``: needed for training
    (backward kernels use atomics) but ~10x slower for inference on this GPU, and not needed
    there: forward-only sampling was measured bitwise-reproducible without it (see
    ``tests/test_determinism_gpu.py``). Default: ``OPENGEN_STRICT_DETERMINISM`` env (0/1), else off.
    """
    os.environ.setdefault("CUBLAS_WORKSPACE_CONFIG", ":4096:8")
    import torch

    if strict is None:
        strict = os.environ.get("OPENGEN_STRICT_DETERMINISM", "0") == "1"
    torch.manual_seed(seed)
    torch.backends.cudnn.benchmark = False
    torch.backends.cuda.matmul.allow_tf32 = False
    torch.backends.cudnn.allow_tf32 = False
    torch.backends.cudnn.deterministic = bool(strict)
    torch.use_deterministic_algorithms(bool(strict), warn_only=True)


LOCALHOST = {"127.0.0.1", "::1", "localhost"}


def check_bind_host(host: str) -> str:
    if host not in LOCALHOST:
        raise SystemExit(f"refusing to bind {host}: this internal service listens on 127.0.0.1 only")
    return host
